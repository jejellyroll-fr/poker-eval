#!/usr/bin/env python3
"""Run an opt-in six-seat #459 transfer campaign with active limpers.

The campaign solves one full preflop tree per variant and stack. It compares
the BTN's first-in decision after folds with the BTN decision reached after
the declared fold/limp history in that same frozen solve. Earlier limpers stay
active in the betting tree and retain their own ranges and decisions.
"""

from __future__ import annotations

import argparse
import json
import itertools
import math
from pathlib import Path
import statistics
import subprocess
import sys
from typing import Any

from preflop_transfer_campaign import (
    action_names,
    canonical_hash,
    make_domain_input,
    raise_increments,
    run,
    sha256_file,
)
from preflop_transfer_scenarios import ScenarioError, validate_manifest
from preflop_transfer_sampled_reach import case_confidence, sampled_range_reach, sampled_transfer_metrics


HERE = Path(__file__).resolve().parent
DEFAULT_HOLDEM_RANGES = (
    "AsKd", "AhKc", "AdKs", "AcKh", "QsJd", "QhJc",
)
DEFAULT_PLO4_RANGES = (
    "AsKdQhJc", "KsQdJhTc", "QsJdTh9c", "JsTd9h8c", "Ts9d8h7c", "9s8d7h6c",
)

RANKS = "23456789TJQKA"
SUITS = "cdhs"


class MissingStrategyRows(RuntimeError):
    """The sampled solver did not retain a required average-policy row."""


def checked_mass_product(values, label: str) -> float:
    """Reject underflow rather than reporting positive reach as impossible."""
    values = tuple(values)
    if any(not math.isfinite(value) or value < 0 for value in values):
        raise RuntimeError(f"{label} contains an invalid factor")
    # A structural zero determines the exact product regardless of factor order.
    if 0.0 in values:
        return 0.0
    result = 1.0
    for value in values:
        previous = result
        result *= value
        if not math.isfinite(result):
            raise RuntimeError(f"{label} overflowed finite precision")
        if previous > 0 and value > 0 and result < sys.float_info.min:
            raise RuntimeError(f"{label} underflowed normal precision")
    return result


def checked_mass_ratio(numerator: float, denominator: float) -> float:
    result = numerator / denominator
    if numerator > 0 and result < sys.float_info.min:
        raise RuntimeError("normalized reach underflowed normal precision")
    return result


def hand_card_mask(hand: str) -> int:
    if not isinstance(hand, str) or len(hand) not in (4, 8):
        raise RuntimeError(f"invalid concrete hand {hand!r}")
    mask = 0
    for offset in range(0, len(hand), 2):
        rank = RANKS.find(hand[offset].upper())
        suit = SUITS.find(hand[offset + 1].lower())
        if rank < 0 or suit < 0:
            raise RuntimeError(f"invalid concrete hand {hand!r}")
        bit = 1 << (rank * len(SUITS) + suit)
        if mask & bit:
            raise RuntimeError(f"hand {hand!r} repeats a card")
        mask |= bit
    return mask


