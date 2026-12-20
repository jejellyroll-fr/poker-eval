#!/usr/bin/env python3
"""Independent oracle and contract checks for the bounded PLO4 benchmark."""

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
sys.path.insert(0, str(ROOT / "research" / "population_calibration"))
import plo4_blocker_sensitivity as bench

FIXTURE = ROOT / "research/population_calibration/fixtures/plo4-blocker-sensitivity-v1.json"
CAMPAIGN455 = ROOT / "tests/fixtures/strategy_conditional_mass_v1.json"
RANKS = "23456789TJQKA"
SUITS = "cdhs"


def F(value):
    return Fraction(str(value))


def close(actual, expected, tol=1e-12):
    if expected is None:
        assert actual is None, (actual, expected)
    else:
        assert actual is not None, (actual, expected)
        assert isclose(actual, float(expected), rel_tol=tol, abs_tol=tol), (
            actual, float(expected)
        )


def parse_card_text(text):
    return RANKS.index(text[0]) + 13 * SUITS.index(text[1])


def parse_cards_text(text):
    return tuple(parse_card_text(text[i:i + 2]) for i in range(0, len(text), 2))


def card_text(card):
    return RANKS[card % 13] + SUITS[card // 13]


def rank5_oracle(cards):
    ranks = sorted((card % 13 for card in cards), reverse=True)
    suits = [card // 13 for card in cards]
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


def omaha_rank_oracle(hole, board):
    best = None
    for two in combinations(hole, 2):
        for three in combinations(board, 3):
            rank = rank5_oracle(two + three)
            if best is None or rank > best:
                best = rank
    return best


def outcome_oracle(hero_rank, opponent_rank):
    if hero_rank > opponent_rank:
        return "win"
    if hero_rank < opponent_rank:
        return "lose"
    return "tie"


def choose_oracle(evs, actions, tolerance):
    best = max(evs[action] for action in actions)
    tied = [action for action in actions if best - evs[action] <= tolerance]
    assert tied
    return tied[0], best, len(tied) > 1


def normalized_models(raw):
    positive = {
        entry["combo_id"]: F(entry["weight"])
        for entry in raw["opponent_range"] if F(entry["weight"]) > 0
    }
    total = sum(positive.values(), Fraction(0))
    out = []
    for model in raw["models"]:
        policies = {
            combo_id: {
                action: F(model["policies"][combo_id][action])
                for action in ("fold", "call", "raise")
            }
            for combo_id in positive
        }
        aggregate = {
            action: sum(
                positive[combo_id] * policies[combo_id][action]
                for combo_id in positive
            ) / total
            for action in ("fold", "call", "raise")
        }
        out.append({
            "model_id": model["model_id"],
            "model_split": model["model_split"],
            "policies": policies,
            "aggregate": aggregate,
        })
    return out


def nearest_rank_oracle(values, numerator, denominator):
    ordered = sorted(values)
    rank = max(1, (numerator * len(ordered) + denominator - 1) // denominator)
    return ordered[min(rank - 1, len(ordered) - 1)]


def verify_report(report):
    raw = json.loads(FIXTURE.read_text())
    board = parse_cards_text(raw["board"])
    dead = parse_cards_text(raw["dead"])
    actions = raw["actions"]
    response_actions = raw["response_actions"]
    pot = F(raw["pot"])
    rake = F(raw["rake"])
    stack = F(raw["stack"])
    effective_pot = pot - rake
    hero_reach = F(raw["hero_reach"])
    tie_tolerance = F(raw["tie_tolerance"])
    aggregate_tolerance = F(raw["aggregate_tolerance"])
    bets = {
        action: F(action.split(":", 1)[1].removesuffix("chips"))
        for action in actions[1:]
    }

    assert report["schema"] == bench.REPORT_SCHEMA
    assert report["campaign_id"] == raw["campaign_id"]
    assert len(report["campaign_sha256"]) == 7 + 64
    assert report["campaign_sha256"] == "sha256:" + report["campaign_sha256"].split(":")[1]
    assert report["context_sha256"].startswith("sha256:")
    assert report["model_set_sha256"].startswith("sha256:")
    assert report["board"] == raw["board"]
    assert report["dead"] == raw["dead"]
    assert report["actions"] == actions
    assert report["response_actions"] == response_actions
    close(report["pot"], pot)
    close(report["stack"], stack)
    close(report["rake"], rake)
    close(report["effective_pot"], effective_pot)
    close(report["hero_reach"], hero_reach)
    close(report["tie_tolerance"], tie_tolerance)
    close(report["aggregate_tolerance"], aggregate_tolerance)

    heroes = []
    for hero_raw in raw["hero_range"]:
        cards = parse_cards_text(hero_raw["cards"])
        assert not (set(cards) & (set(board) | set(dead)))
        heroes.append({
            "combo_id": hero_raw["combo_id"],
            "cards": cards,
            "mask": {card for card in cards},
            "weight": F(hero_raw["weight"]),
            "rank": omaha_rank_oracle(cards, board),
        })
    hero_total = sum(entry["weight"] for entry in heroes)
    for entry in heroes:
        entry["normalized_weight"] = entry["weight"] / hero_total

    opponents = []
    positive_opponents = []
    for raw_entry in raw["opponent_range"]:
        cards = parse_cards_text(raw_entry["cards"])
        assert not (set(cards) & (set(board) | set(dead)))
        entry = {
            "combo_id": raw_entry["combo_id"],
            "cards": cards,
            "mask": {card for card in cards},
            "weight": F(raw_entry["weight"]),
            "rank": omaha_rank_oracle(cards, board),
        }
        opponents.append(entry)
        if entry["weight"] > 0:
            positive_opponents.append(entry)
    positive_total = sum(entry["weight"] for entry in positive_opponents)
    assert positive_total > 0
    for entry in positive_opponents:
        entry["normalized_weight"] = entry["weight"] / positive_total

    def check_payoff(outcome):
        return effective_pot if outcome == "win" else (
            effective_pot / 2 if outcome == "tie" else Fraction(0)
        )

    def call_payoff(outcome, bet):
        return (effective_pot + bet) if outcome == "win" else (
            effective_pot / 2 if outcome == "tie" else -bet
        )

    # Independent pairwise oracle, including overlaps, blockers and ties.
    expected_pairs = {}
    for hero in heroes:
        for opponent in positive_opponents:
            shared = len(hero["mask"] & opponent["mask"])
            outcome = outcome_oracle(hero["rank"], opponent["rank"])
            expected_pairs[(hero["combo_id"], opponent["combo_id"])] = {
                "shared_card_count": shared,
                "compatible": shared == 0,
                "hero_rank": list(hero["rank"]),
                "opponent_rank": list(opponent["rank"]),
                "outcome": outcome,
                "check_payoff": check_payoff(outcome),
                "call_payoff_by_action": {
                    action: call_payoff(outcome, bet) for action, bet in bets.items()
                },
                "fold_payoff": effective_pot,
                "raise_fold_payoff_by_action": {
                    action: -bet for action, bet in bets.items()
                },
            }
    reported_pairs = {
        (row["hero_combo_id"], row["opponent_combo_id"]): row
        for row in report["pairwise_showdown_oracle"]
    }
    assert set(reported_pairs) == set(expected_pairs)
    assert any(row["outcome"] == "tie" for row in reported_pairs.values())
    overlapping_counts = {
        row["shared_card_count"] for row in reported_pairs.values()
        if row["shared_card_count"] > 0
    }
    assert {2, 3}.issubset(overlapping_counts)
    for key, expected in expected_pairs.items():
        row = reported_pairs[key]
        for field in ("shared_card_count", "compatible", "hero_rank",
                      "opponent_rank", "outcome"):
            assert row[field] == expected[field], (key, field, row[field], expected[field])
        close(row["check_payoff"], expected["check_payoff"])
        close(row["fold_payoff"], expected["fold_payoff"])
        for action in actions[1:]:
            close(row["call_payoff_by_action"][action],
                  expected["call_payoff_by_action"][action])
            close(row["raise_fold_payoff_by_action"][action],
                  expected["raise_fold_payoff_by_action"][action])

    models = normalized_models(raw)
    assert len(models) == len(report["models"])
    report_models = {model["model_id"]: model for model in report["models"]}
    assert set(report_models) == {model["model_id"] for model in models}
    nominal_model = next(model for model in models if model["model_split"] == "nominal")
    compatible_models = [
        model for model in models if model["model_split"] in {"nominal", "compatible"}
    ]
    assert len(compatible_models) >= 2
    for model in compatible_models:
        assert abs(model["aggregate"]["fold"] - nominal_model["aggregate"]["fold"]) <= aggregate_tolerance

    fold_maps = []
    expected_summary_by_model = {}
    for model in models:
        model_id = model["model_id"]
        public_model = report_models[model_id]
        assert public_model["model_split"] == model["model_split"]
        for action in response_actions:
            close(
                public_model["aggregate_response_frequencies"][action],
                model["aggregate"][action],
            )
            close(public_model["aggregate_fold_frequency"], model["aggregate"]["fold"])
        fold_values = [model["policies"][entry["combo_id"]]["fold"]
                       for entry in positive_opponents]
        fold_weights = [entry["normalized_weight"] for entry in positive_opponents]
        weighted_mean = sum(
            (weight * value for weight, value in zip(fold_weights, fold_values)),
            Fraction(0),
        )
        mean_abs_dev = sum(
            (weight * abs(value - weighted_mean)
             for weight, value in zip(fold_weights, fold_values)),
            Fraction(0),
        )
        dispersion = public_model["per_combo_fold_dispersion"]
        assert [item["combo_id"] for item in dispersion["fold_probabilities"]] == [
            entry["combo_id"] for entry in positive_opponents
        ]
        close(dispersion["fold_min"], min(fold_values))
        close(dispersion["fold_max"], max(fold_values))
        close(dispersion["fold_range"], max(fold_values) - min(fold_values))
        close(dispersion["fold_weighted_mean"], weighted_mean)
        close(dispersion["fold_unweighted_mean"],
              sum(fold_values, Fraction(0)) / len(fold_values))
        close(dispersion["fold_weighted_mean_absolute_deviation"], mean_abs_dev)
        close(dispersion["fold_q10"], nearest_rank_oracle(fold_values, 1, 10))
        close(dispersion["fold_q90"], nearest_rank_oracle(fold_values, 9, 10))
        assert dispersion["fold_zero_count"] == sum(value == 0 for value in fold_values)
        assert dispersion["fold_one_count"] == sum(value == 1 for value in fold_values)
        assert dispersion["fold_tail_le_0_1_count"] == sum(
            value <= Fraction(1, 10) for value in fold_values
        )
        assert dispersion["fold_tail_ge_0_9_count"] == sum(
            value >= Fraction(9, 10) for value in fold_values
        )
        close(dispersion["fold_tail_le_0_1_weighted_mass"], sum(
            (weight for weight, value in zip(fold_weights, fold_values)
             if value <= Fraction(1, 10)), Fraction(0)
        ))
        close(dispersion["fold_tail_ge_0_9_weighted_mass"], sum(
            (weight for weight, value in zip(fold_weights, fold_values)
             if value >= Fraction(9, 10)), Fraction(0)
        ))
        fold_maps.append({
            entry["combo_id"]: model["policies"][entry["combo_id"]]["fold"]
            for entry in positive_opponents
        })

        nominal_aggregate = nominal_model["aggregate"]
        public_rows = {row["row_id"]: row for row in public_model["hero_rows"]}
        assert set(public_rows) == {hero["combo_id"] for hero in heroes}
        expected_model_rows = {}
        for hero in heroes:
            row = public_rows[hero["combo_id"]]
            hero_mask = hero["mask"]
            reference_mass = Fraction(0)
            compatible_mass = Fraction(0)
            masses = {action: Fraction(0) for action in response_actions}
            blocked = []
            for opponent in positive_opponents:
                reference_mass += opponent["weight"]
                shared = len(hero_mask & opponent["mask"])
                if shared:
                    blocked.append({
                        "combo_id": opponent["combo_id"],
                        "shared_card_count": shared,
                    })
                    continue
                compatible_mass += opponent["weight"]
                for action in response_actions:
                    masses[action] += (
                        opponent["weight"] *
                        model["policies"][opponent["combo_id"]][action]
                    )
            outcome_lookup = {
                (hero["combo_id"], opponent["combo_id"]):
                    outcome_oracle(hero["rank"], opponent["rank"])
                for opponent in positive_opponents
            }
            expected_row = {
                "row_id": hero["combo_id"],
                "hero_normalized_weight": hero["normalized_weight"],
                "reference_mass": reference_mass,
                "compatible_mass": compatible_mass,
                "blocked_combos": blocked,
                "response_mass": masses,
                "classification": "ok" if compatible_mass > 0 else "zero_compatible_mass",
            }
            assert row["classification"] == expected_row["classification"]
            close(row["reference_mass"], reference_mass)
            close(row["compatible_mass"], compatible_mass)
            assert row["blocked_combos"] == blocked
            for action in response_actions:
                close(row["response_mass"][action], masses[action])
                expected_probability = (
                    masses[action] / compatible_mass if compatible_mass > 0 else None
                )
                close(row["response_probability"][action], expected_probability)
            if compatible_mass == 0:
                assert row["action_ev"] == {action: None for action in actions}
                assert row["full_info_choice"] is None
                assert row["candidate_choice"] is None
                expected_row.update({
                    "action_ev": {action: None for action in actions},
                })
                expected_model_rows[hero["combo_id"]] = expected_row
                continue

            compatible_opponents = [
                opponent for opponent in positive_opponents
                if not (hero_mask & opponent["mask"])
            ]
            check_value = sum(
                (
                    opponent["weight"] *
                    check_payoff(outcome_lookup[(hero["combo_id"], opponent["combo_id"])])
                    for opponent in compatible_opponents
                ), Fraction(0),
            ) / compatible_mass
            action_ev = {"check": check_value}
            for action, bet in bets.items():
                value = Fraction(0)
                for opponent in compatible_opponents:
                    outcome = outcome_lookup[(hero["combo_id"], opponent["combo_id"])]
                    policy = model["policies"][opponent["combo_id"]]
                    value += opponent["weight"] * (
                        policy["fold"] * effective_pot +
                        policy["call"] * call_payoff(outcome, bet) +
                        policy["raise"] * (-bet)
                    )
                action_ev[action] = value / compatible_mass
            for action in actions:
                close(row["action_ev"][action], action_ev[action])

            full_choice, full_ev, full_tied = choose_oracle(
                action_ev, actions, tie_tolerance
            )
            assert row["full_info_choice"] == full_choice
            assert row["full_info_tied"] == full_tied
            close(row["full_info_ev"], full_ev)

            # Blocker-blind aggregate candidate, computed over the full range.
            def blocker_blind(aggregate, hero=hero, outcome_lookup=outcome_lookup):
                check_estimate = sum(
                    (
                        opponent["normalized_weight"] *
                        check_payoff(outcome_lookup[(hero["combo_id"], opponent["combo_id"])])
                        for opponent in positive_opponents
                    ), Fraction(0),
                )
                estimates = {"check": check_estimate}
                for action, bet in bets.items():
                    call_average = sum(
                        (
                            opponent["normalized_weight"] *
                            call_payoff(outcome_lookup[(hero["combo_id"], opponent["combo_id"])], bet)
                            for opponent in positive_opponents
                        ), Fraction(0),
                    )
                    estimates[action] = (
                        aggregate["fold"] * effective_pot +
                        aggregate["call"] * call_average +
                        aggregate["raise"] * (-bet)
                    )
                return estimates

            estimates = blocker_blind(model["aggregate"])
            candidate_choice, candidate_estimated_ev, _ = choose_oracle(
                estimates, actions, tie_tolerance
            )
            assert row["candidate_choice"] == candidate_choice
            assert row["candidate_estimated_choice"] == candidate_choice
            close(row["candidate_estimated_ev"], candidate_estimated_ev)
            candidate_actual = action_ev[candidate_choice]
            close(row["candidate_ev_actual"], candidate_actual)
            policy_loss = full_ev - candidate_actual
            assert policy_loss >= 0
            close(row["policy_loss"], policy_loss)
            close(row["signed_candidate_minus_full_info_ev"], -policy_loss)
            expected_flip = (
                candidate_choice != full_choice and policy_loss > tie_tolerance
            )
            assert row["decision_flip"] == expected_flip
            assert row["policy_loss_within_tie_tolerance"] == (policy_loss <= tie_tolerance)

            fixed_estimates = blocker_blind(nominal_aggregate)
            fixed_choice, _, _ = choose_oracle(fixed_estimates, actions, tie_tolerance)
            assert row["fixed_nominal_choice"] == fixed_choice
            fixed_actual = action_ev[fixed_choice]
            close(row["fixed_nominal_candidate_ev"], fixed_actual)
            fixed_loss = full_ev - fixed_actual
            close(row["fixed_policy_loss"], fixed_loss)
            assert row["fixed_decision_flip"] == (
                fixed_choice != full_choice and fixed_loss > tie_tolerance
            )
            expected_row.update({
                "action_ev": action_ev,
                "full_info_choice": full_choice,
                "full_info_ev": full_ev,
                "candidate_choice": candidate_choice,
                "candidate_ev": candidate_actual,
                "policy_loss": policy_loss,
                "decision_flip": expected_flip,
                "fixed_choice": fixed_choice,
                "fixed_ev": fixed_actual,
                "fixed_loss": fixed_loss,
                "fixed_flip": fixed_choice != full_choice and fixed_loss > tie_tolerance,
            })
            expected_model_rows[hero["combo_id"]] = expected_row

        # Action EV changes versus the nominal model for the same hero combo.
        nominal_public_rows = next(
            model_report["hero_rows"] for model_report in report["models"]
            if model_report["model_id"] == nominal_model["model_id"]
        )
        nominal_action_ev = {
            row["row_id"]: row["action_ev"] for row in nominal_public_rows
        }
        for row in public_model["hero_rows"]:
            for action in actions:
                if row["action_ev"][action] is None:
                    assert row["action_ev_change_vs_nominal"][action] is None
                else:
                    close(
                        row["action_ev_change_vs_nominal"][action],
                        row["action_ev"][action] - nominal_action_ev[row["row_id"]][action],
                    )

        # Weighted summaries from rows whose compatible range is non-empty.
        covered = [
            row for row in public_model["hero_rows"]
            if row["classification"] == "ok"
        ]
        total_weight = sum(
            hero["normalized_weight"] * hero_reach for hero in heroes
        )
        covered_weight = sum(
            hero["normalized_weight"] * hero_reach
            for hero in heroes if hero["combo_id"] in {row["row_id"] for row in covered}
        )
        summary = public_model["policy_summary"]
        assert summary["covered_hero_count"] == len(covered)
        assert summary["total_hero_count"] == len(heroes)
        close(summary["coverage_weight"], covered_weight / total_weight)

        def weighted(rows, getter):
            weight_sum = sum(
                hero["normalized_weight"] * hero_reach
                for hero in heroes if hero["combo_id"] in {row["row_id"] for row in rows}
            )
            if weight_sum == 0:
                return None
            weights = {
                hero["combo_id"]: hero["normalized_weight"] * hero_reach
                for hero in heroes
            }
            return sum((weights[row["row_id"]] * getter(row) for row in rows), Fraction(0)) / weight_sum

        def row_value(field, rows_by_id=expected_model_rows):
            def get(hero_row, rows_by_id=rows_by_id, field=field):
                return rows_by_id[hero_row["row_id"]][field]
            return get

        candidate_ev = weighted(covered, row_value("candidate_ev"))
        full_info_ev = weighted(covered, row_value("full_info_ev"))
        fixed_ev = weighted(covered, row_value("fixed_ev"))
        policy_loss = (
            full_info_ev - candidate_ev
            if full_info_ev is not None and candidate_ev is not None else None
        )
        fixed_loss = (
            full_info_ev - fixed_ev
            if full_info_ev is not None and fixed_ev is not None else None
        )
        if policy_loss is None:
            relative = None
        elif policy_loss == 0:
            relative = Fraction(0)
        elif abs(full_info_ev) > tie_tolerance:
            relative = policy_loss / abs(full_info_ev)
        else:
            relative = None
        close(summary["weighted_candidate_ev"], candidate_ev)
        close(summary["weighted_full_info_ev"], full_info_ev)
        expected_signed = (
            candidate_ev - full_info_ev
            if candidate_ev is not None and full_info_ev is not None else None
        )
        close(summary["weighted_signed_candidate_minus_full_info_ev"], expected_signed)
        close(summary["weighted_policy_loss"], policy_loss)
        close(summary["weighted_relative_policy_loss"], relative)
        close(summary["weighted_fixed_nominal_candidate_ev"], fixed_ev)
        close(summary["weighted_fixed_nominal_policy_loss"], fixed_loss)
        expected_summary_by_model[model_id] = {
            "candidate_ev": candidate_ev,
            "full_info_ev": full_info_ev,
            "policy_loss": policy_loss,
            "relative": relative,
            "fixed_ev": fixed_ev,
            "fixed_loss": fixed_loss,
            "flip_count": sum(1 for row in covered if row["decision_flip"]),
            "fixed_flip_count": sum(1 for row in covered if row["fixed_decision_flip"]),
            "covered_ids": {row["row_id"] for row in covered},
        }
        assert summary["decision_flip_count"] == sum(
            1 for row in covered if row["decision_flip"]
        )
        assert summary["fixed_nominal_decision_flip_count"] == sum(
            1 for row in covered if row["fixed_decision_flip"]
        )
        close(summary["weighted_decision_flip_rate"],
              weighted(covered, lambda row: Fraction(1) if row["decision_flip"] else Fraction(0)))
        close(summary["weighted_fixed_nominal_decision_flip_rate"],
              weighted(covered, lambda row: Fraction(1) if row["fixed_decision_flip"] else Fraction(0)))

    # Non-identifiability: equal aggregate fold frequency, different per-combo split.
    assert len({factor for factor in fold_maps[0].values()}) > 1
    assert any(fold_maps[i] != fold_maps[j]
               for i in range(len(fold_maps)) for j in range(i + 1, len(fold_maps)))
    assert all(
        abs(models[i]["aggregate"]["fold"] - models[j]["aggregate"]["fold"]) <= aggregate_tolerance
        for i in range(len(models)) for j in range(i + 1, len(models))
    )

    # Full-info choices versus nominal, exact tie tolerance and D's fixed vs adapted split.
    nominal_report_rows = {
        row["row_id"]: row for row in report_models[nominal_model["model_id"]]["hero_rows"]
    }
    for model in models:
        model_id = model["model_id"]
        summary = report_models[model_id]["policy_summary"]
        covered = [
            row for row in report_models[model_id]["hero_rows"]
            if row["classification"] == "ok"
        ]
        flip_rows = []
        for row in covered:
            nominal_choice = nominal_report_rows[row["row_id"]]["full_info_choice"]
            row_ev = row["action_ev"]
            if row["full_info_ev"] is not None and row_ev[nominal_choice] is not None:
                flip = (
                    row["full_info_choice"] != nominal_choice and
                    row["full_info_ev"] - row_ev[nominal_choice] > tie_tolerance
                )
            else:
                flip = None
            assert row["full_info_flip_vs_nominal"] == flip
            if flip:
                flip_rows.append(row)
        assert summary["full_info_flip_vs_nominal_count"] == len(flip_rows)
        weight_sum = sum(
            hero["normalized_weight"] * hero_reach for hero in heroes
            if hero["combo_id"] in expected_summary_by_model[model_id]["covered_ids"]
        )
        expected_rate = (
            sum(
                hero["normalized_weight"] * hero_reach for hero in heroes
                if hero["combo_id"] in {row["row_id"] for row in flip_rows}
            ) / weight_sum if weight_sum else None
        )
        close(summary["weighted_full_info_flip_vs_nominal_rate"], expected_rate)

    comparison = report["model_comparison"]
    assert comparison["nominal_model_id"] == nominal_model["model_id"]
    assert comparison["declared_compatible_model_ids"] == [
        model["model_id"] for model in compatible_models
    ]
    assert comparison["aggregate_fold_frequency_equal"] is True
    nominal_summary = expected_summary_by_model[nominal_model["model_id"]]
    close(comparison["nominal"]["weighted_candidate_ev"], nominal_summary["candidate_ev"])
    close(comparison["nominal"]["weighted_full_info_ev"], nominal_summary["full_info_ev"])
    close(comparison["nominal"]["weighted_policy_loss"], nominal_summary["policy_loss"])
    close(comparison["nominal"]["weighted_relative_policy_loss"], nominal_summary["relative"])

    def select(metric, predicate):
        candidates = [
            (model["model_id"], expected_summary_by_model[model["model_id"]][metric])
            for model in compatible_models
            if expected_summary_by_model[model["model_id"]][metric] is not None
        ]
        if not candidates:
            return (None, None)
        return (max if predicate else min)(candidates, key=lambda item: item[1])

    for field, metric, choose_max in (
        ("candidate_ev", "candidate_ev", False),
        ("full_info_ev", "full_info_ev", False),
        ("policy_loss", "policy_loss", True),
        ("relative_policy_loss", "relative", True),
    ):
        model_id, value = select(metric, choose_max)
        assert comparison["worst_case"][field]["model_id"] == model_id
        close(comparison["worst_case"][field]["value"], value)

    assert comparison["fixed_models_separately_from_adaptation"] is True
    adaptation = comparison["bounded_adaptation"]
    assert adaptation["uses_aggregate_response_frequencies"] is True
    assert adaptation["uses_per_combo_response_policies"] is False
    assert adaptation["uses_hero_blocker_removal"] is False
    assert adaptation["uses_hidden_opponent_combo"] is False
    assert len(adaptation["feature_exclusions"]) >= 3
    for model in compatible_models:
        model_id = model["model_id"]
        expected_choices = {
            row["row_id"]: row["candidate_choice"]
            for row in report_models[model_id]["hero_rows"]
        }
        assert adaptation["candidate_choices_by_model"][model_id] == expected_choices
        evaluation = comparison["fixed_nominal_evaluations_by_model"][model_id]
        close(evaluation["weighted_fixed_nominal_candidate_ev"],
              expected_summary_by_model[model_id]["fixed_ev"])
        close(evaluation["weighted_fixed_nominal_policy_loss"],
              expected_summary_by_model[model_id]["fixed_loss"])
        close(evaluation["weighted_fixed_nominal_decision_flip_rate"],
              report_models[model_id]["policy_summary"]["weighted_fixed_nominal_decision_flip_rate"])
    nominal_fixed_choices = {
        row["row_id"]: row["fixed_nominal_choice"]
        for row in nominal_report_rows.values()
    }
    assert comparison["fixed_nominal_candidate_choices"] == nominal_fixed_choices

    # Equal policies in the no-raise model must give zero weighted relative loss.
    no_raise = next(model for model in models
                    if model["model_id"] == "compatible-no-raise")
    no_raise_rows = report_models[no_raise["model_id"]]["hero_rows"]
    assert all(row["policy_loss"] == 0 for row in no_raise_rows)
    assert all(row["candidate_choice"] == row["full_info_choice"] for row in no_raise_rows)
    assert report_models[no_raise["model_id"]]["policy_summary"]["weighted_policy_loss"] == 0
    assert report_models[no_raise["model_id"]]["policy_summary"][
        "weighted_relative_policy_loss"
    ] == 0
    assert any(
        row["policy_loss"] == 0 and
        row["candidate_choice"] == row["full_info_choice"]
        for model in models for row in report_models[model["model_id"]]["hero_rows"]
    )
    assert any(
        report_models[model["model_id"]]["policy_summary"]["weighted_decision_flip_rate"] > 0
        for model in models
    )
    assert any(
        row["decision_flip"] for model in models
        for row in report_models[model["model_id"]]["hero_rows"]
    )
    # The nominal fixed policy differs from the bounded adaptation on the no-raise model.
    assert comparison["fixed_nominal_candidate_choices"] != adaptation["candidate_choices_by_model"][no_raise["model_id"]]

    assert report["validation"]["aggregate_fold_frequency_equal"] is True
    assert report["validation"]["zero_compatible_mass_rows"] == 0
    assert len(report["validation"]["unsupported_cases"]) >= 4
    assert report["scope"]["fixed_declared_plo4_river_context"] is True
    assert report["scope"]["exact_rational_oracle"] is True
    assert report["scope"]["full_information_feature_policy_not_clairvoyant"] is True
    assert report["scope"]["new_cfr_engine"] is False
    assert report["scope"]["population_validity"] is False
    assert report["scope"]["live_assistance"] is False
    assert report["scope"]["global_strategy_improvement"] is False


def write_temp_campaign(raw, directory):
    path = Path(directory) / "campaign.json"
    path.write_text(json.dumps(raw, indent=2) + "\n")
    return path


def test_zero_compatible_mass_fails_closed():
    raw = json.loads(FIXTURE.read_text())
    raw["opponent_range"] = [
        entry for entry in raw["opponent_range"] if entry["combo_id"] == "O3-AsQsTs9s"
    ]
    raw["opponent_range"][0]["weight"] = "2"
    raw["models"] = raw["models"][:2]
    for model in raw["models"]:
        model["policies"] = {
            "O3-AsQsTs9s": {"fold": "1/2", "call": "1/2", "raise": "0"}
        }
        model["model_split"] = "nominal" if model["model_id"] == "nominal-balanced" else "compatible"
    with tempfile.TemporaryDirectory() as tmp:
        report = bench.run_campaign(write_temp_campaign(raw, tmp))
    assert report["validation"]["zero_compatible_mass_rows"] == 2
    for model in report["models"]:
        rows = {row["row_id"]: row for row in model["hero_rows"]}
        zero = rows["H1-AsQsJsTs"]
        assert zero["classification"] == "zero_compatible_mass"
        assert zero["compatible_mass"] == 0
        assert zero["response_probability"] == {
            "fold": None, "call": None, "raise": None,
        }
        assert all(value == 0 for value in zero["response_mass"].values())
        assert zero["full_info_choice"] is None
        assert zero["candidate_choice"] is None
        assert zero["action_ev"] == {
            action: None for action in report["actions"]
        }
        assert zero["policy_loss"] is None
        assert zero["decision_flip"] is None
        assert model["policy_summary"]["covered_hero_count"] == 2
        assert model["policy_summary"]["total_hero_count"] == 3
        close(model["policy_summary"]["coverage_weight"], Fraction(2, 3))
    # Also check a fully blocked range: no fabricated EV or policy metrics.
    raw_all_blocked = copy.deepcopy(raw)
    raw_all_blocked["hero_range"] = [
        entry for entry in raw["hero_range"] if entry["combo_id"] == "H1-AsQsJsTs"
    ]
    with tempfile.TemporaryDirectory() as tmp:
        report = bench.run_campaign(write_temp_campaign(raw_all_blocked, tmp))
    assert report["validation"]["zero_compatible_mass_rows"] == 2
    for model in report["models"]:
        assert model["policy_summary"]["covered_hero_count"] == 0
        assert model["policy_summary"]["coverage_weight"] == 0
        assert model["policy_summary"]["weighted_candidate_ev"] is None
        assert model["policy_summary"]["weighted_full_info_ev"] is None
        assert model["policy_summary"]["weighted_policy_loss"] is None
        assert model["policy_summary"]["weighted_relative_policy_loss"] is None
    assert report["model_comparison"]["worst_case"]["policy_loss"] == {
        "model_id": None, "value": None,
    }


def test_cross_check_455_action_mass_fixture():
    fixture = json.loads(CAMPAIGN455.read_text())
    examples = {example["id"]: example for example in fixture["examples"]}

    mixed = examples["plo4_pairwise_mixed_blocker_ablation"]
    raw_input = mixed["input"]
    action_map = {"raise_to:6bb": "raise", "fold": "fold", "call": "call"}
    entries = []
    for index, entry in enumerate(raw_input["opponent_range"]):
        weight = F(entry["weight"])
        if weight == 0:
            continue
        cards = parse_cards_text(entry["cards"])
        entries.append({
            "combo_id": f"combo-{index}",
            "cards": cards,
            "mask": sum(1 << card for card in cards),
            "weight": weight,
            "policy": {
                action_map[action]: F(probability)
                for action, probability in entry["policy"].items()
            },
        })
    facts = bench.conditional_masses(parse_cards_text(raw_input["hero"]), entries)
    expected = mixed["expected"]
    assert facts["classification"] == "ok"
    assert str(facts["reference_mass"]) == expected["reference_mass"]
    assert str(facts["compatible_mass"]) == expected["compatible_mass"]
    assert facts["blocked_positive_combo_count"] == expected["blocked_reference_combo_count"]
    assert [item["shared_card_count"] for item in facts["blocked_combos"]] == [1, 1]
    assert facts["structural_blocker_flags"] == expected["structural_blocker_flags"]
    for action, field in (("fold", "fold_mass"), ("call", "call_mass"),
                          ("raise", "raise_mass")):
        assert str(facts["response_mass"][action]) == expected[field]
    assert str(facts["response_probability"]["fold"]) == "13/25"
    assert str(facts["response_probability"]["call"]) == "3/10"
    assert str(facts["response_probability"]["raise"]) == "9/50"
    assert str(facts["response_mass"]["raise"]) == str(F(expected["raise_mass"]))

    zero = examples["zero_compatible_mass"]
    raw_input = zero["input"]
    entries = []
    for index, entry in enumerate(raw_input["opponent_range"]):
        cards = parse_cards_text(entry["cards"])
        policy = {
            action_map_name: F(probability)
            for action_map_name, probability in (
                (action_map[action], F(probability))
                for action, probability in entry["policy"].items()
            )
        }
        policy.setdefault("raise", Fraction(0))
        entries.append({
            "combo_id": f"zero-{index}",
            "cards": cards,
            "mask": sum(1 << card for card in cards),
            "weight": F(entry["weight"]),
            "policy": policy,
        })
    facts = bench.conditional_masses(parse_cards_text(raw_input["hero"]), entries)
    expected = zero["expected"]
    assert facts["classification"] == "zero_compatible_mass"
    assert facts["compatible_mass"] == 0
    assert facts["blocked_positive_combo_count"] == 2
    assert "removes_all_positive_reach" in facts["structural_blocker_flags"]
    assert str(facts["reference_mass"]) == "3"
    assert facts["response_mass"]["fold"] == 0
    assert facts["response_mass"]["call"] == 0
    assert facts["response_mass"]["raise"] == 0
    assert all(value is None for value in facts["response_probability"].values())


def test_rejections():
    base = json.loads(FIXTURE.read_text())
    with tempfile.TemporaryDirectory() as tmp:
        mismatch = copy.deepcopy(base)
        mismatch["models"][1]["policies"]["O1-AhKhQhJh"] = {
            "fold": "1", "call": "0", "raise": "0",
        }
        path = write_temp_campaign(mismatch, tmp)
        try:
            bench.run_campaign(path)
            raise AssertionError("aggregate fold mismatch was accepted")
        except bench.CampaignError as error:
            assert "aggregate fold frequency" in str(error)

        missing = copy.deepcopy(base)
        del missing["models"][0]["policies"]["O1-AhKhQhJh"]
        path = write_temp_campaign(missing, tmp)
        try:
            bench.run_campaign(path)
            raise AssertionError("missing policy row was accepted")
        except bench.CampaignError as error:
            assert "missing positive-weight combos" in str(error)

        overlap = copy.deepcopy(base)
        overlap["opponent_range"][0]["cards"] = "2cKhQhJh"
        path = write_temp_campaign(overlap, tmp)
        try:
            bench.run_campaign(path)
            raise AssertionError("board overlap was accepted")
        except bench.CampaignError as error:
            assert "overlap the board or dead cards" in str(error)

        bad_action = copy.deepcopy(base)
        bad_action["actions"] = ["check", "bet:10"]
        path = write_temp_campaign(bad_action, tmp)
        try:
            bench.run_campaign(path)
            raise AssertionError("unsupported action descriptor was accepted")
        except bench.CampaignError as error:
            assert "unsupported hero action descriptor" in str(error)

        bad_bet = copy.deepcopy(base)
        bad_bet["actions"] = ["check", "bet:101chips"]
        path = write_temp_campaign(bad_bet, tmp)
        try:
            bench.run_campaign(path)
            raise AssertionError("bet above stack was accepted")
        except bench.CampaignError as error:
            assert "must not exceed the declared stack" in str(error)

        bad_probability = copy.deepcopy(base)
        bad_probability["models"][0]["policies"]["O1-AhKhQhJh"]["fold"] = "3/4"
        path = write_temp_campaign(bad_probability, tmp)
        try:
            bench.run_campaign(path)
            raise AssertionError("unnormalized policy was accepted")
        except bench.CampaignError as error:
            assert "normalized distribution" in str(error)

        bad_schema = copy.deepcopy(base)
        bad_schema["schema"] = "wrong"
        path = write_temp_campaign(bad_schema, tmp)
        try:
            bench.run_campaign(path)
            raise AssertionError("wrong schema was accepted")
        except bench.CampaignError as error:
            assert "schema must be" in str(error)


def main():
    report = bench.run_campaign(FIXTURE)
    verify_report(report)
    test_zero_compatible_mass_fails_closed()
    test_cross_check_455_action_mass_fixture()
    test_rejections()
    print("PLO4 blocker-sensitivity benchmark oracle tests passed")


if __name__ == "__main__":
    main()
