#!/usr/bin/env python3
"""Validate the versioned conditional-mass and blocker-ablation examples."""

from __future__ import annotations

import json
import math
from fractions import Fraction
from itertools import combinations
from pathlib import Path

FIXTURE = (
    Path(__file__).with_name("fixtures") / "strategy_conditional_mass_v1.json"
)
RANKS = "23456789TJQKA"
SUITS = "cdhs"
UNKNOWN_ORDER = (
    "policy_row_missing",
    "continuation_ev_row_missing",
    "uncertainty_row_missing",
)
STRUCTURAL_ORDER = (
    "intersects_range",
    "removes_all_positive_reach",
)


def parse_card(text: str) -> int:
    if len(text) != 2 or text[0] not in RANKS or text[1] not in SUITS:
        raise ValueError(f"bad card: {text!r}")
    return RANKS.index(text[0]) + 13 * SUITS.index(text[1])


def parse_cards(text: str) -> tuple[int, ...]:
    compact = text.replace(" ", "").replace(",", "")
    if len(compact) == 0 or len(compact) % 2:
        raise ValueError(f"bad card list: {text!r}")
    cards = tuple(parse_card(compact[i : i + 2]) for i in range(0, len(compact), 2))
    if len(set(cards)) != len(cards):
        raise ValueError(f"duplicate card in {text!r}")
    return cards


def cards_mask(cards: tuple[int, ...]) -> int:
    mask = 0
    for card in cards:
        mask |= 1 << card
    return mask


def rational(value: str | int | Fraction) -> Fraction:
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    return Fraction(value)


def rational_string(value: Fraction) -> str:
    return (
        str(value.numerator)
        if value.denominator == 1
        else f"{value.numerator}/{value.denominator}"
    )


def exact_sqrt(value: Fraction) -> Fraction:
    if value == 0:
        return Fraction(0)
    numerator = math.isqrt(value.numerator)
    denominator = math.isqrt(value.denominator)
    if numerator * numerator != value.numerator or denominator * denominator != value.denominator:
        raise ValueError(f"standard error square is not a rational square: {value}")
    return Fraction(numerator, denominator)