def exact_range_conditioned_reach(
    range_profiles: list[dict[str, Any]],
    history_actions: list[dict[str, Any]],
    *,
    button_seat: int = 5,
    max_assignments: int = 1_000_000,
) -> dict[str, Any]:
    """Enumerate exact blocker and action-conditioned reach for a frozen tree.

    `history_actions` contains one row per public action before the target
    decision. Each row has `actor`, `action`, and `probability_by_hand` keyed
    by the actor's concrete combo. The count cap is checked before work, so an
    over-budget range never returns a partial mass as if it were exact.
    """
    if max_assignments <= 0:
        raise RuntimeError("range assignment budget must be positive")
    by_player: dict[int, list[tuple[int, float, str]]] = {}
    for profile in range_profiles:
        if not isinstance(profile, dict):
            raise RuntimeError("malformed range profile")
        player = profile.get("player")
        combos = profile.get("combos")
        if (isinstance(player, bool) or not isinstance(player, int) or
                not isinstance(combos, list) or player in by_player):
            raise RuntimeError("malformed or duplicate range profile")
        if profile.get("complete") is True and not combos:
            return {
                "status": "unsupported_unmaterialized_complete_range",
                "reason": f"seat P{player + 1} declares a complete range without concrete combos",
                "theoretical_assignments": None,
                "max_assignments": max_assignments,
                "range_joint_mass": None,
                "history_joint_mass": None,
                "history_reach_probability": None,
                "combo_reaches": [],
            }
        parsed: list[tuple[int, float, str]] = []
        seen_masks: set[int] = set()
        for combo in combos:
            hand = combo.get("hand") if isinstance(combo, dict) else None
            weight = combo.get("weight") if isinstance(combo, dict) else None
            if (isinstance(weight, bool) or not isinstance(weight, (int, float)) or
                    not math.isfinite(weight) or weight < 0.0):
                raise RuntimeError(f"invalid weight in range profile for seat {player}")
            mask = hand_card_mask(hand)
            if mask in seen_masks:
                raise RuntimeError(f"duplicate hand {hand!r} in range for seat {player}")
            seen_masks.add(mask)
            parsed.append((mask, float(weight), hand))
        by_player[player] = parsed
    if set(by_player) != set(range(6)):
        raise RuntimeError("exact range reach requires six seat profiles")

    positive_ranges = [
        [item for item in by_player[seat] if item[1] > 0.0]
        for seat in range(6)
    ]
    theoretical_assignments = math.prod(len(items) for items in positive_ranges)
    if theoretical_assignments > max_assignments:
        return {
            "status": "unsupported_budget",
            "reason": "cartesian_range_product_exceeds_assignment_budget",
            "theoretical_assignments": theoretical_assignments,
            "max_assignments": max_assignments,
            "range_joint_mass": None,
            "history_joint_mass": None,
            "history_reach_probability": None,
            "combo_reaches": [],
        }

    action_maps: list[tuple[int, dict[int, float]]] = []
    for action_row in history_actions:
        if not isinstance(action_row, dict):
            raise RuntimeError("malformed history strategy row")
        actor = action_row.get("actor")
        action = action_row.get("action")
        probabilities = action_row.get("probability_by_hand")
        if (isinstance(actor, bool) or not isinstance(actor, int) or
                not 0 <= actor < 6 or action not in {"fold", "call"} or
                not isinstance(probabilities, dict)):
            raise RuntimeError("malformed history strategy row")
        parsed_probabilities: dict[int, float] = {}
        for hand, probability in probabilities.items():
            if (not isinstance(probability, (int, float)) or
                    isinstance(probability, bool) or not math.isfinite(probability) or
                    not 0.0 <= probability <= 1.0):
                raise RuntimeError("invalid history action probability")
            mask = hand_card_mask(hand)
            if mask in parsed_probabilities:
                raise RuntimeError("duplicate hand in history strategy rows")
            parsed_probabilities[mask] = float(probability)
        action_maps.append((actor, parsed_probabilities))

    root_mass = 0.0
    history_mass = 0.0
    history_mass_by_button_hand: dict[int, float] = {}
    hand_names = {
        mask: hand for mask, _, hand in by_player[button_seat]
    }
    for mask, _, _ in by_player[button_seat]:
        history_mass_by_button_hand[mask] = 0.0
    legal_assignments = 0
    for assignment in itertools.product(*positive_ranges):
        masks = [item[0] for item in assignment]
        if any(masks[left] & masks[right]
               for left in range(6) for right in range(left + 1, 6)):
            continue
        legal_assignments += 1
        range_weight = checked_mass_product((item[1] for item in assignment), "joint range weight")
        root_mass += range_weight
        if not math.isfinite(root_mass):
            raise RuntimeError("blocker-compatible joint range mass overflowed")
        action_probabilities = []
        for actor, probabilities in action_maps:
            hand_mask = masks[actor]
            if hand_mask not in probabilities:
                raise MissingStrategyRows(
                    f"history strategy is missing actor P{actor + 1} hand "
                    f"{assignment[actor][2]!r}"
                )
            action_probabilities.append(probabilities[hand_mask])
        action_reach = checked_mass_product(action_probabilities, "history action reach")
        reached_mass = checked_mass_product((range_weight, action_reach), "history-conditioned joint mass")
        history_mass += reached_mass
        if not math.isfinite(history_mass):
            raise RuntimeError("history-conditioned joint mass overflowed")
        button_mask, _, button_hand = assignment[button_seat]
        hand_names[button_mask] = button_hand
        history_mass_by_button_hand[button_mask] = (
            history_mass_by_button_hand.get(button_mask, 0.0) + reached_mass
        )
    if root_mass <= 0.0:
        return {
            "status": "unsupported_zero_range_mass",
            "reason": "declared ranges have no blocker-compatible joint mass",
            "theoretical_assignments": theoretical_assignments,
            "max_assignments": max_assignments,
            "legal_joint_assignments": legal_assignments,
            "range_joint_mass": 0.0,
            "history_joint_mass": 0.0,
            "history_reach_probability": None,
            "combo_reaches": [],
        }
    if history_mass <= 0.0:
        for mask in history_mass_by_button_hand:
            history_mass_by_button_hand[mask] = 0.0
    combo_reaches = []
    for mask, reached_mass in sorted(history_mass_by_button_hand.items()):
        combo_reaches.append({
            "hand": hand_names[mask],
            "history_conditioned_weight": (
                checked_mass_ratio(reached_mass, history_mass) if history_mass > 0.0 else None
            ),
            "root_joint_reach_weight": checked_mass_ratio(reached_mass, root_mass),
        })
    return {
        "status": "zero_reach" if history_mass <= 0.0 else "exact",
        "reason": (
            "public history has zero exact realization reach"
            if history_mass <= 0.0 else None
        ),
        "theoretical_assignments": theoretical_assignments,
        "max_assignments": max_assignments,
        "legal_joint_assignments": legal_assignments,
        "range_joint_mass": root_mass,
        "history_joint_mass": history_mass,
        "history_reach_probability": checked_mass_ratio(history_mass, root_mass),
        "combo_reaches": combo_reaches,
    }


