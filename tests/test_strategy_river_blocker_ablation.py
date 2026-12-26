#!/usr/bin/env python3
"""Independent exact oracle and contract tests for the #555 blocker ablation."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
from fractions import Fraction
from itertools import combinations
from math import isclose
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))
import river_blocker_ablation as ablation

FIXTURE = (
    ROOT / "research/strategy_generalization/fixtures/river-blocker-ablation-v1.json"
)
RANKS = "23456789TJQKA"
SUITS = "cdhs"
ACTIONS = ("fold", "call", "raise")
ARMS = ablation.ARMS
CANDIDATE_ARMS = ablation.CANDIDATE_ARMS
ZERO = Fraction(0)
ONE = Fraction(1)


def F(value):
    if isinstance(value, Fraction):
        return value
    return Fraction(str(value))


def close(actual, expected, tol=1e-12):
    if expected is None:
        assert actual is None, (actual, expected)
    else:
        assert actual is not None, (actual, expected)
        assert isclose(actual, float(expected), rel_tol=tol, abs_tol=tol), (
            actual, float(expected)
        )


def card_tuple(text):
    return RANKS.index(text[0]), SUITS.index(text[1])


def parse_cards(text):
    return tuple(card_tuple(text[index:index + 2]) for index in range(0, len(text), 2))


def rank5(cards):
    ranks = sorted((rank for rank, _ in cards), reverse=True)
    suits = [suit for _, suit in cards]
    counts = {}
    for rank in ranks:
        counts[rank] = counts.get(rank, 0) + 1
    unique = sorted(counts, reverse=True)
    straight = None
    if len(unique) == 5:
        if unique[0] - unique[4] == 4:
            straight = unique[0]
        elif unique == [12, 3, 2, 1, 0]:
            straight = 3
    flush = len(set(suits)) == 1
    quads = [rank for rank, count in counts.items() if count == 4]
    trips = [rank for rank, count in counts.items() if count == 3]
    pairs = sorted((rank for rank, count in counts.items() if count == 2), reverse=True)
    if straight is not None and flush:
        return (8, straight)
    if quads:
        kicker = max(rank for rank in ranks if rank != quads[0])
        return (7, quads[0], kicker)
    if trips and pairs:
        return (6, trips[0], pairs[0])
    if flush:
        return (5, *ranks)
    if straight is not None:
        return (4, straight)
    if trips:
        return (3, trips[0], *(rank for rank in ranks if rank != trips[0]))
    if len(pairs) == 2:
        kicker = max(rank for rank in ranks if rank not in pairs)
        return (2, pairs[0], pairs[1], kicker)
    if pairs:
        pair = pairs[0]
        return (1, pair, *(rank for rank in ranks if rank != pair))
    return (0, *ranks)


def omaha_rank(hole, board):
    best = None
    for two in combinations(hole, 2):
        for three in combinations(board, 3):
            rank = rank5(two + three)
            if best is None or rank > best:
                best = rank
    return best


def shared(cards_a, cards_b):
    return len(set(cards_a) & set(cards_b))


def solve_linear_exact(matrix, rhs):
    size = len(matrix)
    work = [list(row) + [rhs[index]] for index, row in enumerate(matrix)]
    for column in range(size):
        pivot = next(
            (row for row in range(column, size) if work[row][column] != 0), None,
        )
        if pivot is None:
            return None
        work[column], work[pivot] = work[pivot], work[column]
        divisor = work[column][column]
        work[column] = [value / divisor for value in work[column]]
        for row in range(size):
            if row == column:
                continue
            factor = work[row][column]
            if factor != 0:
                work[row] = [
                    work[row][index] - factor * work[column][index]
                    for index in range(size + 1)
                ]
    return [work[row][size] for row in range(size)]


def solve_zero_sum_oracle(matrix):
    """Exact support enumeration for a small rectangular zero-sum game."""
    rows = len(matrix)
    columns = len(matrix[0])
    for support_size in range(1, min(rows, columns) + 1):
        for row_support in combinations(range(rows), support_size):
            for column_support in combinations(range(columns), support_size):
                row_system = [[ONE] * support_size + [ZERO]]
                row_rhs = [ONE]
                for column in column_support:
                    row_system.append([
                        matrix[row][column] for row in row_support
                    ] + [-ONE])
                    row_rhs.append(ZERO)
                row_solution = solve_linear_exact(row_system, row_rhs)
                column_system = [[ONE] * support_size + [ZERO]]
                column_rhs = [ONE]
                for row in row_support:
                    column_system.append([
                        matrix[row][column] for column in column_support
                    ] + [-ONE])
                    column_rhs.append(ZERO)
                column_solution = solve_linear_exact(column_system, column_rhs)
                if row_solution is None or column_solution is None:
                    continue
                value = row_solution[-1]
                if column_solution[-1] != value:
                    continue
                hero = [ZERO for _ in range(rows)]
                opponent = [ZERO for _ in range(columns)]
                for index, row in enumerate(row_support):
                    hero[row] = row_solution[index]
                for index, column in enumerate(column_support):
                    opponent[column] = column_solution[index]
                if any(item < 0 for item in hero + opponent):
                    continue
                if abs(sum(hero, ZERO) - ONE) != 0 or abs(sum(opponent, ZERO) - ONE) != 0:
                    continue
                if any(
                    sum((hero[row] * matrix[row][column] for row in range(rows)), ZERO) < value
                    for column in range(columns)
                ):
                    continue
                if any(
                    sum((matrix[row][column] * opponent[column]
                         for column in range(columns)), ZERO) > value
                    for row in range(rows)
                ):
                    continue
                return hero, opponent, value
    raise AssertionError("no exact support equilibrium found")


def parse_model(ctx, raw_model):
    policies = {
        combo_id: {action: F(probability) for action, probability in policy.items()}
        for combo_id, policy in raw_model["policies"].items()
        if combo_id in ctx["positive"]
    }
    aggregate = {
        action: sum(
            (ctx["positive"][combo_id]["weight"] *
             policies[combo_id][action] for combo_id in ctx["positive"]),
            ZERO,
        )
        for action in ACTIONS
    }
    return {
        "model_id": raw_model["model_id"],
        "model_split": raw_model["model_split"],
        "policies": policies,
        "aggregate": aggregate,
    }


def parse_context(raw_context, campaign):
    raw = raw_context["source_campaign"]
    board = parse_cards(raw["board"])
    actions = raw["actions"]
    bets = {
        action: F(action.split(":", 1)[1].removesuffix("chips"))
        for action in actions[1:]
    }
    pot = F(raw["pot"])
    rake = F(raw["rake"])
    effective_pot = pot - rake
    tie_tolerance = F(raw["tie_tolerance"])
    hero_entries = {}
    hero_weights = {}
    for entry in raw["hero_range"]:
        cards = parse_cards(entry["cards"])
        hero_weights[entry["combo_id"]] = F(entry["weight"])
    hero_total = sum(hero_weights.values(), ZERO)
    for entry in raw["hero_range"]:
        cards = parse_cards(entry["cards"])
        hero_entries[entry["combo_id"]] = {
            "cards": cards,
            "weight": hero_weights[entry["combo_id"]] / hero_total,
            "rank": omaha_rank(cards, board),
        }
    positive = {}
    positive_total = sum(
        (F(entry["weight"]) for entry in raw["opponent_range"] if F(entry["weight"]) > 0),
        ZERO,
    )
    for entry in raw["opponent_range"]:
        weight = F(entry["weight"])
        if weight <= 0:
            continue
        cards = parse_cards(entry["cards"])
        positive[entry["combo_id"]] = {
            "cards": cards,
            "weight": weight / positive_total,
            "rank": omaha_rank(cards, board),
        }
    top_rank = max(entry["rank"] for entry in positive.values())
    nuts_ids = {
        combo_id for combo_id, entry in positive.items()
        if entry["rank"] == top_rank
    }
    nuts_weight = sum(
        (positive[combo_id]["weight"] for combo_id in nuts_ids), ZERO,
    )

    def outcome(hero_id, opponent_id):
        hero_rank = hero_entries[hero_id]["rank"]
        opponent_rank = positive[opponent_id]["rank"]
        if hero_rank > opponent_rank:
            return "win"
        if hero_rank < opponent_rank:
            return "lose"
        return "tie"

    def check_payoff(result):
        if result == "win":
            return effective_pot
        if result == "tie":
            return effective_pot / 2
        return ZERO

    def call_payoff(result, action):
        bet = bets[action]
        if result == "win":
            return effective_pot + bet
        if result == "tie":
            return effective_pot / 2
        return -bet

    hero_data = {}
    for hero_id, hero in hero_entries.items():
        compatible = [
            opponent_id for opponent_id, opponent in positive.items()
            if shared(hero["cards"], opponent["cards"]) == 0
        ]
        compatible_weight = sum(
            (positive[opponent_id]["weight"] for opponent_id in compatible), ZERO,
        )
        blocked_nuts = [
            opponent_id for opponent_id in nuts_ids
            if shared(hero["cards"], positive[opponent_id]["cards"]) > 0
        ]
        blocked_nuts_weight = sum(
            (positive[opponent_id]["weight"] for opponent_id in blocked_nuts), ZERO,
        )
        allowed = [
            opponent_id for opponent_id, opponent in positive.items()
            if not (opponent_id in nuts_ids and
                    shared(hero["cards"], opponent["cards"]) > 0)
        ]
        allowed_weight = sum(
            (positive[opponent_id]["weight"] for opponent_id in allowed), ZERO,
        )
        data = {
            "compatible": compatible,
            "compatible_weight": compatible_weight,
            "blocked_nuts": blocked_nuts,
            "blocked_nuts_weight": blocked_nuts_weight,
            "nuts_weight": nuts_weight,
            "allowed": allowed,
            "allowed_weight": allowed_weight,
        }
        if compatible_weight > 0:
            check_avg = sum(
                (
                    positive[opponent_id]["weight"] *
                    check_payoff(outcome(hero_id, opponent_id))
                    for opponent_id in compatible
                ),
                ZERO,
            ) / compatible_weight
            call_avgs = {
                action: sum(
                    (
                        positive[opponent_id]["weight"] *
                        call_payoff(outcome(hero_id, opponent_id), action)
                        for opponent_id in compatible
                    ),
                    ZERO,
                ) / compatible_weight
                for action in actions[1:]
            }
            matrix = [[check_avg, check_avg, check_avg]]
            for action in actions[1:]:
                matrix.append([
                    effective_pot,
                    call_avgs[action],
                    -bets[action],
                ])
            data["check_avg"] = check_avg
            data["call_avgs"] = call_avgs
            data["matrix"] = matrix
        if allowed_weight > 0:
            data["nuts_check_avg"] = sum(
                (
                    positive[opponent_id]["weight"] *
                    check_payoff(outcome(hero_id, opponent_id))
                    for opponent_id in allowed
                ),
                ZERO,
            ) / allowed_weight
            data["nuts_call_avgs"] = {
                action: sum(
                    (
                        positive[opponent_id]["weight"] *
                        call_payoff(outcome(hero_id, opponent_id), action)
                        for opponent_id in allowed
                    ),
                    ZERO,
                ) / allowed_weight
                for action in actions[1:]
            }
        data["outcomes"] = {
            opponent_id: {
                "outcome": outcome(hero_id, opponent_id),
                "check_payoff": check_payoff(outcome(hero_id, opponent_id)),
                "call_payoffs": {
                    action: call_payoff(outcome(hero_id, opponent_id), action)
                    for action in actions[1:]
                },
            }
            for opponent_id in positive
        }
        hero_data[hero_id] = data
    models = {
        raw_model["model_id"]: parse_model(
            {"positive": positive}, raw_model,
        )
        for raw_model in raw["models"]
    }
    nominal_id = next(
        model["model_id"] for model in models.values()
        if model["model_split"] == "nominal"
    )
    return {
        "context_id": raw_context["context_id"],
        "context_split": raw_context["context_split"],
        "board_family": raw_context["board_family"],
        "range_family": raw_context["range_family"],
        "board": board,
        "actions": actions,
        "bets": bets,
        "effective_pot": effective_pot,
        "tie_tolerance": tie_tolerance,
        "hero_reach": F(raw["hero_reach"]),
        "heroes": hero_entries,
        "positive": positive,
        "nuts_ids": nuts_ids,
        "hero_data": hero_data,
        "models": models,
        "nominal_id": nominal_id,
        "near_gap": F(campaign["near_indifference_gap"]),
        "margin_limit": F(campaign["non_inferiority_margin_ev"]),
        "ceiling": F(campaign["absolute_loss_ceiling_ev"]),
        "minimum_coverage": F(campaign["minimum_coverage"]),
        "baseline": campaign["baseline"],
    }


def model_action_evs(ctx, model):
    action_evs = {}
    for hero_id in ctx["heroes"]:
        data = ctx["hero_data"][hero_id]
        if data["compatible_weight"] <= 0:
            action_evs[hero_id] = None
            continue
        values = {
            ctx["actions"][0]: data["check_avg"],
        }
        for action in ctx["actions"][1:]:
            total = ZERO
            for opponent_id in data["compatible"]:
                outcome = data["outcomes"][opponent_id]
                policy = model["policies"][opponent_id]
                total += ctx["positive"][opponent_id]["weight"] * (
                    policy["fold"] * ctx["effective_pot"] +
                    policy["call"] * outcome["call_payoffs"][action] +
                    policy["raise"] * (-ctx["bets"][action])
                )
            values[action] = total / data["compatible_weight"]
        action_evs[hero_id] = values
    return action_evs


def blind_estimates(ctx, hero_id, aggregate):
    data = ctx["hero_data"][hero_id]
    total_weight = sum(
        (entry["weight"] for entry in ctx["positive"].values()), ZERO,
    )
    check_value = sum(
        (
            ctx["positive"][opponent_id]["weight"] *
            data["outcomes"][opponent_id]["check_payoff"]
            for opponent_id in ctx["positive"]
        ),
        ZERO,
    ) / total_weight
    values = {ctx["actions"][0]: check_value}
    for action in ctx["actions"][1:]:
        call_average = sum(
            (
                ctx["positive"][opponent_id]["weight"] *
                data["outcomes"][opponent_id]["call_payoffs"][action]
                for opponent_id in ctx["positive"]
            ),
            ZERO,
        ) / total_weight
        values[action] = (
            aggregate["fold"] * ctx["effective_pot"] +
            aggregate["call"] * call_average +
            aggregate["raise"] * (-ctx["bets"][action])
        )
    return values


def nuts_estimates(ctx, hero_id, aggregate):
    data = ctx["hero_data"][hero_id]
    if data["allowed_weight"] <= 0:
        return None
    values = {ctx["actions"][0]: data["nuts_check_avg"]}
    for action in ctx["actions"][1:]:
        values[action] = (
            aggregate["fold"] * ctx["effective_pot"] +
            aggregate["call"] * data["nuts_call_avgs"][action] +
            aggregate["raise"] * (-ctx["bets"][action])
        )
    return values


def choose_margin(estimates, actions, tie_tolerance, margin):
    best = max(estimates[action] for action in actions)
    if margin > 0 and estimates[actions[0]] >= best - margin:
        return actions[0], False
    tied = [
        action for action in actions
        if best - estimates[action] <= tie_tolerance
    ]
    return tied[0], len(tied) > 1


def baseline_distribution(actions, baseline):
    if baseline == "uniform_legal_action":
        return {action: ONE / len(actions) for action in actions}
    return {action: (ONE if index == 0 else ZERO) for index, action in enumerate(actions)}


def oracle_row(ctx, model, nominal_model, hero_id, arm, mode, margin,
               reference_policy, reference_choice, reference_policy_tied,
               action_ev_cache, nominal_ev_cache):
    hero = ctx["heroes"][hero_id]
    data = ctx["hero_data"][hero_id]
    weight = hero["weight"] * ctx["hero_reach"]
    row = {
        "row_id": hero_id,
        "row_weight": weight,
        "status": "abstain",
        "abstention_reason": None,
        "choice": None,
        "choice_tied_within_tolerance": None,
        "candidate_ev": None,
        "reference_ev": None,
        "baseline_ev": None,
        "full_conditional_best_ev": None,
        "full_conditional_choice": None,
        "local_regret": None,
        "signed_ev_delta_vs_reference": None,
        "policy_loss_vs_reference": None,
        "relative_policy_loss_vs_reference": None,
        "relative_policy_loss_status": None,
        "decision_flip_vs_reference": None,
        "ev_gap_best_vs_second": None,
        "exact_tie": None,
        "stratum": None,
        "within_non_inferiority_margin": None,
        "within_absolute_loss_ceiling": None,
        "blocks_top_rank_combo": data["blocked_nuts_weight"] > 0,
    }
    action_ev = action_ev_cache[model["model_id"]].get(hero_id)
    if action_ev is None:
        row["abstention_reason"] = "unsupported_zero_compatible_mass"
        return row
    full_values = sorted(action_ev.values(), reverse=True)
    full_ev = full_values[0]
    tied_best = [
        action for action in ctx["actions"]
        if full_ev - action_ev[action] <= ctx["tie_tolerance"]
    ]
    full_choice = tied_best[0]
    gap = full_values[0] - full_values[1]
    stratum = (
        "near_indifference" if gap <= ctx["near_gap"] else "far_from_threshold"
    )
    exact_tie = gap <= ctx["tie_tolerance"]
    baseline = baseline_distribution(ctx["actions"], ctx["baseline"])
    if reference_policy is None or reference_choice is None:
        row["abstention_reason"] = "unsupported_reference_unavailable"
        row["full_conditional_best_ev"] = full_ev
        row["full_conditional_choice"] = full_choice
        return row
    reference_ev = sum(
        (reference_policy[action] * action_ev[action] for action in ctx["actions"]),
        ZERO,
    )
    baseline_ev = sum(
        (baseline[action] * action_ev[action] for action in ctx["actions"]),
        ZERO,
    )
    if arm == "frozen_equilibrium_reference":
        choice = reference_choice
        candidate_ev = reference_ev
        tied = reference_policy_tied
    else:
        if arm == "blocker_blind_population_heuristic":
            source_model = nominal_model if mode == "fixed" else model
            estimates = blind_estimates(ctx, hero_id, source_model["aggregate"])
        elif arm == "nuts_blocker_only_heuristic":
            source_model = nominal_model if mode == "fixed" else model
            estimates = nuts_estimates(ctx, hero_id, source_model["aggregate"])
            if estimates is None:
                row["abstention_reason"] = "unsupported_nuts_only_zero_allowed_mass"
                row["full_conditional_best_ev"] = full_ev
                row["full_conditional_choice"] = full_choice
                return row
        elif arm == "full_conditional_feature_policy":
            if mode == "fixed":
                estimates = nominal_ev_cache.get(hero_id)
            else:
                estimates = action_ev
            if estimates is None:
                row["abstention_reason"] = (
                    "unsupported_anchor_nominal_zero_compatible_mass"
                )
                row["full_conditional_best_ev"] = full_ev
                row["full_conditional_choice"] = full_choice
                return row
        else:
            raise AssertionError(arm)
        choice, tied = choose_margin(
            estimates, ctx["actions"], ctx["tie_tolerance"], margin,
        )
        candidate_ev = action_ev[choice]
    local_regret = full_ev - candidate_ev
    signed_delta = candidate_ev - reference_ev
    policy_loss = reference_ev - candidate_ev
    if policy_loss == 0:
        relative = ZERO
        relative_status = "resolved_equal_policy_value"
    elif abs(reference_ev) <= ctx["tie_tolerance"]:
        relative = None
        relative_status = "inconclusive_zero_reference_ev_denominator"
    else:
        relative = policy_loss / abs(reference_ev)
        relative_status = "resolved"
    row.update({
        "status": "covered",
        "choice": choice,
        "choice_tied_within_tolerance": tied,
        "candidate_ev": candidate_ev,
        "reference_ev": reference_ev,
        "baseline_ev": baseline_ev,
        "full_conditional_best_ev": full_ev,
        "full_conditional_choice": full_choice,
        "local_regret": local_regret,
        "signed_ev_delta_vs_reference": signed_delta,
        "policy_loss_vs_reference": policy_loss,
        "relative_policy_loss_vs_reference": relative,
        "relative_policy_loss_status": relative_status,
        "decision_flip_vs_reference": (
            choice != reference_choice and abs(signed_delta) > ctx["tie_tolerance"]
        ),
        "ev_gap_best_vs_second": gap,
        "exact_tie": exact_tie,
        "stratum": stratum,
        "within_non_inferiority_margin": local_regret <= ctx["margin_limit"],
        "within_absolute_loss_ceiling": local_regret <= ctx["ceiling"],
    })
    return row


def oracle_aggregate(rows, ctx):
    total_weight = sum((row["row_weight"] for row in rows), ZERO)
    covered = [row for row in rows if row["status"] == "covered"]
    covered_weight = sum((row["row_weight"] for row in covered), ZERO)
    abstained = [row for row in rows if row["status"] != "covered"]
    coverage = covered_weight / total_weight if total_weight > 0 else ZERO

    def weighted(field, subset=None):
        selected = covered if subset is None else subset
        weight_sum = sum((row["row_weight"] for row in selected), ZERO)
        if weight_sum <= 0:
            return None
        return sum(
            (row["row_weight"] * row[field] for row in selected), ZERO,
        ) / weight_sum

    def rate(field, subset=None):
        selected = covered if subset is None else subset
        weight_sum = sum((row["row_weight"] for row in selected), ZERO)
        if weight_sum <= 0:
            return None
        return sum(
            (row["row_weight"] for row in selected if row[field]), ZERO,
        ) / weight_sum

    candidate_ev = weighted("candidate_ev")
    reference_ev = weighted("reference_ev")
    baseline_ev = weighted("baseline_ev")
    full_ev = weighted("full_conditional_best_ev")
    local_regret = weighted("local_regret")
    signed_delta = weighted("signed_ev_delta_vs_reference")
    reference_minus_candidate = (
        reference_ev - candidate_ev
        if reference_ev is not None and candidate_ev is not None else None
    )
    if reference_minus_candidate is None:
        relative = None
        relative_status = "inconclusive_missing_ev"
    elif reference_minus_candidate == 0:
        relative = ZERO
        relative_status = "resolved_equal_policy_value"
    elif abs(reference_ev) <= ctx["tie_tolerance"]:
        relative = None
        relative_status = "inconclusive_zero_reference_ev_denominator"
    else:
        relative = reference_minus_candidate / abs(reference_ev)
        relative_status = "resolved"
    numerator = (
        candidate_ev - baseline_ev
        if candidate_ev is not None and baseline_ev is not None else None
    )
    denominator = (
        reference_ev - baseline_ev
        if reference_ev is not None and baseline_ev is not None else None
    )
    if denominator is None or numerator is None:
        recovery = ("inconclusive_missing_ev", None)
    elif denominator > ctx["tie_tolerance"]:
        recovery = ("resolved", numerator / denominator)
    elif abs(denominator) <= ctx["tie_tolerance"]:
        recovery = ("inconclusive_denominator_not_above_tolerance", None)
    else:
        recovery = ("inconclusive_nonpositive_denominator", None)
    max_row_regret = max((row["local_regret"] for row in covered), default=None)
    within_margin = local_regret <= ctx["margin_limit"] if local_regret is not None else None
    within_ceiling = max_row_regret <= ctx["ceiling"] if max_row_regret is not None else None
    if not covered or coverage < ctx["minimum_coverage"]:
        status = "inconclusive"
    elif within_margin and within_ceiling:
        status = "pass"
    else:
        status = "fail"
    strata = {}
    for stratum in ("near_indifference", "far_from_threshold"):
        subset = [row for row in covered if row["stratum"] == stratum]
        strata[stratum] = {
            "row_count": len(subset),
            "weighted_local_regret": weighted("local_regret", subset),
            "weighted_decision_flip_rate": rate("decision_flip_vs_reference", subset),
        }
    return {
        "total_row_count": len(rows),
        "covered_row_count": len(covered),
        "abstained_row_count": len(abstained),
        "abstained_row_ids": [row["row_id"] for row in abstained],
        "coverage": coverage,
        "weighted_candidate_ev": candidate_ev,
        "weighted_reference_ev": reference_ev,
        "weighted_baseline_ev": baseline_ev,
        "weighted_full_conditional_best_ev": full_ev,
        "weighted_local_regret": local_regret,
        "weighted_signed_ev_delta_vs_reference": signed_delta,
        "weighted_policy_loss_vs_reference": reference_minus_candidate,
        "weighted_relative_policy_loss_vs_reference": relative,
        "relative_policy_loss_status": relative_status,
        "decision_flip_count": sum(
            1 for row in covered if row["decision_flip_vs_reference"]
        ),
        "weighted_decision_flip_rate": rate("decision_flip_vs_reference"),
        "exact_tie_count": sum(1 for row in covered if row["exact_tie"]),
        "max_row_local_regret": max_row_regret,
        "non_inferiority": {
            "status": status,
            "within_non_inferiority_margin": within_margin,
            "within_absolute_loss_ceiling": within_ceiling,
        },
        "baseline_relative_recovery": {
            "status": recovery[0],
            "ratio": recovery[1],
        },
        "strata": strata,
    }


def verify_summary(actual, expected):
    for field in (
        "total_row_count", "covered_row_count", "abstained_row_count",
        "abstained_row_ids", "decision_flip_count", "exact_tie_count",
    ):
        assert actual[field] == expected[field], (field, actual[field], expected[field])
    for field in (
        "coverage", "weighted_candidate_ev", "weighted_reference_ev",
        "weighted_baseline_ev", "weighted_full_conditional_best_ev",
        "weighted_local_regret", "weighted_signed_ev_delta_vs_reference",
        "weighted_policy_loss_vs_reference",
        "weighted_relative_policy_loss_vs_reference",
        "weighted_decision_flip_rate", "max_row_local_regret",
    ):
        close(actual[field], expected[field])
    assert actual["relative_policy_loss_status"] == expected["relative_policy_loss_status"]
    assert actual["non_inferiority"]["status"] == expected["non_inferiority"]["status"]
    for field in ("within_non_inferiority_margin", "within_absolute_loss_ceiling"):
        assert actual["non_inferiority"][field] == expected["non_inferiority"][field]
    assert actual["baseline_relative_recovery"]["status"] == (
        expected["baseline_relative_recovery"]["status"]
    )
    close(
        actual["baseline_relative_recovery"]["ratio"],
        expected["baseline_relative_recovery"]["ratio"],
    )
    for stratum in ("near_indifference", "far_from_threshold"):
        assert actual["strata"][stratum]["row_count"] == expected["strata"][stratum]["row_count"]
        close(
            actual["strata"][stratum]["weighted_local_regret"],
            expected["strata"][stratum]["weighted_local_regret"],
        )
        close(
            actual["strata"][stratum]["weighted_decision_flip_rate"],
            expected["strata"][stratum]["weighted_decision_flip_rate"],
        )


def verify_report(report, raw_campaign):
    assert report["schema"] == ablation.REPORT_SCHEMA
    assert report["campaign_id"] == raw_campaign["campaign_id"]
    assert report["campaign_sha256"].startswith("sha256:")
    contexts = {
        raw_context["context_id"]: parse_context(raw_context, raw_campaign)
        for raw_context in raw_campaign["contexts"]
    }
    report_contexts = {context["context_id"]: context for context in report["contexts"]}
    assert set(report_contexts) == set(contexts)
    reference_by_context = {}
    action_ev_cache = {}
    nominal_ev_cache = {}
    for context_id, ctx in contexts.items():
        public = report_contexts[context_id]
        assert public["context_split"] == ctx["context_split"]
        assert public["board_family"] == ctx["board_family"]
        assert public["range_family"] == ctx["range_family"]
        assert public["actions"] == ctx["actions"]
        assert public["context_sha256"].startswith("sha256:")
        assert public["source_campaign_sha256"].startswith("sha256:")
        assert set(public["top_rank_opponent_combo_ids"]) == ctx["nuts_ids"]
        assert public["reference_equilibrium"]["all_certificates_hold"] is True
        assert public["reference_equilibrium"]["hero_references"].keys() == ctx["heroes"].keys()
        refs = {}
        for hero_id in ctx["heroes"]:
            public_ref = public["reference_equilibrium"]["hero_references"][hero_id]
            data = ctx["hero_data"][hero_id]
            close(public_ref["hero_compatible_weight"], data["compatible_weight"])
            close(public_ref["blocked_top_rank_weight"], data["blocked_nuts_weight"])
            close(public_ref["blocked_top_rank_fraction"],
                  data["blocked_nuts_weight"] / data["nuts_weight"])
            assert public_ref["blocks_top_rank_combo"] == (len(data["blocked_nuts"]) > 0)
            if data["compatible_weight"] <= 0:
                assert public_ref["status"] == "unsupported_zero_compatible_mass"
                refs[hero_id] = None
                continue
            matrix = data["matrix"]
            for row_index, row in enumerate(matrix):
                for col_index, value in enumerate(row):
                    close(public_ref["matrix"][row_index][col_index], value)
            _, _, value = solve_zero_sum_oracle(matrix)
            close(public_ref["value"], value)
            hero_probabilities = [
                public_ref["hero_policy"][action] for action in ctx["actions"]
            ]
            opponent_probabilities = [
                public_ref["opponent_policy"][action] for action in ACTIONS
            ]
            assert all(item >= -1e-12 for item in hero_probabilities + opponent_probabilities)
            assert abs(sum(hero_probabilities) - 1.0) <= 1e-9
            assert abs(sum(opponent_probabilities) - 1.0) <= 1e-9
            reported_value = public_ref["value"]
            for column in range(len(ACTIONS)):
                expected = sum(
                    hero_probabilities[row] * float(matrix[row][column])
                    for row in range(len(ctx["actions"]))
                )
                assert expected >= reported_value - 1e-9, (context_id, hero_id, column)
            for row in range(len(ctx["actions"])):
                expected = sum(
                    float(matrix[row][column]) * opponent_probabilities[column]
                    for column in range(len(ACTIONS))
                )
                assert expected <= reported_value + 1e-9, (context_id, hero_id, row)
            profile_value = sum(
                hero_probabilities[row] * float(matrix[row][column]) *
                opponent_probabilities[column]
                for row in range(len(ctx["actions"]))
                for column in range(len(ACTIONS))
            )
            close(profile_value, reported_value, tol=1e-9)
            max_probability = max(hero_probabilities)
            tied_indices = [
                index for index, probability in enumerate(hero_probabilities)
                if abs(probability - max_probability) <= 1e-12
            ]
            expected_choice = ctx["actions"][tied_indices[0]]
            assert public_ref["reference_choice"] == expected_choice
            assert public_ref["reference_choice_tied"] == (len(tied_indices) > 1)
            refs[hero_id] = (
                {
                    action: F(public_ref["hero_policy"][action]).limit_denominator(10 ** 9)
                    for action in ctx["actions"]
                },
                expected_choice,
                len(tied_indices) > 1,
            )
        reference_by_context[context_id] = refs
        action_ev_cache[context_id] = {
            model_id: model_action_evs(ctx, model)
            for model_id, model in ctx["models"].items()
        }
        nominal_model = ctx["models"][ctx["nominal_id"]]
        nominal_ev_cache[context_id] = action_ev_cache[context_id][ctx["nominal_id"]]
        assert nominal_model["model_split"] == "nominal"

    # Verify tuning exactly over development nominal models only.
    grid = [F(value) for value in raw_campaign["tuning"]["safety_margin_grid"]]
    tuning = report["tuning"]
    assert set(tuning) == set(CANDIDATE_ARMS)
    selected_margins = {}
    for arm in CANDIDATE_ARMS:
        assert tuning[arm]["max_tuning_states"] == raw_campaign["tuning"]["max_tuning_states"]
        assert tuning[arm]["tuning_states_examined"] == len(grid)
        assert tuning[arm]["realized_feature_count"] <= (
            raw_campaign["tuning"]["max_feature_dimensions"]
        )
        assert tuning[arm]["feature_dimensions"] == list(ablation.ARM_FEATURES[arm])
        assert set(tuning[arm]["feature_exclusions"]) == set(ablation.ARM_EXCLUSIONS[arm])
        evaluations = tuning[arm]["development_nominal_evaluations"]
        assert len(evaluations) == len(grid)
        available = []
        for index, margin in enumerate(grid):
            total_weight = ZERO
            total_value = ZERO
            covered_count = 0
            for context_id, ctx in contexts.items():
                if ctx["context_split"] != "development":
                    continue
                model = ctx["models"][ctx["nominal_id"]]
                refs = reference_by_context[context_id]
                for hero_id in ctx["heroes"]:
                    ref_policy, ref_choice, ref_tied = refs[hero_id]
                    row = oracle_row(
                        ctx, model, model, hero_id, arm, "adaptation", margin,
                        ref_policy, ref_choice, ref_tied,
                        action_ev_cache[context_id], nominal_ev_cache[context_id],
                    )
                    if row["status"] != "covered":
                        continue
                    covered_count += 1
                    total_weight += row["row_weight"]
                    total_value += row["row_weight"] * row["candidate_ev"]
            expected_ev = total_value / total_weight if total_weight > 0 else None
            close(evaluations[index]["safety_margin"], margin)
            assert evaluations[index]["covered_row_count"] == covered_count
            close(evaluations[index]["development_nominal_weighted_ev"], expected_ev)
            if expected_ev is not None:
                available.append((expected_ev, margin))
        if available:
            selected = available[0]
            for candidate in available[1:]:
                if candidate[0] > selected[0]:
                    selected = candidate
            assert tuning[arm]["selected_safety_margin"] == float(selected[1])
            assert tuning[arm]["tuning_status"] == "selected_on_development_nominal_models"
            selected_margins[arm] = selected[1]
        else:
            assert tuning[arm]["selected_safety_margin"] == float(grid[0])
            assert tuning[arm]["tuning_status"] == "inconclusive_no_covered_development_rows"
            selected_margins[arm] = grid[0]

    # Verify every row, summary, and split aggregation against the oracle.
    oracle_rows_tagged = []
    for context_id, ctx in contexts.items():
        public = report_contexts[context_id]
        report_models = {model["model_id"]: model for model in public["models"]}
        assert set(report_models) == set(ctx["models"])
        for model_id, model in ctx["models"].items():
            assert report_models[model_id]["model_split"] == model["model_split"]
            for action in ACTIONS:
                close(
                    report_models[model_id]["aggregate_response_frequencies"][action],
                    model["aggregate"][action],
                )
            nominal_model = ctx["models"][ctx["nominal_id"]]
            refs = reference_by_context[context_id]
            for mode in ("fixed", "adaptation"):
                for arm in ARMS:
                    margin = (
                        None if arm == "frozen_equilibrium_reference"
                        else selected_margins[arm]
                    )
                    expected_rows = {}
                    for hero_id in ctx["heroes"]:
                        ref_policy, ref_choice, ref_tied = refs[hero_id]
                        expected_rows[hero_id] = oracle_row(
                            ctx, model, nominal_model, hero_id, arm, mode,
                            margin, ref_policy, ref_choice, ref_tied,
                            action_ev_cache[context_id], nominal_ev_cache[context_id],
                        )
                        oracle_rows_tagged.append({
                            "context_split": ctx["context_split"],
                            "model_split": model["model_split"],
                            "mode": mode,
                            "arm": arm,
                            "row": expected_rows[hero_id],
                        })
                    actual_rows = {
                        row["row_id"]: row
                        for row in report_models[model_id][f"{mode}_evaluation"][arm]["rows"]
                    }
                    assert set(actual_rows) == set(expected_rows)
                    for hero_id, expected in expected_rows.items():
                        actual = actual_rows[hero_id]
                        for field in (
                            "status", "abstention_reason", "choice",
                            "choice_tied_within_tolerance",
                            "full_conditional_choice", "exact_tie", "stratum",
                            "relative_policy_loss_status",
                            "within_non_inferiority_margin",
                            "within_absolute_loss_ceiling",
                            "decision_flip_vs_reference",
                            "blocks_top_rank_combo",
                        ):
                            assert actual[field] == expected[field], (
                                context_id, model_id, mode, arm, hero_id,
                                field, actual[field], expected[field],
                            )
                        for field in (
                            "row_weight", "candidate_ev", "reference_ev",
                            "baseline_ev", "full_conditional_best_ev",
                            "local_regret", "signed_ev_delta_vs_reference",
                            "policy_loss_vs_reference",
                            "relative_policy_loss_vs_reference",
                            "ev_gap_best_vs_second",
                        ):
                            close(actual[field], expected[field])
                    expected_summary = oracle_aggregate(
                        list(expected_rows.values()), ctx,
                    )
                    verify_summary(
                        report_models[model_id][f"{mode}_evaluation"][arm]["summary"],
                        expected_summary,
                    )

    def oracle_group(group_fields, group_value):
        result = {}
        for mode in ("fixed", "adaptation"):
            result[mode] = {}
            for arm in ARMS:
                rows = [
                    item["row"] for item in oracle_rows_tagged
                    if item["mode"] == mode and item["arm"] == arm and
                    all(item[field] == value for field, value in zip(group_fields, group_value))
                ]
                if rows:
                    ctx = next(iter(contexts.values()))
                    result[mode][arm] = oracle_aggregate(rows, ctx)
        return result

    for split in ("development", "held_out"):
        expected = oracle_group(("context_split",), (split,))
        actual = report["context_split_summary"][split]
        for mode in ("fixed", "adaptation"):
            assert set(actual[mode]) == set(expected[mode])
            for arm in ARMS:
                verify_summary(actual[mode][arm], expected[mode][arm])
    for model_split in ("nominal", "compatible", "held_out", "misspecified"):
        expected = oracle_group(("model_split",), (model_split,))
        actual = report["model_split_summary"][model_split]
        for mode in ("fixed", "adaptation"):
            assert set(actual[mode]) == set(expected[mode])
            for arm in ARMS:
                verify_summary(actual[mode][arm], expected[mode][arm])
    for context_split in ("development", "held_out"):
        for model_split in ("nominal", "compatible", "held_out", "misspecified"):
            key = f"{context_split}/{model_split}"
            expected = oracle_group(
                ("context_split", "model_split"), (context_split, model_split),
            )
            actual = report["combined_split_summary"][key]
            for mode in ("fixed", "adaptation"):
                assert set(actual[mode]) == set(expected[mode])
                for arm in ARMS:
                    verify_summary(actual[mode][arm], expected[mode][arm])

    # Structured feature exclusions prevent blocker leakage into the blind arm.
    blind_exclusions = set(report["tuning"]["blocker_blind_population_heuristic"][
        "feature_exclusions"
    ])
    assert {
        "hero_conditioned_compatible_range_removal",
        "fold_conditioned_blockers",
        "unblocker_fold_removal_effect",
        "per_combo_model_response_policies",
        "top_rank_nuts_blocker_features",
    } <= blind_exclusions
    nuts_exclusions = set(report["tuning"]["nuts_blocker_only_heuristic"][
        "feature_exclusions"
    ])
    assert {
        "fold_conditioned_blockers",
        "unblocker_fold_removal_effect",
        "per_combo_model_response_policies",
    } <= nuts_exclusions
    full_exclusions = set(report["tuning"]["full_conditional_feature_policy"][
        "feature_exclusions"
    ])
    assert "hidden_opponent_combo_identity" in full_exclusions
    assert "fold_conditioned_blockers" not in full_exclusions
    assert "unblocker_fold_removal_effect" not in full_exclusions

    # Compatible models share aggregate frequencies; aggregate-only arms cannot
    # change choices with per-combo policies, while the full arm can.
    dev = report_contexts["dev-board-range-v1"]
    dev_ctx = contexts["dev-board-range-v1"]
    compatible_ids = [
        model["model_id"] for model in dev["models"]
        if model["model_split"] == "compatible"
    ]
    assert len(compatible_ids) == 2
    for arm in (
        "blocker_blind_population_heuristic", "nuts_blocker_only_heuristic",
    ):
        choices = {
            hero_id: {
                row["choice"]
                for model in dev["models"] if model["model_id"] in compatible_ids
                for row in model["adaptation_evaluation"][arm]["rows"]
                if row["row_id"] == hero_id
            }
            for hero_id in dev_ctx["heroes"]
        }
        assert all(len(values) == 1 for values in choices.values())
    full_choices = {
        model_id: tuple(
            row["choice"] for row in dev["models"][index][
                "adaptation_evaluation"
            ]["full_conditional_feature_policy"]["rows"]
        )
        for index, model_id in enumerate(
            model["model_id"] for model in dev["models"]
        )
        if model_id in compatible_ids
    }
    assert len(set(full_choices.values())) > 1

    # Equal policy actions give exactly zero relative loss, even when combo EVs
    # differ across models and rows.
    equal_policy_rows = []
    for context in report["contexts"]:
        for model in context["models"]:
            for row in model["adaptation_evaluation"][
                "full_conditional_feature_policy"
            ]["rows"]:
                if (row["status"] == "covered" and row["choice"] == row["reference_choice"]):
                    assert row["signed_ev_delta_vs_reference"] == 0
                    assert row["policy_loss_vs_reference"] == 0
                    assert row["relative_policy_loss_vs_reference"] == 0
                    equal_policy_rows.append(row)
    assert equal_policy_rows
    assert len({row["reference_ev"] for row in equal_policy_rows}) > 1

    # Fixed and adapted choices separate, and held-out fixtures are reported.
    raised = next(
        model for model in dev["models"]
        if model["model_id"] == "compatible-raised"
    )
    assert raised["fixed_evaluation"]["full_conditional_feature_policy"][
        "summary"
    ]["weighted_candidate_ev"] != raised["adaptation_evaluation"][
        "full_conditional_feature_policy"
    ]["summary"]["weighted_candidate_ev"]
    heldout = report_contexts["heldout-board-range-v1"]
    assert heldout["context_split"] == "held_out"
    assert heldout["board"] != dev["board"]
    assert heldout["board_family"] != dev["board_family"]
    assert heldout["range_family"] != dev["range_family"]
    assert set(report["validation"]["held_out_context_ids"]) == {"heldout-board-range-v1"}
    assert set(report["validation"]["held_out_model_ids"]) == {
        "heldout-no-raise", "misspecified-call-all",
    }
    assert report["validation"]["tuning_budget_matched_across_candidate_arms"] is True
    assert report["validation"]["feature_budget_matched_across_candidate_arms"] is True
    assert report["validation"]["reference_certificates_hold"] is True
    assert report["validation"]["fixed_models_separate_from_adaptation"] is True
    assert report["validation"]["inconclusive_cases"]
    assert report["scope"]["new_cfr_engine"] is False
    assert report["scope"]["population_validity"] is False
    assert report["scope"]["live_assistance"] is False
    assert report["scope"]["runtime_dependency_added"] is False
    assert report["scope"]["global_equilibrium_claim"] is False
    assert report["scope"]["full_conditional_feature_policy_not_clairvoyant"] is True
    assert report["scope"]["independent_full_game_best_response"].startswith(
        "unsupported"
    )


def write_temp(raw, directory):
    path = Path(directory) / "campaign.json"
    path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    return path


def load_base():
    return json.loads(FIXTURE.read_text())


def test_zero_compatible_mass_abstains():
    raw = load_base()
    for raw_context in raw["contexts"]:
        source = raw_context["source_campaign"]
        hero_card_prefix = source["hero_range"][0]["cards"]
        source["hero_range"] = [entry for entry in source["hero_range"]
                                if entry["cards"] == hero_card_prefix]
        # Keep the O3-equivalent opponent combo, which shares three cards with
        # the first hero combo in both the development and shifted contexts.
        hero_rank_suit = source["hero_range"][0]["cards"][:2]
        kept_opponent = next(
            entry for entry in source["opponent_range"]
            if entry["cards"].startswith(hero_rank_suit)
        )
        source["opponent_range"] = [kept_opponent]
        for model in source["models"]:
            model["policies"] = {
                kept_opponent["combo_id"]: {
                    "fold": "1/2", "call": "1/2", "raise": "0",
                }
            }
    with tempfile.TemporaryDirectory() as tmp:
        report = ablation.run_campaign(write_temp(raw, tmp))
    for context in report["contexts"]:
        for hero_ref in context["reference_equilibrium"]["hero_references"].values():
            assert hero_ref["status"] == "unsupported_zero_compatible_mass"
        for model in context["models"]:
            for mode in ("fixed", "adaptation"):
                for arm in ARMS:
                    evaluation = model[f"{mode}_evaluation"][arm]
                    summary = evaluation["summary"]
                    assert summary["covered_row_count"] == 0
                    assert summary["abstained_row_count"] == 1
                    assert summary["coverage"] == 0
                    assert summary["weighted_candidate_ev"] is None
                    assert summary["weighted_local_regret"] is None
                    assert summary["baseline_relative_recovery"]["status"] == (
                        "inconclusive_missing_ev"
                    )
                    assert summary["non_inferiority"]["status"] == "inconclusive"
                    row = evaluation["rows"][0]
                    assert row["status"] == "abstain"
                    assert row["abstention_reason"] == (
                        "unsupported_zero_compatible_mass"
                    )
    assert report["validation"]["unsupported_cases"]
    assert all(
        "abstained rows" in case
        for case in report["validation"]["unsupported_cases"]
        if case.startswith(("dev-board-range-v1/", "heldout-board-range-v1/"))
    )


def test_rejections():
    base = load_base()
    with tempfile.TemporaryDirectory() as tmp:
        def expect(raw, fragment):
            try:
                ablation.run_campaign(write_temp(raw, tmp))
                raise AssertionError(f"campaign was accepted: {fragment}")
            except ablation.CampaignError as error:
                assert fragment in str(error), (str(error), fragment)

        shared_board = copy.deepcopy(base)
        shared_board["contexts"][1]["board_family"] = (
            shared_board["contexts"][0]["board_family"]
        )
        expect(shared_board, "must not share a board_family")

        shared_range = copy.deepcopy(base)
        shared_range["contexts"][1]["range_family"] = (
            shared_range["contexts"][0]["range_family"]
        )
        expect(shared_range, "must not share a range_family")

        duplicate_context = copy.deepcopy(base)
        duplicate_context["contexts"][1]["source_campaign"] = copy.deepcopy(
            duplicate_context["contexts"][0]["source_campaign"]
        )
        expect(duplicate_context, "must not duplicate the exact declared game context")

        duplicate_grid = copy.deepcopy(base)
        duplicate_grid["tuning"]["safety_margin_grid"] = ["0", "1/2", "1/2"]
        expect(duplicate_grid, "must not contain duplicates")

        unsorted_grid = copy.deepcopy(base)
        unsorted_grid["tuning"]["safety_margin_grid"] = ["1/2", "0"]
        expect(unsorted_grid, "sorted in ascending order")

        small_state_budget = copy.deepcopy(base)
        small_state_budget["tuning"]["max_tuning_states"] = 2
        expect(small_state_budget, "max_tuning_states")

        small_feature_budget = copy.deepcopy(base)
        small_feature_budget["tuning"]["max_feature_dimensions"] = 2
        expect(small_feature_budget, "feature budget")

        bad_baseline = copy.deepcopy(base)
        bad_baseline["baseline"] = "best_response"
        expect(bad_baseline, "baseline must be one of")

        bad_margin = copy.deepcopy(base)
        bad_margin["non_inferiority_margin_ev"] = "-1"
        expect(bad_margin, "outside its supported range")

        no_heldout_models = copy.deepcopy(base)
        for raw_context in no_heldout_models["contexts"]:
            source = raw_context["source_campaign"]
            source["models"] = [
                model for model in source["models"]
                if model["model_split"] not in {"held_out", "misspecified"}
            ]
            for model in source["models"]:
                if model["model_id"] == "compatible-no-raise":
                    model["model_split"] = "compatible"
                    model["model_id"] = "compatible-no-raise"
        # The original compatible-no-raise was renamed to heldout-no-raise in
        # the fixture; restore its split in a way that keeps aggregate folds.
        for raw_context in no_heldout_models["contexts"]:
            source = raw_context["source_campaign"]
            for model in source["models"]:
                if model["model_id"] == "heldout-no-raise":
                    model["model_split"] = "compatible"
        expect(no_heldout_models, "held_out or misspecified model family")

        bad_source = copy.deepcopy(base)
        bad_source["contexts"][0]["source_campaign"]["models"][1]["policies"][
            next(iter(bad_source["contexts"][0]["source_campaign"]["models"][1][
                "policies"
            ]))
        ]["fold"] = "1"
        expect(bad_source, "source_campaign is invalid")

        different_actions = copy.deepcopy(base)
        different_actions["contexts"][1]["source_campaign"]["actions"] = [
            "check", "bet:10chips",
        ]
        expect(different_actions, "identical legal action vocabularies")

        different_pot = copy.deepcopy(base)
        different_pot["contexts"][1]["source_campaign"]["pot"] = 21
        expect(different_pot, "identical pot, stack, rake and hero reach")


def test_physical_blockers_and_conditional_masses():
    blocker = ablation.blocker
    hero = blocker.parse_cards("AsQsJsTs", "hero", 4)
    unblocked_hero = blocker.parse_cards("AhKhQhJh", "hero", 4)
    cards = ("As2c3c4c", "5c6c7c8c", "9cTcJcQc")
    policies = (
        {"fold": ONE, "call": ZERO, "raise": ZERO},
        {"fold": ZERO, "call": ONE, "raise": ZERO},
        {"fold": F("1/2"), "call": ZERO, "raise": F("1/2")},
    )
    entries = []
    for index, (text, weight, policy) in enumerate(zip(cards, (2, 3, 1), policies)):
        hand = blocker.parse_cards(text, "opponent", 4)
        entries.append({
            "combo_id": str(index), "mask": blocker.cards_mask(hand),
            "weight": F(weight), "policy": policy,
        })
    unchanged = blocker.conditional_masses(unblocked_hero, entries)
    assert unchanged["blocked_combos"] == []
    assert unchanged["compatible_mass"] == F(6)
    filtered = blocker.conditional_masses(hero, entries)
    assert filtered["blocked_combos"] == [{"combo_id": "0", "shared_card_count": 1}]
    assert filtered["reference_mass"] == F(6)
    assert filtered["compatible_mass"] == F(4)
    assert filtered["response_mass"] == {
        "fold": F("1/2"), "call": F(3), "raise": F("1/2"),
    }
    assert filtered["response_probability"] == {
        "fold": F("1/8"), "call": F("3/4"), "raise": F("1/8"),
    }
    empty = blocker.conditional_masses(hero, entries[:1])
    assert empty["classification"] == "zero_compatible_mass"
    assert empty["compatible_mass"] == ZERO
    assert all(value is None for value in empty["response_probability"].values())

    # A global suit rotation preserves physical intersections and all masses.
    def rotate(card):
        return card % 13 + 13 * ((card // 13 + 1) % 4)

    rotated = []
    for entry, text in zip(entries, cards):
        hand = blocker.parse_cards(text, "opponent", 4)
        rotated.append({**entry, "mask": blocker.cards_mask(tuple(map(rotate, hand)))})
    assert blocker.conditional_masses(tuple(map(rotate, hero)), rotated) == filtered


def test_plo4_cards_and_ties():
    blocker = ablation.blocker
    board = blocker.parse_cards("2c7d9hKs3d", "board", 5)
    hole = blocker.parse_cards("AsQsJsTs", "hole", 4)
    # Independent five-card oracle enumerates exactly two private and three board cards.
    independent_hole = parse_cards("AsQsJsTs")
    independent_board = parse_cards("2c7d9hKs3d")
    expected = max(rank5(private + public)
                   for private in combinations(independent_hole, 2)
                   for public in combinations(independent_board, 3))
    assert blocker.omaha_rank(hole, board) == expected
    try:
        blocker.parse_cards("AsAsJsTs", "hole", 4)
    except blocker.CampaignError as error:
        assert "duplicate cards" in str(error)
    else:
        raise AssertionError("duplicate physical cards were accepted")
    # The same physical combo in a different order is still a duplicate.
    duplicate = [
        {"combo_id": "first", "cards": "AsQsJsTs", "weight": 1},
        {"combo_id": "second", "cards": "TsJsQsAs", "weight": 1},
    ]
    try:
        blocker.parse_range(duplicate, "range", blocker.cards_mask(board), 0,
                            positive=True, max_entries=2)
    except blocker.CampaignError as error:
        assert "duplicates another combo" in str(error)
    else:
        raise AssertionError("duplicate physical combo was accepted")
    overlap = [{"combo_id": "overlap", "cards": "2cQsJsTs", "weight": 1}]
    try:
        blocker.parse_range(overlap, "range", blocker.cards_mask(board), 0,
                            positive=True, max_entries=1)
    except blocker.CampaignError as error:
        assert "overlap the board" in str(error)
    else:
        raise AssertionError("board collision was accepted")
    actions = ["check", "bet:10chips"]
    assert ablation.choose_with_margin(
        {"check": ZERO, "bet:10chips": ZERO}, actions, ZERO, ZERO
    ) == ("check", True)


def test_reference_matrices_match_independent_physical_range_oracle():
    raw = json.loads(FIXTURE.read_text())
    raw_context = next(c for c in raw["contexts"] if c["context_split"] == "development")
    oracle = parse_context(raw_context, raw)
    campaign = ablation.parse_campaign(raw, FIXTURE.read_bytes())
    context = next(c for c in campaign["contexts"] if c["context_id"] == raw_context["context_id"])
    actual = ablation.compute_context_reference(context)["hero_references"]
    checked = 0
    for hero_id, expected in oracle["hero_data"].items():
        if expected["compatible_weight"] > 0:
            assert actual[hero_id]["matrix"] == expected["matrix"]
            checked += 1
    assert checked > 0


def test_conditional_check_ev_uses_only_compatible_mass():
    raw = json.loads(FIXTURE.read_text())
    source = next(c["source_campaign"] for c in raw["contexts"]
                  if c["context_split"] == "development")
    source["models"] = [m for m in source["models"]
                        if m["model_split"] in ("nominal", "compatible")]
    parsed = ablation.blocker.parse_campaign(source, json.dumps(source).encode())
    result = ablation.blocker.evaluate_exact(parsed)
    rows = {r["row_id"]: r for r in result["models"][0]["hero_rows"]}
    board = parse_cards(source["board"])
    pot = F(source["pot"]) - F(source["rake"])
    checked = 0
    for hero in source["hero_range"]:
        hole = parse_cards(hero["cards"])
        positive = [o for o in source["opponent_range"] if F(o["weight"]) > 0]
        compatible = [o for o in positive if not set(hole) & set(parse_cards(o["cards"]))]
        if not compatible or len(compatible) == len(positive):
            continue
        hero_rank = omaha_rank(hole, board)
        total = ZERO
        for opponent in compatible:
            rank = omaha_rank(parse_cards(opponent["cards"]), board)
            payoff = pot if hero_rank > rank else pot / 2 if hero_rank == rank else ZERO
            total += F(opponent["weight"]) * payoff
        mass = sum((F(o["weight"]) for o in compatible), ZERO)
        assert rows[hero["combo_id"]]["action_ev"][source["actions"][0]] == total / mass
        checked += 1
    assert checked > 0


def test_synthetic_development_fixture_demonstrates_conditional_blocker_effect():
    report = ablation.run_campaign(FIXTURE)
    context = next(row for row in report["contexts"]
                   if row["context_id"] == "dev-board-range-v1")
    assert context["context_split"] == "development"
    model = next(row for row in context["models"] if row["model_id"] == "nominal-balanced")
    arms = model["adaptation_evaluation"]
    blind = next(row for row in arms["blocker_blind_population_heuristic"]["rows"]
                 if row["row_id"] == "H1-AsQsJsTs")
    nuts_only = next(row for row in arms["nuts_blocker_only_heuristic"]["rows"]
                     if row["row_id"] == "H1-AsQsJsTs")
    conditional = next(row for row in arms["full_conditional_feature_policy"]["rows"]
                       if row["row_id"] == "H1-AsQsJsTs")

    # This is an explicitly synthetic mechanism demonstration: the aggregate
    # proxy chooses a small bet, while per-combo conditional responses choose
    # check. It is not a solver-derived or population result.
    assert blind["choice"] == nuts_only["choice"] == "bet:10chips"
    assert conditional["choice"] == "check"
    close(blind["candidate_ev"], -2.75)
    close(conditional["candidate_ev"], 0.0)
    assert context["context_split"] == "development"
    assert report["scope"]["population_validity"] is False


def main():
    raw = load_base()
    report = ablation.run_campaign(FIXTURE)
    verify_report(report, raw)
    test_zero_compatible_mass_abstains()
    test_rejections()
    test_synthetic_development_fixture_demonstrates_conditional_blocker_effect()
    test_physical_blockers_and_conditional_masses()
    test_plo4_cards_and_ties()
    test_reference_matrices_match_independent_physical_range_oracle()
    test_conditional_check_ev_uses_only_compatible_mass()
    print("PLO4 river blocker-ablation oracle tests passed")


if __name__ == "__main__":
    main()