def five_card_rank(cards: tuple[int, ...]) -> tuple[int, ...]:
    ranks = sorted((card % 13 for card in cards), reverse=True)
    suits = {card // 13 for card in cards}
    counts: dict[int, int] = {}
    for rank in ranks:
        counts[rank] = counts.get(rank, 0) + 1
    unique = sorted(counts, reverse=True)
    straight_high = None
    if len(unique) == 5:
        if unique[0] - unique[4] == 4:
            straight_high = unique[0]
        elif unique == [12, 3, 2, 1, 0]:
            straight_high = 3
    groups = sorted(counts.items(), key=lambda item: (item[1], item[0]), reverse=True)
    flush = len(suits) == 1
    if straight_high is not None and flush:
        return (8, straight_high)
    if groups[0][1] == 4:
        return (7, groups[0][0], groups[1][0])
    if groups[0][1] == 3 and groups[1][1] == 2:
        return (6, groups[0][0], groups[1][0])
    if flush:
        return (5, *ranks)
    if straight_high is not None:
        return (4, straight_high)
    if groups[0][1] == 3:
        return (3, groups[0][0], *(r for r in ranks if r != groups[0][0]))
    if groups[0][1] == 2 and groups[1][1] == 2:
        pairs = sorted((groups[0][0], groups[1][0]), reverse=True)
        kicker = next(r for r in ranks if r not in pairs)
        return (2, *pairs, kicker)
    if groups[0][1] == 2:
        pair = groups[0][0]
        return (1, pair, *(r for r in ranks if r != pair))
    return (0, *ranks)


def omaha_rank(hole: int, board: int) -> tuple[int, ...]:
    hole_cards = [card for card in range(52) if (hole >> card) & 1]
    board_cards = [card for card in range(52) if (board >> card) & 1]
    best = None
    for two in combinations(hole_cards, 2):
        for three in combinations(board_cards, 3):
            rank = five_card_rank(two + three)
            if best is None or rank > best:
                best = rank
    assert best is not None
    return best


def action_kind(descriptor: str) -> str:
    if descriptor == "fold":
        return "fold"
    if descriptor == "check":
        return "check"
    if descriptor in ("call", "all_in_call"):
        return "call"
    if descriptor.startswith("bet:") or descriptor.startswith("all_in_bet:"):
        return "bet"
    if (
        descriptor.startswith("raise_to:")
        or descriptor.startswith("raise_by:")
        or descriptor.startswith("all_in_raise_to:")
        or descriptor.startswith("all_in_raise_by:")
    ):
        return "raise"
    return "other"


def canonical_actions(actions: list[str]) -> list[str]:
    assert actions and len(actions) == len(set(actions))
    return sorted(actions)


def small_game_evs(data: dict) -> dict[int, dict[str, Fraction | None]]:
    game = data["exact_small_game"]
    pot = rational(game["pot"])
    bet = rational(game["bet"])
    board_list = parse_cards(data["board"])
    board_mask = cards_mask(tuple(board_list))
    hero_mask = cards_mask(parse_cards(data["hero"]))
    assert game["payoff"] == "incremental_chips"
    hero_rank = omaha_rank(hero_mask, board_mask)
    result: dict[int, dict[str, Fraction | None]] = {}
    for index, opponent in enumerate(data["opponent_range"]):
        opponent_mask = cards_mask(parse_cards(opponent["cards"]))
        opponent_rank = omaha_rank(opponent_mask, board_mask)
        if hero_rank > opponent_rank:
            check_value = pot
            called_value = pot + bet
        elif hero_rank == opponent_rank:
            check_value = pot / 2
            called_value = pot / 2
        else:
            check_value = Fraction(0)
            called_value = -bet
        policy = opponent.get("policy") or {}
        fold = rational(policy.get("fold", "0"))
        outcomes: dict[str, Fraction | None] = {
            "check": check_value,
            "bet:5chips": fold * pot + (1 - fold) * called_value,
        }
        result[index] = outcomes
    return result


def evaluate(scenario: dict) -> dict:
    data = scenario["input"]
    board = parse_cards(data["board"])
    dead = parse_cards(data["dead"]) if data.get("dead") else ()
    board_mask = cards_mask(board)
    dead_mask = cards_mask(dead)
    hero_cards = parse_cards(data["hero"])
    hero_mask = cards_mask(hero_cards)
    assert len(board) == 5
    assert len(hero_cards) == data["hand_card_count"]
    assert not (board_mask & dead_mask)
    assert not (hero_mask & (board_mask | dead_mask))

    response_source = list(data["response_actions"])
    continuation_source = list(data["continuation_actions"])
    response_canonical = canonical_actions(response_source)
    continuation_canonical = canonical_actions(continuation_source)
    response_map = {name: response_canonical.index(name) for name in response_source}
    continuation_map = {
        name: continuation_canonical.index(name) for name in continuation_source
    }
    response_count = len(response_canonical)
    continuation_count = len(continuation_canonical)

    exact_evs = small_game_evs(data) if "exact_small_game" in data else None
    combo_count = len(data["opponent_range"])
    positive = []
    compatible = []
    preconditioning_mass = Fraction(0)
    reference_mass = Fraction(0)
    compatible_mass = Fraction(0)
    blocked_count = 0
    hero_sorted = sorted(hero_cards)
    hero_card_blocked = [0] * len(hero_sorted)
    seen_masks = set()
    for index, opponent in enumerate(data["opponent_range"]):
        mask = cards_mask(parse_cards(opponent["cards"]))
        assert len(parse_cards(opponent["cards"])) == data["hand_card_count"]
        assert not (mask & (board_mask | dead_mask))
        assert mask not in seen_masks
        seen_masks.add(mask)
        weight = rational(opponent["weight"])
        assert weight >= 0
        present_positive = weight > 0
        if present_positive:
            preconditioning_mass += weight
            reference_mass += weight
            positive.append((index, mask, weight, opponent))
        if mask & hero_mask:
            blocked = True
            if present_positive:
                blocked_count += 1
                for slot, card in enumerate(hero_sorted):
                    if mask & (1 << card):
                        hero_card_blocked[slot] += 1
        else:
            blocked = False
            if present_positive:
                compatible.append((index, mask, weight, opponent))
                compatible_mass += weight
    assert positive

    policy_missing = False
    normalized_policy: dict[int, dict[str, Fraction]] = {}
    for index, _, weight, opponent in positive:
        policy = opponent.get("policy")
        if policy is None:
            policy_missing = True
            continue
        values = {name: rational(policy[name]) for name in response_source}
        assert all(value >= 0 for value in values.values())
        total = sum(values.values(), Fraction(0))
        assert abs(total - 1) <= Fraction(1, 10**6)
        normalized_policy[index] = {
            name: values[name] / total for name in response_source
        }

    unknown: set[str] = set()
    response_data_available = not policy_missing
    if policy_missing:
        unknown.add("policy_row_missing")

    response_mass = [Fraction(0)] * response_count
    reference_response_mass = [Fraction(0)] * response_count
    response_probability: list[Fraction | None] = [None] * response_count
    reference_response_probability: list[Fraction | None] = [None] * response_count
    removed_response_mass: list[Fraction | None] = [None] * response_count
    removed_response_probability: list[Fraction | None] = [None] * response_count
    fold_mass = check_mass = call_mass = raise_mass = None
    reference_fold_mass = reference_check_mass = None
    reference_call_mass = reference_raise_mass = None
    removed_fold_mass = removed_check_mass = None
    removed_call_mass = removed_raise_mass = None
    if response_data_available:
        for index, _, weight, _ in positive:
            row = normalized_policy[index]
            compatible_combo = index in {entry[0] for entry in compatible}
            for name in response_source:
                canonical = response_map[name]
                mass = weight * row[name]
                reference_response_mass[canonical] += mass
                if compatible_combo:
                    response_mass[canonical] += mass
        reference_response_probability = [
            mass / reference_mass for mass in reference_response_mass
        ]
        if compatible_mass > 0:
            response_probability = [
                mass / compatible_mass for mass in response_mass
            ]
            removed_response_mass = [
                reference - conditioned
                for reference, conditioned in zip(
                    reference_response_mass, response_mass
                )
            ]
            removed_response_probability = [
                reference - conditioned
                for reference, conditioned in zip(
                    reference_response_probability, response_probability
                )
            ]
        fold_mass = check_mass = call_mass = raise_mass = Fraction(0)
        reference_fold_mass = reference_check_mass = Fraction(0)
        reference_call_mass = reference_raise_mass = Fraction(0)
        removed_fold_mass = removed_check_mass = Fraction(0)
        removed_call_mass = removed_raise_mass = Fraction(0)
        for canonical, name in enumerate(response_canonical):
            kind = action_kind(name)
            conditional_mass = response_mass[canonical]
            reference_mass_action = reference_response_mass[canonical]
            removed = (
                removed_response_mass[canonical]
                if removed_response_mass[canonical] is not None
                else Fraction(0)
            )
            if kind == "fold":
                fold_mass += conditional_mass
                reference_fold_mass += reference_mass_action
                removed_fold_mass += removed
            elif kind == "check":
                check_mass += conditional_mass
                reference_check_mass += reference_mass_action
                removed_check_mass += removed
            elif kind == "call":
                call_mass += conditional_mass
                reference_call_mass += reference_mass_action
                removed_call_mass += removed
            elif kind in ("bet", "raise"):
                raise_mass += conditional_mass
                reference_raise_mass += reference_mass_action
                removed_raise_mass += removed
        if compatible_mass == 0:
            fold_mass = check_mass = call_mass = raise_mass = None
            removed_fold_mass = removed_check_mass = None
            removed_call_mass = removed_raise_mass = None
        if compatible_mass == 0:
            response_probability = [None] * response_count
            removed_response_mass = [None] * response_count
            removed_response_probability = [None] * response_count

    estimated = bool(data.get("continuation_ev_estimated", False))
    conditional_ev: list[Fraction | None] = [None] * continuation_count
    conditional_se: list[Fraction | None] = [None] * continuation_count
    unnormalized: list[Fraction | None] = [None] * continuation_count
    reference_ev: list[Fraction | None] = [None] * continuation_count
    reference_se: list[Fraction | None] = [None] * continuation_count
    removed_ev: list[Fraction | None] = [None] * continuation_count
    ev_available = [False] * continuation_count
    se_available = [False] * continuation_count
    reference_available = [False] * continuation_count
    removed_available = [False] * continuation_count

    for source, name in enumerate(continuation_source):
        canonical = continuation_map[name]
        compatible_ev_complete = True
        reference_ev_complete = True
        compatible_se_complete = True
        reference_se_complete = True
        ev_sum = Fraction(0)
        reference_ev_sum = Fraction(0)
        se_square_sum = Fraction(0)
        reference_se_square_sum = Fraction(0)
        for index, _, weight, opponent in positive:
            if exact_evs is not None:
                ev_value = exact_evs[index].get(name)
                se_value = Fraction(0) if ev_value is not None else None
            else:
                ev_table = opponent.get("ev") or {}
                ev_value = ev_table.get(name)
                ev_value = rational(ev_value) if ev_value is not None else None
                if estimated:
                    se_table = opponent.get("se") or {}
                    se_value = se_table.get(name)
                    se_value = rational(se_value) if se_value is not None else None
                else:
                    se_value = Fraction(0)
            is_compatible = index in {entry[0] for entry in compatible}
            if ev_value is None:
                reference_ev_complete = False
                if is_compatible:
                    compatible_ev_complete = False
                continue
            reference_ev_sum += weight * ev_value
            if is_compatible:
                ev_sum += weight * ev_value
            if estimated:
                if se_value is None:
                    reference_se_complete = False
                    if is_compatible:
                        compatible_se_complete = False
                    continue
                assert se_value >= 0
                square = (weight * se_value) ** 2
                reference_se_square_sum += square
                if is_compatible:
                    se_square_sum += square
        if compatible_mass > 0 and compatible_ev_complete:
            conditional_ev[canonical] = ev_sum / compatible_mass
            unnormalized[canonical] = ev_sum
            ev_available[canonical] = True
            if not estimated:
                conditional_se[canonical] = Fraction(0)
                se_available[canonical] = True
            elif compatible_se_complete:
                conditional_se[canonical] = (
                    exact_sqrt(se_square_sum) / compatible_mass
                )
                se_available[canonical] = True
            else:
                unknown.add("uncertainty_row_missing")
        if reference_mass > 0 and reference_ev_complete:
            reference_ev[canonical] = reference_ev_sum / reference_mass
            reference_available[canonical] = True
            if estimated:
                if reference_se_complete:
                    reference_se[canonical] = (
                        exact_sqrt(reference_se_square_sum) / reference_mass
                    )
                else:
                    unknown.add("uncertainty_row_missing")
        if ev_available[canonical] and reference_available[canonical]:
            removed_ev[canonical] = (
                reference_ev[canonical] - conditional_ev[canonical]
            )
            removed_available[canonical] = True
        if not compatible_ev_complete or not reference_ev_complete:
            unknown.add("continuation_ev_row_missing")

    hero_policy_probability: list[Fraction | None] = [None] * continuation_count
    policy_ev = best_action_ev = local_regret = None
    best_continuation_action = None
    local_regret_available = False
    if data.get("hero_policy_probabilities") is not None:
        policy = data["hero_policy_probabilities"]
        values = {
            name: rational(policy[name]) for name in continuation_source
        }
        total = sum(values.values(), Fraction(0))
        assert abs(total - 1) <= Fraction(1, 10**6)
        for source, name in enumerate(continuation_source):
            hero_policy_probability[continuation_map[name]] = values[name] / total
        if all(ev_available):
            policy_ev = sum(
                (
                    hero_policy_probability[action] * conditional_ev[action]
                    for action in range(continuation_count)
                ),
                Fraction(0),
            )
            best_ev = conditional_ev[0]
            best_action = 0
            for action in range(continuation_count):
                if action == 0 or conditional_ev[action] > best_ev:
                    best_ev = conditional_ev[action]
                    best_action = action
            best_action_ev = best_ev
            best_continuation_action = continuation_canonical[best_action]
            local_regret = max(Fraction(0), best_ev - policy_ev)
            local_regret_available = True

    if compatible_mass == 0:
        classification = "zero_compatible_mass"
    elif unknown:
        classification = "unknown"
    else:
        classification = "ok"

    structural = []
    if blocked_count > 0:
        structural.append("intersects_range")
    if len(compatible) == 0:
        structural.append("removes_all_positive_reach")

    def optional(value: Fraction | None) -> str | None:
        return None if value is None else rational_string(value)

    return {
        "classification": classification,
        "unknown_reasons": [name for name in UNKNOWN_ORDER if name in unknown],
        "structural_blocker_flags": structural,
        "opponent_combo_count": combo_count,
        "reference_combo_count": len(positive),
        "compatible_combo_count": len(compatible),
        "blocked_reference_combo_count": blocked_count,
        "hero_cards": hero_sorted,
        "hero_card_blocked_combos": hero_card_blocked,
        "preconditioning_mass": rational_string(preconditioning_mass),
        "reference_mass": rational_string(reference_mass),
        "compatible_mass": rational_string(compatible_mass),
        "response_data_available": response_data_available,
        "response_actions": response_canonical,
        "response_action_kinds": [
            action_kind(name) for name in response_canonical
        ],
        "response_mass": [optional(value) for value in response_mass]
        if response_data_available
        else None,
        "response_probability": [optional(value) for value in response_probability]
        if response_data_available
        else None,
        "reference_response_mass": [
            optional(value) for value in reference_response_mass
        ]
        if response_data_available
        else None,
        "reference_response_probability": [
            optional(value) for value in reference_response_probability
        ]
        if response_data_available
        else None,
        "blocker_removed_response_mass": [
            optional(value) for value in removed_response_mass
        ]
        if response_data_available
        else None,
        "blocker_removed_response_probability": [
            optional(value) for value in removed_response_probability
        ]
        if response_data_available
        else None,
        "fold_mass": optional(fold_mass),
        "check_mass": optional(check_mass),
        "call_mass": optional(call_mass),
        "raise_mass": optional(raise_mass),
        "reference_fold_mass": optional(reference_fold_mass),
        "reference_check_mass": optional(reference_check_mass),
        "reference_call_mass": optional(reference_call_mass),
        "reference_raise_mass": optional(reference_raise_mass),
        "blocker_removed_fold_mass": optional(removed_fold_mass),
        "blocker_removed_check_mass": optional(removed_check_mass),
        "blocker_removed_call_mass": optional(removed_call_mass),
        "blocker_removed_raise_mass": optional(removed_raise_mass),
        "continuation_actions": continuation_canonical,
        "continuation_action_kinds": [
            action_kind(name) for name in continuation_canonical
        ],
        "continuation_ev_estimated": estimated,
        "conditional_action_ev_available": ev_available,
        "conditional_action_se_available": se_available,
        "conditional_action_ev": [optional(value) for value in conditional_ev],
        "conditional_action_se": [optional(value) for value in conditional_se],
        "unnormalized_counterfactual_value": [
            optional(value) for value in unnormalized
        ],
        "reference_action_ev_available": reference_available,
        "reference_conditional_action_ev": [
            optional(value) for value in reference_ev
        ],
        "reference_action_se": [optional(value) for value in reference_se],
        "blocker_removed_action_ev_available": removed_available,
        "blocker_removed_action_ev": [optional(value) for value in removed_ev],
        "local_regret_available": local_regret_available,
        "hero_policy_probability": [
            optional(value) for value in hero_policy_probability
        ],
        "policy_ev": optional(policy_ev),
        "best_action_ev": optional(best_action_ev),
        "best_continuation_action": best_continuation_action,
        "local_regret": optional(local_regret),
    }


def main() -> int:
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert document["schema"] == "pe-strategy-conditional-mass-examples/v1"
    assert document["analysis_row_schema"] == "pe-strategy-analysis-row/v1"
    assert document["metric_contract"] == "pe-strategy-retained-value/v1"
    examples = document["examples"]
    assert isinstance(examples, list) and examples
    ids = [example["id"] for example in examples]
    assert len(ids) == len(set(ids)), "example ids must be unique"
    required = {
        "plo4_pairwise_mixed_blocker_ablation",
        "holdem_pairwise_permuted_actions",
        "exact_small_plo4_river_showdown",
        "zero_compatible_mass",
        "unknown_missing_policy_row",
        "unknown_missing_continuation_ev_row",
        "estimated_with_complete_uncertainty",
        "unknown_missing_uncertainty_row",
        "plo6_bounded_memory",
    }
    assert required.issubset(ids)
    for example in examples:
        computed = evaluate(example)
        assert computed == example["expected"], (
            f"{example['id']}:\ncomputed {computed}\nexpected {example['expected']}"
        )
    print(f"test_strategy_conditional_mass: OK ({len(examples)} examples)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