def tree_nodes(tree: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    nodes = tree.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise RuntimeError("multiway tree has no nodes")
    by_id: dict[str, dict[str, Any]] = {}
    indexes: dict[str, int] = {}
    for index, node in enumerate(nodes):
        if not isinstance(node, dict) or not isinstance(node.get("id"), str):
            raise RuntimeError("multiway tree contains a malformed node")
        node_id = node["id"]
        if node_id in by_id:
            raise RuntimeError(f"multiway tree repeats node id {node_id!r}")
        by_id[node_id] = node
        indexes[node_id] = index
    return by_id, indexes


def range_profile_provenance(tree: dict[str, Any], player_count: int = 6) -> list[dict[str, Any]]:
    profiles = tree.get("rangeProfiles")
    if not isinstance(profiles, list):
        raise RuntimeError("multiway tree has no per-seat range profiles")
    by_player: dict[int, dict[str, Any]] = {}
    for profile in profiles:
        if not isinstance(profile, dict):
            raise RuntimeError("multiway tree contains a malformed range profile")
        player = profile.get("player")
        if isinstance(player, bool) or not isinstance(player, int) or not 0 <= player < player_count:
            raise RuntimeError("multiway tree contains an invalid range seat")
        if player in by_player:
            raise RuntimeError(f"multiway tree repeats range seat {player}")
        combos = profile.get("combos")
        if not isinstance(combos, list):
            raise RuntimeError(f"range profile for seat {player} has no combo list")
        complete = profile.get("complete") is True
        total_weight = 0.0
        for combo in combos:
            if not isinstance(combo, dict) or not isinstance(combo.get("hand"), str):
                raise RuntimeError(f"range profile for seat {player} has a malformed combo")
            weight = combo.get("weight")
            if (isinstance(weight, bool) or not isinstance(weight, (int, float)) or
                    not math.isfinite(weight) or weight < 0.0):
                raise RuntimeError(f"range profile for seat {player} has an invalid weight")
            total_weight += float(weight)
        if not complete and (not combos or total_weight <= 0.0):
            raise RuntimeError(f"range profile for seat {player} has no positive range mass")
        by_player[player] = {
            "player": player, "complete": complete,
            "combo_count": len(combos),
            "total_input_weight": total_weight if not complete else None,
            "combo_weights_sha256": canonical_hash(combos),
        }
    if set(by_player) != set(range(player_count)):
        raise RuntimeError("multiway tree must declare a range profile for every seat")
    return [by_player[player] for player in range(player_count)]


def decision_node_for_history(
    tree: dict[str, Any],
    history: list[dict[str, Any]],
    *,
    button_seat: int,
    expected_pot: float,
    expected_to_call: float,
    seat_count: int = 6,
    require_limp: bool = True,
) -> tuple[int, dict[str, Any]]:
    """Follow exact public actions and prove the target decision is multiway."""
    nodes, indexes = tree_nodes(tree)
    current = tree.get("root")
    if not isinstance(current, str) or current not in nodes:
        raise RuntimeError("multiway tree has an invalid root id")
    for record in history:
        if not isinstance(record, dict):
            raise RuntimeError("multiway history contains a malformed action")
        node = nodes[current]
        expected_seat = record.get("seat")
        if node.get("type") != "player" or node.get("player") != expected_seat:
            raise RuntimeError(
                f"history expects seat {expected_seat} but tree node {current} "
                f"belongs to {node.get('player')!r}"
            )
        action_type = "call" if record.get("action") == "limp" else record.get("action")
        actions = node.get("actions")
        if not isinstance(actions, list):
            raise RuntimeError(f"tree node {current} has no action list")
        matches = [action for action in actions
                   if isinstance(action, dict) and action.get("type") == action_type]
        if len(matches) != 1 or not isinstance(matches[0].get("next"), str):
            raise RuntimeError(
                f"tree node {current} does not have one {action_type!r} branch"
            )
        current = matches[0]["next"]
        if current not in nodes:
            raise RuntimeError(f"tree action points to missing node {current!r}")

    node = nodes[current]
    if node.get("type") != "player" or node.get("player") != button_seat:
        raise RuntimeError("declared history does not reach the BTN decision")
    snapshot = node.get("snapshot")
    if not isinstance(snapshot, dict):
        raise RuntimeError("BTN decision has no state snapshot")
    active = snapshot.get("active")
    if (not isinstance(active, list) or len(active) != seat_count or
            any(value not in (0, 1) for value in active)):
        raise RuntimeError("BTN snapshot has an invalid active-player mask")
    active_seats = {seat for seat, is_active in enumerate(active) if is_active}
    limpers = {row["seat"] for row in history if row.get("action") == "limp"}
    required = {0, 1, button_seat, *limpers}
    if not required.issubset(active_seats) or len(active_seats) < 3:
        raise RuntimeError("target BTN node does not retain at least three active players")
    if require_limp and not limpers:
        raise RuntimeError("active multiway target must contain a limp history")
    try:
        pot = float(snapshot["pot"])
        to_call = float(snapshot["to_call"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("BTN snapshot has invalid pot or to-call values") from exc
    if abs(pot - expected_pot) > 1e-8 or abs(to_call - expected_to_call) > 1e-8:
        raise RuntimeError(
            f"BTN snapshot is {pot:g} pot / {to_call:g} to call; expected "
            f"{expected_pot:g} / {expected_to_call:g}"
        )
    return indexes[current], {"active_seats": sorted(active_seats), "snapshot": snapshot}


def history_action_nodes(
    tree: dict[str, Any], history: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    nodes, indexes = tree_nodes(tree)
    current = tree.get("root")
    if not isinstance(current, str) or current not in nodes:
        raise RuntimeError("multiway tree has an invalid root id")
    result = []
    for record in history:
        if not isinstance(record, dict):
            raise RuntimeError("multiway history contains a malformed action")
        node = nodes[current]
        actor = record.get("seat")
        action_type = "call" if record.get("action") == "limp" else record.get("action")
        if node.get("type") != "player" or node.get("player") != actor:
            raise RuntimeError("history action actor does not match the solver tree")
        actions = node.get("actions")
        matches = [action for action in actions or []
                   if isinstance(action, dict) and action.get("type") == action_type]
        if len(matches) != 1 or not isinstance(matches[0].get("next"), str):
            raise RuntimeError(
                f"tree node {current} does not have one {action_type!r} branch"
            )
        result.append({
            "tree_node_index": indexes[current],
            "actor": actor,
            "action": action_type,
        })
        current = matches[0]["next"]
        if current not in nodes:
            raise RuntimeError(f"tree action points to missing node {current!r}")
    return result


def decision_rows(
    path: Path, node_index: int, actor: int, *, allow_empty: bool = False,
) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            record = json.loads(line)
            if (record.get("record") != "decision" or
                    record.get("tree_node_index") != node_index or
                    record.get("actor") != actor):
                continue
            hand = record.get("hand")
            if not isinstance(hand, str) or hand in rows:
                raise RuntimeError(f"invalid or duplicate hand at {path}:{line_number}")
            rows[hand] = record
    if not rows and not allow_empty:
        raise MissingStrategyRows(
            f"no rows for actor P{actor + 1} at tree node {node_index}"
        )
    return rows


def history_action_probabilities(
    path: Path, node_index: int, actor: int, action_type: str,
) -> dict[str, float]:
    rows = decision_rows(path, node_index, actor)
    result: dict[str, float] = {}
    for hand, row in rows.items():
        actions = row.get("actions")
        if not isinstance(actions, list) or not actions:
            raise RuntimeError(f"malformed strategy actions for {hand!r} at node {node_index}")
        total = 0.0
        matches = []
        for action in actions:
            if not isinstance(action, dict):
                raise RuntimeError(f"malformed strategy action for {hand!r}")
            descriptor = action.get("descriptor")
            probability = action.get("probability")
            if (not isinstance(descriptor, str) or
                    isinstance(probability, bool) or
                    not isinstance(probability, (int, float)) or
                    not math.isfinite(probability) or not 0.0 <= probability <= 1.0):
                raise RuntimeError(f"invalid strategy distribution for {hand!r}")
            total += float(probability)
            if descriptor.casefold() == action_type:
                matches.append(float(probability))
        if abs(total - 1.0) > 1e-6 or len(matches) != 1:
            raise RuntimeError(
                f"history action {action_type!r} is missing or ambiguous for {hand!r}"
            )
        result[hand] = matches[0]
    return result


def active_context_record(
    *, variant: str, scenario_id: str, stack: float, history: list[dict[str, Any]],
    pot: float, to_call: float, tree_hash: str, policy_hash: str,
    actions: list[str], ranges: list[str], active_seats: list[int],
) -> dict[str, Any]:
    button_seat = 5
    seats = ["SB", "BB", "UTG", "HJ", "CO", "BTN"]
    base = {
        "variant": variant, "scenario_id": scenario_id, "stack_bb": stack,
        "pot_bb": pot, "to_call_bb": to_call, "actor": "BTN",
        "seats": seats, "active_seats": active_seats, "history": history,
        "tree_hash": tree_hash, "policy_hash": policy_hash,
        "actions": actions, "ranges": ranges, "rake": 0,
        "payoff": "chip_ev", "antes": 0,
    }
    game_id = 1 if variant == "holdem" else 2
    fields = {
        "version": 1, "game_id": game_id, "variant_id": game_id,
        "deck_card_count": 52, "street_id": 0,
        "acting_seat": button_seat, "seat_count": len(seats),
        "board_card_count": 0, "board_mask": 0,
        "legal_action_count": len(actions),
    }
    hashes = {
        "decision_context_hash": canonical_hash(base),
        "canonical_game_hash": canonical_hash({
            "game": variant, "seats": seats, "bb": 1, "sb": 0.5,
        }),
        "game_tree_hash": tree_hash,
        "frozen_policy_hash": policy_hash,
        "ordered_history_hash": canonical_hash(history),
        "seat_state_hash": canonical_hash({
            "actor": "BTN", "active_seats": active_seats, "stack_bb": stack,
        }),
        "pot_commitments_stacks_hash": canonical_hash({
            "pot_bb": pot, "to_call_bb": to_call, "stack_bb": stack,
        }),
        "rules_hash": canonical_hash({
            "game": variant, "betting": "no-limit" if variant == "holdem" else "pot-limit",
        }),
        "payoff_hash": canonical_hash("chip_ev"),
        "rake_hash": canonical_hash(0), "antes_hash": canonical_hash(0),
        "legal_actions_hash": canonical_hash(actions),
        "range_provenance_hash": canonical_hash(ranges),
        "chance_provenance_hash": canonical_hash({
            "seeded_solver": True, "board": "preflop", "active_seats": active_seats,
        }),
    }
    return {**fields, **hashes}


def range_weighted_transfer_summary(
    rows: list[dict[str, Any]], reach: dict[str, Any],
    *, expected_hands: list[str] | None = None,
    assessment_errors: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "record": "range_weighted_summary",
        "status": reach["status"],
        "scope": "local_btn_decision_under_exact_blocker_and_history_reach",
        "population_claim": False,
        "global_exploitability_claim": False,
        "range_joint_mass": reach["range_joint_mass"],
        "history_joint_mass": reach["history_joint_mass"],
        "history_reach_probability": reach["history_reach_probability"],
        "legal_joint_assignments": reach.get("legal_joint_assignments"),
        "theoretical_assignments": reach["theoretical_assignments"],
        "max_assignments": reach["max_assignments"],
        "combo_reaches": reach["combo_reaches"],
        "weighted_metrics": {},
    }
    if reach["status"] != "exact":
        summary["reason"] = reach["reason"]
        summary["root_weighted_local_regret_bb"] = None
        return summary
    if assessment_errors:
        summary["status"] = "unsupported_incomplete_combo_assessment"
        summary["reason"] = "one or more BTN combo transfer assessments were rejected"
        summary["assessment_errors"] = assessment_errors
        summary["weighted_metrics"] = {}
        summary["root_weighted_local_regret_bb"] = None
        return summary

    weights = {
        hand_card_mask(item["hand"]): item["history_conditioned_weight"]
        for item in reach["combo_reaches"]
    }
    result_by_hand: dict[int, dict[str, Any]] = {}
    for row in rows:
        mask = hand_card_mask(row["hand"])
        if mask in result_by_hand:
            raise RuntimeError(f"duplicate transfer result for hand {row['hand']!r}")
        result_by_hand[mask] = row
    expected_masks = ({hand_card_mask(hand) for hand in expected_hands}
                      if expected_hands is not None else set(weights))
    absent_reach = expected_masks - set(weights)
    if absent_reach:
        summary["status"] = "unsupported_missing_reach_rows"
        summary["reason"] = "BTN range includes combos without computed reach"
        summary["missing_combo_count"] = len(absent_reach)
        summary["weighted_metrics"] = {}
        summary["root_weighted_local_regret_bb"] = None
        return summary
    missing_rows = expected_masks - set(result_by_hand)
    unexpected_rows = set(result_by_hand) - expected_masks
    if missing_rows or unexpected_rows:
        summary["status"] = "unsupported_missing_decision_rows"
        summary["reason"] = "source/target EV policy rows do not cover the declared BTN range"
        summary["missing_combo_count"] = len(missing_rows)
        summary["unexpected_combo_count"] = len(unexpected_rows)
        summary["weighted_metrics"] = {}
        summary["root_weighted_local_regret_bb"] = None
        return summary
    if set(weights) != set(result_by_hand):
        summary["status"] = "unsupported_missing_decision_rows"
        summary["reason"] = "range reach and BTN action-EV rows cover different hands"
        summary["missing_combo_count"] = len(set(weights) ^ set(result_by_hand))
        summary["weighted_metrics"] = {}
        summary["root_weighted_local_regret_bb"] = None
        return summary

    metric_names = (
        "source_raise_frequency", "source_continue_frequency",
        "transferred_raise_frequency", "transferred_continue_frequency",
        "target_native_raise_frequency", "target_native_continue_frequency",
        "transferred_target_value_bb", "target_native_value_bb",
        "target_native_minus_transferred_value_bb",
        "transferred_best_action_regret_bb",
        "transferred_best_action_regret_upper_bound_bb",
        "transfer_value_uncertainty_bb",
        "native_minus_transferred_uncertainty_bb",
    )
    for name in metric_names:
        pairs = [(weights[mask], result.get(name))
                 for mask, result in result_by_hand.items()]
        if any(value is None or isinstance(value, bool) or
               not isinstance(value, (int, float)) or not math.isfinite(value)
               for _, value in pairs):
            summary["weighted_metrics"][name] = None
        else:
            summary["weighted_metrics"][name] = math.fsum(
                weight * float(value) for weight, value in pairs
            )
    regret = summary["weighted_metrics"]["transferred_best_action_regret_bb"]
    native_gain = summary["weighted_metrics"][
        "target_native_minus_transferred_value_bb"
    ]
    reach_probability = reach["history_reach_probability"]
    summary["root_weighted_local_regret_bb"] = (
        reach_probability * regret if regret is not None else None
    )
    summary["root_weighted_native_minus_transferred_value_bb"] = (
        reach_probability * native_gain if native_gain is not None else None
    )
    summary["uncertainty_semantics"] = (
        "history-weighted sum of per-combo action-EV uncertainty bounds; "
        "not a population confidence interval"
    )
    return summary


def summarize_seed_campaigns(seed_reports: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[tuple[str, str, float], list[dict[str, Any]]] = {}
    seeds = []
    for report in seed_reports:
        solver = report.get("solver", {})
        seed = solver.get("seed")
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise RuntimeError("seed report is missing its integer seed")
        seeds.append(seed)
        for case in report.get("range_weighted_summaries", []):
            key = (case["case_id"], case["variant"], float(case["stack_bb"]))
            grouped.setdefault(key, []).append(case)

    if len(set(seeds)) != len(seeds):
        raise RuntimeError("seed reports contain duplicate seeds")

    cases = []
    for (case_id, variant, stack_bb), rows in sorted(grouped.items()):
        metric_names = sorted({
            name for row in rows for name in row.get("weighted_metrics", {})
        })
        metric_summary = {}
        for name in metric_names:
            values = [
                float(row["weighted_metrics"][name]) for row in rows
                if row.get("status") == "exact"
                if isinstance(row.get("weighted_metrics", {}).get(name), (int, float))
                and not isinstance(row["weighted_metrics"][name], bool)
                and math.isfinite(row["weighted_metrics"][name])
            ]
            metric_summary[name] = {
                "seed_count": len(values),
                "mean": statistics.mean(values) if values else None,
                "between_seed_sample_sd": (
                    statistics.stdev(values) if len(values) > 1 else None
                ),
                "min": min(values) if values else None,
                "max": max(values) if values else None,
            }

        tolerance = 1e-6
        outcomes = {"supports_tighter": 0, "contradicts_tighter": 0,
                    "within_tolerance": 0, "unsupported": 0}
        directional_deltas = []
        for row in rows:
            metrics = row.get("weighted_metrics", {})
            source_continue = metrics.get("source_continue_frequency")
            target_continue = metrics.get("target_native_continue_frequency")
            if (row.get("status") != "exact" or
                    isinstance(source_continue, bool) or
                    isinstance(target_continue, bool) or
                    not isinstance(source_continue, (int, float)) or
                    not isinstance(target_continue, (int, float)) or
                    not math.isfinite(source_continue) or
                    not math.isfinite(target_continue)):
                outcomes["unsupported"] += 1
                continue
            delta = target_continue - source_continue
            directional_deltas.append(delta)
            if delta < -tolerance:
                outcomes["supports_tighter"] += 1
            elif delta > tolerance:
                outcomes["contradicts_tighter"] += 1
            else:
                outcomes["within_tolerance"] += 1
        cases.append({
            "case_id": case_id,
            "variant": variant,
            "stack_bb": stack_bb,
            "seed_count": len(rows),
            "complete_seed_count": sum(row.get("status") == "exact" for row in rows),
            "unsupported_seed_count": sum(row.get("status") != "exact" for row in rows),
            "tighter_hypothesis_seed_outcomes": outcomes,
            "target_minus_source_continue_frequency": {
                "seed_count": len(directional_deltas),
                "mean": statistics.mean(directional_deltas) if directional_deltas else None,
                "between_seed_sample_sd": (
                    statistics.stdev(directional_deltas)
                    if len(directional_deltas) > 1 else None
                ),
            },
            "weighted_metrics": metric_summary,
        })
    return {
        "schema": "pe-preflop-transfer-seed-summary/v1",
        "seeds": sorted(seeds),
        "replicate_count": len(seeds),
        "cases": cases,
        "uncertainty_semantics": (
            "between-seed sample standard deviations are descriptive dispersion "
            "across fixed independent seeds, not confidence intervals; per-action "
            "EV sampling uncertainty remains in each seed report"
        ),
        "tighter_hypothesis_semantics": (
            "support means target-native total continue frequency is below the "
            "first-in source frequency by more than 1e-6; contrary and unsupported "
            "cases are counted separately without a population claim"
        ),
    }


def validate_multiway_root(path: Path, *, stack: float) -> None:
    report = json.loads(path.read_text(encoding="utf-8"))
    root = report.get("root")
    if not isinstance(root, dict) or root.get("source") != "explicit-posts":
        raise RuntimeError(f"solver {path} did not use an explicit multiway root")
    expected_posts = [0.5, 1.0, 0.0, 0.0, 0.0, 0.0]
    if root.get("first_to_act") != 2 or root.get("posts") != expected_posts:
        raise RuntimeError(f"solver {path} did not preserve the six-seat blind root")
    if root.get("dead_money") != 0:
        raise RuntimeError(f"solver {path} moved player contributions to dead money")
    stacks = root.get("stacks")
    if not isinstance(stacks, list) or len(stacks) != 6:
        raise RuntimeError(f"solver {path} has invalid six-seat stacks")
    if any(abs(float(value) - stack) > 1e-8 for value in stacks):
        raise RuntimeError(f"solver {path} changed a seat's stack")


def run_six_seat_solve(
    args: argparse.Namespace, *, variant: str, stack: float,
    ranges: list[str], actions: list[str], history: list[dict[str, Any]],
    pot: float, to_call: float, run_dir: Path, require_limp: bool,
) -> dict[str, Any]:
    run_dir.mkdir(parents=True, exist_ok=True)
    tree_path = run_dir / "six-seat-tree.json"
    ev_path = run_dir / "action-ev.jsonl"
    report_path = run_dir / "solver-report.json"
    raises = raise_increments(actions, 1.0, 1.0)
    tree_command = [
        str(args.tree_builder), "--game", variant, "--players", "6",
        *(item for _ in range(6) for item in ("--stack", str(stack))),
        "--first-to-act", "2", "--pot", "1.5", "--to-call", "1",
        "--raises", raises, "--raise-cap", str(args.raise_cap),
        "--output", str(tree_path),
    ]
    for seat, range_text in enumerate(ranges):
        tree_command.extend(("--range", str(seat), range_text))
    run(tree_command, args.timeout_seconds)
    tree = json.loads(tree_path.read_text(encoding="utf-8"))
    ranges_provenance = range_profile_provenance(tree)
    node_index, state = decision_node_for_history(
        tree, history, button_seat=5, expected_pot=pot,
        expected_to_call=to_call, require_limp=require_limp,
    )
    solver_command = [
        str(args.solver), "--game", variant, "--players", "6",
        "--iterations", str(args.iterations), "--samples", "1",
        *(item for _ in range(6) for item in ("--stack", str(stack))),
        "--root-posts", "0.5,1,0,0,0,0", "--root-dead-money", "0",
        "--br-samples", "64", "--ev-samples", str(args.ev_samples),
        "--algorithm", "external-mccfr", "--backend", "cpu_ref",
        "--precision", "f64", "--threads", "1", "--target-mbb", "0",
        "--seed", str(args.seed), "--max-ram", "512", "--desc-limit", "64",
        "--report-rows", "0", "--sb", "0.5", "--bb", "1",
        "--tree", str(tree_path), "--output", str(report_path),
        "--ev-output", str(ev_path),
    ]
    for seat, range_text in enumerate(ranges):
        solver_command.extend((f"--range{seat}", range_text))
    run(solver_command, args.timeout_seconds)
    validate_multiway_root(report_path, stack=stack)
    try:
        rows = decision_rows(ev_path, node_index, 5)
    except MissingStrategyRows:
        rows = {}
    history_rows = []
    missing_history_rows = []
    for action_node in history_action_nodes(tree, history):
        try:
            history_rows.append({
                **action_node,
                "probability_by_hand": history_action_probabilities(
                    ev_path, action_node["tree_node_index"], action_node["actor"],
                    action_node["action"],
                ),
            })
        except MissingStrategyRows as exc:
            missing_history_rows.append({
                **action_node, "reason": str(exc),
            })
    button_profile = next(
        profile for profile in tree["rangeProfiles"] if profile["player"] == 5
    )
    button_hands = [combo["hand"] for combo in button_profile["combos"]]
    observed_masks = {hand_card_mask(hand) for hand in rows}
    expected_masks = {hand_card_mask(hand) for hand in button_hands}
    if observed_masks - expected_masks:
        raise RuntimeError("BTN decision EV rows contain hands outside its declared range")
    missing_decision_hands = [
        hand for hand in button_hands if hand_card_mask(hand) not in observed_masks
    ]
    return {
        "rows": rows, "node_index": node_index, "state": state,
        "tree": tree_path, "ev": ev_path, "report": report_path,
        "tree_hash": sha256_file(tree_path), "range_provenance": ranges_provenance,
        "range_profiles": tree["rangeProfiles"], "history_rows": history_rows,
        "button_hands": button_hands,
        "missing_decision_hands": missing_decision_hands,
        "missing_history_rows": missing_history_rows,
    }


def reach_sampling_family_size(manifest: dict, seed_count: int) -> int:
    """Count planned target estimates using the campaign's variant and stack loops."""
    if type(seed_count) is not int or seed_count < 1:
        raise ValueError("seed count must be a positive integer")
    total = 0
    for variant in ("holdem", "plo4"):
        cases = [c for c in manifest["scenarios"] if c["variant"] == variant]
        total += sum(c["limper_count"] != 0 for c in cases) * len(cases[0]["stack_sweep_bb"])
    return total * seed_count


def run_campaign(args: argparse.Namespace) -> int:
    validation = validate_manifest(args.manifest)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    defaults = manifest["defaults"]
    results: list[dict[str, Any]] = []
    range_summaries: list[dict[str, Any]] = []
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for variant, ranges in (("holdem", args.holdem_ranges), ("plo4", args.plo4_ranges)):
        variant_cases = [case for case in manifest["scenarios"] if case["variant"] == variant]
        source_actions = variant_cases[0]["source_actions"]
        range_list = list(ranges)
        for stack in variant_cases[0]["stack_sweep_bb"]:
            source_history = [
                {"seat": row["seat"], "action": "fold"}
                for row in variant_cases[0]["history"]
            ]
            source_run = run_six_seat_solve(
                args, variant=variant, stack=float(stack), ranges=range_list,
                actions=source_actions, history=source_history,
                pot=float(defaults["small_blind"] + defaults["big_blind"]),
                to_call=float(defaults["big_blind"]),
                run_dir=args.output_dir / variant / f"{stack}bb" / "source",
                require_limp=False,
            )
            source_rows = source_run["rows"]
            for case in variant_cases:
                if case["limper_count"] == 0:
                    continue
                target_run = run_six_seat_solve(
                    args, variant=variant, stack=float(stack), ranges=range_list,
                    actions=case["target_actions"], history=case["history"],
                    pot=float(case["pot"]), to_call=float(case["to_call"]),
                    run_dir=args.output_dir / variant / f"{stack}bb" / case["id"],
                    require_limp=True,
                )
                target_rows = target_run["rows"]
                if canonical_hash(source_run["range_profiles"]) != canonical_hash(
                    target_run["range_profiles"]
                ):
                    raise RuntimeError(
                        f"{case['id']}: source and target declared different root ranges"
                    )
                if target_run["missing_history_rows"]:
                    reach = {
                        "status": "unsupported_missing_strategy_rows",
                        "reason": "one or more pre-BTN history action rows are absent",
                        "missing_rows": target_run["missing_history_rows"],
                        "theoretical_assignments": None,
                        "max_assignments": args.max_range_assignments,
                        "range_joint_mass": None,
                        "history_joint_mass": None,
                        "history_reach_probability": None,
                        "combo_reaches": [],
                    }
                else:
                    try:
                        reach = exact_range_conditioned_reach(
                            target_run["range_profiles"], target_run["history_rows"],
                            max_assignments=args.max_range_assignments,
                        )
                    except MissingStrategyRows as exc:
                        reach = {
                            "status": "unsupported_missing_strategy_rows",
                            "reason": str(exc),
                            "theoretical_assignments": None,
                            "max_assignments": args.max_range_assignments,
                            "range_joint_mass": None,
                            "history_joint_mass": None,
                            "history_reach_probability": None,
                            "combo_reaches": [],
                        }
                combo_reaches = {
                    hand_card_mask(item["hand"]): item
                    for item in reach["combo_reaches"]
                }
                case_results = []
                assessment_errors = []
                source_by_mask = {
                    hand_card_mask(hand): (hand, row)
                    for hand, row in source_rows.items()
                }
                target_by_mask = {
                    hand_card_mask(hand): (hand, row)
                    for hand, row in target_rows.items()
                }
                expected_masks = {
                    hand_card_mask(hand) for hand in target_run["button_hands"]
                }
                if (set(source_by_mask) - expected_masks or
                        set(target_by_mask) - expected_masks):
                    raise RuntimeError(
                        f"{case['id']}: solver EV rows contain hands outside the declared BTN range"
                    )
                comparable_masks = set(source_by_mask) & set(target_by_mask)
                for mask in sorted(comparable_masks):
                    hand, source_row = source_by_mask[mask]
                    _, target_row = target_by_mask[mask]
                    source_names = action_names(
                        source_row, case["source_actions"],
                        float(defaults["big_blind"]), 1.0,
                    )
                    target_names = action_names(
                        target_row, case["target_actions"],
                        float(defaults["big_blind"]), float(case["to_call"]),
                    )
                    source_policy_hash = canonical_hash([
                        {"descriptor": source_names[index], "probability": action["probability"]}
                        for index, action in enumerate(source_row["actions"])
                    ])
                    target_policy_hash = canonical_hash([
                        {"descriptor": target_names[index], "probability": action["probability"]}
                        for index, action in enumerate(target_row["actions"])
                    ])
                    source_context = active_context_record(
                        variant=variant, scenario_id="first_in_btn", stack=float(stack),
                        history=source_history, pot=float(defaults["small_blind"] + defaults["big_blind"]),
                        to_call=float(defaults["big_blind"]),
                        tree_hash=source_run["tree_hash"],
                        policy_hash=source_policy_hash, actions=source_names,
                        ranges=range_list,
                        active_seats=source_run["state"]["active_seats"],
                    )
                    target_context = active_context_record(
                        variant=variant, scenario_id=case["id"], stack=float(stack),
                        history=case["history"], pot=float(case["pot"]),
                        to_call=float(case["to_call"]), tree_hash=target_run["tree_hash"],
                        policy_hash=target_policy_hash, actions=target_names,
                        ranges=range_list,
                        active_seats=target_run["state"]["active_seats"],
                    )
                    run_dir = args.output_dir / variant / f"{stack}bb" / case["id"]
                    domain_input_path = run_dir / f"transfer-input-{hand}.json"
                    try:
                        domain_input = make_domain_input(
                            case, source_row, target_row, source_names, target_names,
                            source_context, target_context,
                        )
                    except RuntimeError as exc:
                        assessment_errors.append({
                            "hand": hand,
                            "status": "rejected_action_mapping_or_ev_coverage",
                            "reason": str(exc),
                        })
                        continue
                    domain_input_path.write_text(
                        json.dumps(domain_input, sort_keys=True, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    completed = subprocess.run(
                        [str(args.transfer_report), "--input", str(domain_input_path)],
                        capture_output=True, text=True, timeout=args.timeout_seconds,
                    )
                    if completed.returncode:
                        if completed.returncode == 3:
                            assessment_errors.append({
                                "hand": hand,
                                "status": "rejected_by_transfer_contract",
                                "reason": completed.stderr.strip(),
                            })
                            continue
                        raise RuntimeError(
                            f"transfer assessment failed for {case['id']} {hand}: "
                            f"{completed.stderr.strip()}"
                        )
                    combo_reach = combo_reaches.get(mask)
                    transfer_result = json.loads(completed.stdout)
                    result_row = {
                        "record": "combo_result",
                        "case_id": case["id"], "variant": variant,
                        "limper_count": case["limper_count"],
                        "active_player_count": len(target_run["state"]["active_seats"]),
                        "active_seats": target_run["state"]["active_seats"],
                        "stack_bb": stack, "hand": hand,
                        "source_node": source_run["node_index"],
                        "target_node": target_run["node_index"],
                        "conditional_history_reach": reach["history_reach_probability"],
                        "manifest_conditional_reach_reference": case["conditional_reach"],
                        "range_reach_status": reach["status"],
                        "missing_source_combo_count": len(expected_masks - set(source_by_mask)),
                        "missing_target_combo_count": len(expected_masks - set(target_by_mask)),
                        "combo_reach_weight": (
                            combo_reach["root_joint_reach_weight"]
                            if combo_reach else None
                        ),
                        "history_conditioned_combo_weight": (
                            combo_reach["history_conditioned_weight"]
                            if combo_reach else None
                        ),
                        "range_prior_inputs": range_list,
                        "range_profile_provenance": target_run["range_provenance"],
                        "source_tree_sha256": source_run["tree_hash"],
                        "target_tree_sha256": target_run["tree_hash"],
                        "source_action_ev_sha256": sha256_file(source_run["ev"]),
                        "target_action_ev_sha256": sha256_file(target_run["ev"]),
                        "mapping_hash": case["mapping_hash"],
                        **transfer_result,
                    }
                    case_results.append(result_row)
                    results.append(result_row)
                summary = {
                    "case_id": case["id"], "variant": variant,
                    "stack_bb": stack, "limper_count": case["limper_count"],
                    "frozen_inputs": {
                        "source_tree_sha256": source_run["tree_hash"],
                        "target_tree_sha256": target_run["tree_hash"],
                        "source_action_ev_sha256": sha256_file(source_run["ev"]),
                        "target_action_ev_sha256": sha256_file(target_run["ev"]),
                        "range_profile_provenance": target_run["range_provenance"],
                        "mapping_hash": case["mapping_hash"],
                    },
                    "decision_row_coverage": {
                        "expected_combo_count": len(expected_masks),
                        "source_rows": len(source_by_mask),
                        "target_rows": len(target_by_mask),
                        "comparable_rows": len(comparable_masks),
                        "assessment_error_count": len(assessment_errors),
                        "assessment_errors": assessment_errors,
                        "missing_source_combo_count": len(expected_masks - set(source_by_mask)),
                        "missing_target_combo_count": len(expected_masks - set(target_by_mask)),
                    },
                    **range_weighted_transfer_summary(
                        case_results, reach,
                        expected_hands=target_run["button_hands"],
                        assessment_errors=assessment_errors,
                    ),
                }
                if args.reach_samples and reach["status"] == "unsupported_budget":
                    seed_hash = canonical_hash([args.seed, variant, stack, case["id"]])
                    sample_seed = int(seed_hash.rsplit(":", 1)[-1][:16], 16)
                    try:
                        estimate = sampled_range_reach(
                            target_run["range_profiles"], target_run["history_rows"],
                            draws=args.reach_samples, seed=sample_seed,
                            confidence=getattr(args, "reach_case_confidence", args.reach_confidence),
                        )
                        estimate["local_metrics"] = (
                            {"status": "unsupported_rejected_assessments", "metrics": {}}
                            if assessment_errors else sampled_transfer_metrics(
                                case_results, estimate, target_run["button_hands"]))
                    except (ValueError, RuntimeError) as exc:
                        estimate = {"status": "unsupported_sampling_evidence", "reason": str(exc),
                                    "exact": False, "seed": sample_seed}
                    summary["sampled_reach_estimate"] = estimate
                range_summaries.append(summary)
    output = {
        "schema": "pe-preflop-transfer-active-multiway/v2",
        "validation": validation,
        "scope": {
            "type": "six_seat_active_multiway_conditional",
            "raise_cap_per_round": args.raise_cap,
            "active_limper_counts": [1, 2],
            "active_players_include_blinds_limpers_and_btn": True,
            "source_and_target_use_six_seat_solved_trees": True,
            "variants": ["holdem", "plo4"],
            "stack_sweep_bb": [20, 40, 100],
            "range_weighted_root_reach": "exact for declared six-seat ranges when within max-range-assignments; otherwise explicitly unsupported",
            "max_range_assignments": args.max_range_assignments,
            "reach_samples_when_over_budget": args.reach_samples,
            "reach_sampling_confidence": args.reach_confidence,
            "reach_confidence_scope": getattr(args, "reach_confidence_scope", "case"),
            "reach_confidence_family_size": getattr(args, "reach_family_size", 1),
            "reach_case_confidence": getattr(args, "reach_case_confidence", args.reach_confidence),
            "population_claim": False,
            "global_exploitability_claim": False,
        },
        "solver": {
            "iterations": args.iterations, "ev_samples_per_action": args.ev_samples,
            "seed": args.seed, "algorithm": "external-mccfr",
            "backend": "cpu_ref", "payoff": "chip_ev", "rake": 0,
            "raise_cap_per_round": args.raise_cap,
        },
        "result_count": len(results), "results": results,
        "range_weighted_summary_count": len(range_summaries),
        "range_weighted_summaries": range_summaries,
    }
    output_path = args.output_dir / "active-multiway-transfer-campaign.json"
    output_path.write_text(json.dumps(output, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "complete", "result_count": len(results), "report": str(output_path)}))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=HERE / "preflop_transfer_scenarios.json")
    parser.add_argument("--tree-builder", type=Path, required=True)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--transfer-report", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=2000)
    parser.add_argument("--ev-samples", type=int, default=64)
    parser.add_argument("--seed", type=int, default=20261204)
    parser.add_argument(
        "--additional-seed", action="append", default=[], type=int,
        help="add an independent seed replicate; repeat up to 15 times",
    )
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--raise-cap", type=int, default=1)
    parser.add_argument("--max-range-assignments", type=int, default=1_000_000)
    parser.add_argument("--reach-samples", type=int, default=0,
                        help="optional independent draws when exact reach exceeds the assignment budget")
    parser.add_argument("--reach-confidence", type=float, default=0.95,
                        help="confidence at the requested scope")
    parser.add_argument("--reach-confidence-scope", choices=("case", "campaign"), default="case",
                        help="allocate confidence per case or across all cases and seed replicates")
    parser.add_argument("--holdem-ranges", nargs=6, default=DEFAULT_HOLDEM_RANGES)
    parser.add_argument("--plo4-ranges", nargs=6, default=DEFAULT_PLO4_RANGES)
    args = parser.parse_args(argv)
    if min(args.iterations, args.ev_samples, args.timeout_seconds,
           args.max_range_assignments) <= 0:
        parser.error("iterations, ev-samples, timeout-seconds and max-range-assignments must be positive")
    if not 0 <= args.reach_samples <= 10_000_000 or not 0 < args.reach_confidence < 1:
        parser.error("reach-samples must be 0..10000000 and confidence must be between zero and one")
    if not 1 <= args.raise_cap <= 4:
        parser.error("raise-cap must be between 1 and 4 for the bounded multiway campaign")
    seeds = [args.seed, *args.additional_seed]
    if len(seeds) > 16 or len(set(seeds)) != len(seeds):
        parser.error("seed replicates must be unique and limited to 16 total")
    args.holdem_ranges = tuple(args.holdem_ranges)
    args.plo4_ranges = tuple(args.plo4_ranges)
    try:
        family_size = 1
        if args.reach_confidence_scope == "campaign":
            validate_manifest(args.manifest)
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
            # Include targets that may ultimately use exact reach instead of sampling.
            family_size = reach_sampling_family_size(manifest, len(seeds))
        args.reach_family_size = family_size
        args.reach_case_confidence = case_confidence(args.reach_confidence, family_size)
        if len(seeds) == 1:
            return run_campaign(args)
        seed_reports = []
        for seed in seeds:
            replicate_args = argparse.Namespace(**vars(args))
            replicate_args.seed = seed
            replicate_args.output_dir = args.output_dir / f"seed-{seed}"
            status = run_campaign(replicate_args)
            if status != 0:
                return status
            report_path = replicate_args.output_dir / "active-multiway-transfer-campaign.json"
            seed_reports.append(json.loads(report_path.read_text(encoding="utf-8")))
        summary = summarize_seed_campaigns(seed_reports)
        summary["replicate_reports"] = [
            {
                "seed": seed,
                "report": str(
                    args.output_dir / f"seed-{seed}" /
                    "active-multiway-transfer-campaign.json"
                ),
            }
            for seed in seeds
        ]
        args.output_dir.mkdir(parents=True, exist_ok=True)
        summary_path = args.output_dir / "active-multiway-transfer-seed-summary.json"
        summary_path.write_text(
            json.dumps(summary, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps({
            "status": "complete", "replicate_count": len(seeds),
            "report": str(summary_path),
        }))
        return 0
    except (OSError, ValueError, ScenarioError, RuntimeError,
            subprocess.TimeoutExpired) as exc:
        print(f"active multiway preflop campaign failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
