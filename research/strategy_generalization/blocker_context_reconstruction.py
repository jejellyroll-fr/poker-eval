"""Reconstruct blocker-conditioned policy context from persisted PLO4 rows.

This module intentionally reports aggregate conditional EVs as unavailable for
per-opponent-pair use: the exporter does not persist that joint tensor.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from solver_profile_rows import parse_weighted_range

SCHEMA = "pe-plo4-blocker-context-reconstruction/v1"


def conditional_opponent_actions(
    manifest: dict[str, Any],
    profile: dict[str, Any],
    ranges_text: tuple[str, str] | list[str],
    hero_seat: int,
    node_id: int,
    hero_combo_index: int,
) -> dict[str, Any]:
    """Return exact policy action mass conditional on a hero combo and node.

    The hero seat is the opponent of the actor at ``node_id``. Reach of the
    hero's public history cancels in this conditional distribution; the
    opponent's own prior action reach is retained for each compatible combo.
    """
    if hero_seat not in (0, 1) or len(ranges_text) != 2:
        raise ValueError("two ranges and a valid hero seat are required")
    if profile.get("tree_hash") != manifest.get("tree_hash"):
        raise ValueError("profile and manifest tree hashes differ")
    ranges = [parse_weighted_range(value, f"range{seat}") for seat, value in enumerate(ranges_text)]
    if profile.get("range_hashes") != [
        manifest["ranges"][seat]["hash"] for seat in (0, 1)
    ]:
        raise ValueError("profile and manifest range hashes differ")
    if not 0 <= hero_combo_index < len(ranges[hero_seat]):
        raise ValueError("hero combo index is out of range")
    decisions = {item["node"]: item for item in profile["decisions"]}
    node = decisions.get(node_id)
    if node is None or node["player"] == hero_seat:
        raise ValueError("node must be an opponent decision for the selected hero seat")
    opponent_seat = 1 - hero_seat
    opponent_hand = ranges[hero_seat][hero_combo_index]
    by_path = {item["path"]: item for item in profile["decisions"]}
    path_actions = node["path"].split("/")[1:]
    compatible = []
    for combo_index, hand in enumerate(ranges[opponent_seat]):
        if opponent_hand["mask"] & hand["mask"]:
            continue
        reach = 1.0
        parent_path = "r"
        for action_id in path_actions:
            parent = by_path[parent_path]
            if parent["player"] == opponent_seat:
                parent_combo = combo_index
                action_index = parent["action_ids"].index(action_id)
                reach *= float(parent["probabilities"][action_index][parent_combo])
            parent_path += "/" + action_id
        compatible.append({"combo_index": combo_index, "hand": hand["cards"],
                           "range_weight": float(hand["weight"]), "reach": reach,
                           "mass": float(hand["weight"]) * reach})
    mass = sum(item["mass"] for item in compatible)
    if mass <= 0.0:
        return {"status": "UNSUPPORTED_ZERO_MASS", "action_ids": node["action_ids"],
                "probabilities": None, "compatible_opponent_combos": compatible,
                "compatible_mass": mass}
    action_mass = [
        sum(item["mass"] * float(node["probabilities"][action][item["combo_index"]])
            for item in compatible) / mass
        for action in range(len(node["action_ids"]))
    ]
    return {"status": "SUPPORTED", "action_ids": node["action_ids"],
            "probabilities": action_mass, "compatible_opponent_combos": compatible,
            "compatible_mass": mass}


def _validate(bundle: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    profile, rows = bundle.get("profile"), bundle.get("rows")
    if not isinstance(profile, dict) or not isinstance(rows, dict):
        raise TypeError("profile and row report are required")
    if profile.get("tree_hash") != rows.get("tree", {}).get("hash"):
        raise ValueError("profile and rows have different tree hashes")
    if profile.get("range_hashes") != [x.get("hash") for x in rows.get("ranges", [])]:
        raise ValueError("profile and rows have different ordered range hashes")
    row_board = rows.get("board", "")
    if sorted(profile.get("board", [])) != sorted(
        [row_board[offset:offset + 2] for offset in range(0, len(row_board), 2)]
    ):
        raise ValueError("profile and rows have different boards")
    return profile, rows


def reconstruct(bundle: dict[str, Any]) -> dict[str, Any]:
    profile, row_profile = _validate(bundle)
    policy_by_node = {item["node"]: item for item in profile["decisions"]}
    rows_by_node = {item["node"]: item for item in row_profile["nodes"]}
    if set(policy_by_node) != set(rows_by_node):
        raise ValueError("policy and row node coverage differs")
    decisions: list[dict[str, Any]] = []
    for node_id in sorted(policy_by_node):
        policy, node = policy_by_node[node_id], rows_by_node[node_id]
        if (policy["path"], policy["player"], policy["action_ids"]) != (
            node["path"], node["player"], node["action_ids"]
        ):
            raise ValueError(f"node {node_id} policy/row semantics differ")
        width, actions = profile["combo_width"], policy["action_ids"]
        if len(policy["probabilities"]) != len(actions):
            raise ValueError(f"node {node_id} action vectors differ in length")
        for action_vector in policy["probabilities"]:
            if len(action_vector) != width or any(not math.isfinite(float(x)) for x in action_vector):
                raise ValueError(f"node {node_id} has invalid action vector")
        if len(node["rows"]) != width:
            raise ValueError(f"node {node_id} row width differs")
        combo_rows = []
        for combo, row in enumerate(node["rows"]):
            probabilities = [float(vector[combo]) for vector in policy["probabilities"]]
            if abs(sum(probabilities) - 1.0) > 1e-9:
                raise ValueError(f"node {node_id} combo {combo} is not normalized")
            combo_rows.append({
                "combo_index": combo,
                "hand": row["hand"],
                "hand_mask": row["hand_mask"],
                "reach_weight_exported": row["reach_weight"],
                "action_probabilities": dict(zip(actions, probabilities, strict=True)),
                "conditional_action_ev": row["conditional_action_ev"],
                "conditional_action_ev_pairwise": None,
            })
        decisions.append({"node": node_id, "path": node["path"], "player": node["player"],
                          "action_ids": actions, "combos": combo_rows})

    root = next(item for item in decisions if item["path"] == "r")
    player_hands = {0: [], 1: []}
    for item in root["combos"]:
        player_hands[root["player"]].append(item)
    # The other range is identified from any row node for its acting seat.
    for seat in (0, 1):
        if player_hands[seat]:
            continue
        first = next(item for item in decisions if item["player"] == seat)
        player_hands[seat] = first["combos"]
    pair_rows = []
    for node in decisions:
        hero_seat = node["player"]
        opponent_seat = 1 - hero_seat
        opponent_node = next(item for item in decisions if item["player"] == opponent_seat)
        for hero in node["combos"]:
            compatible = [opp for opp in opponent_node["combos"]
                          if not (int(hero["hand_mask"]) & int(opp["hand_mask"]))]
            pair_rows.append({
                "node": node["node"], "hero_hand": hero["hand"],
                "compatible_opponent_count": len(compatible),
                "compatible_opponent_hands": [opp["hand"] for opp in compatible],
                "compatible_mass": None,
                "compatible_mass_status": "unavailable: per-combo range weights are not in the persisted profile rows",
                "opponent_action_mass": None,
            })
    # Condition the acting player's exported per-combo action vectors on each
    # compatible hero hand from the other seat. Exported reach_weight is the
    # actor-side combo weight after the public history and is the mass used by
    # the row exporter for this decision node.
    conditioned: list[dict[str, Any]] = []
    range_weights: dict[int, dict[str, float]] = {}
    for seat, text in enumerate(bundle.get("weighted_ranges", [])):
        range_weights[seat] = {
            hand: float(weight) for hand, weight in
            (entry.split(":", 1) for entry in text.split(","))
        }
    if set(range_weights) != {0, 1}:
        raise ValueError("both explicit weighted ranges are required")
    range_rows = {seat: rows for seat, rows in range_weights.items()}
    masks_by_seat = {seat: {row["hand"]: int(row["hand_mask"])
                            for row in rows_by_node[next(n["node"] for n in decisions
                                                         if n["player"] == seat)]["rows"]}
                      for seat in (0, 1)}
    joint_mass = sum(
        weight0 * weight1
        for hand0, weight0 in range_rows[0].items()
        for hand1, weight1 in range_rows[1].items()
        if not (masks_by_seat[0][hand0] & masks_by_seat[1][hand1])
    )
    by_path = {item["path"]: item for item in decisions}
    policy_index = {item["node"]: policy_by_node[item["node"]] for item in decisions}
    reach_audit = []
    for node in decisions:
        path_actions = node["path"].split("/")[1:]
        for hand in masks_by_seat[node["player"]]:
            combo_index = next(i for i, row in enumerate(rows_by_node[node["node"]]["rows"])
                               if row["hand"] == hand)
            reconstructed = 0.0
            for other_hand in masks_by_seat[1 - node["player"]]:
                if masks_by_seat[node["player"]][hand] & masks_by_seat[1 - node["player"]][other_hand]:
                    continue
                pair_mass = (range_rows[node["player"]][hand] *
                             range_rows[1 - node["player"]][other_hand] / joint_mass)
                probability = 1.0
                parent_path = "r"
                for action_id in path_actions:
                    parent = by_path[parent_path]
                    parent_policy = policy_index[parent["node"]]
                    parent_combo = next(i for i, row in enumerate(rows_by_node[parent["node"]]["rows"])
                                        if row["hand"] == (hand if parent["player"] == node["player"] else other_hand))
                    action_index = parent["action_ids"].index(action_id)
                    probability *= float(parent_policy["probabilities"][action_index][parent_combo])
                    parent_path += "/" + action_id
                reconstructed += pair_mass * probability
            exported = float(rows_by_node[node["node"]]["rows"][combo_index]["reach_weight"])
            reach_audit.append({"node": node["node"], "hand": hand,
                                "reconstructed_joint_reach": reconstructed,
                                "exported_reach_weight": exported,
                                "absolute_delta": abs(reconstructed - exported)})
    root_rows = rows_by_node[root["node"]]["rows"]
    hero_by_seat = {root["player"]: root_rows}
    other_seat = 1 - root["player"]
    other_node = next(item for item in decisions if item["player"] == other_seat)
    hero_by_seat[other_seat] = rows_by_node[other_node["node"]]["rows"]
    for node in decisions:
        acting_seat = node["player"]
        hero_seat = 1 - acting_seat
        for hero in hero_by_seat[hero_seat]:
            compatible = [row for row in rows_by_node[node["node"]]["rows"]
                          if not (int(hero["hand_mask"]) & int(row["hand_mask"]))]
            weights = range_weights.get(acting_seat, {})
            if any(row["hand"] not in weights for row in compatible):
                raise ValueError(f"node {node['node']} lacks an explicit actor range weight")
            mass = sum(weights[row["hand"]] for row in compatible)
            if mass <= 0.0:
                conditioned.append({"node": node["node"], "hero_hand": hero["hand"],
                                    "compatible_count": len(compatible), "compatible_mass": mass,
                                    "action_mass": None})
                continue
            action_mass = {
                action: sum(weights[row["hand"]] * float(row["action_probabilities"][i])
                            for row in compatible) / mass
                for i, action in enumerate(node["action_ids"])
            }
            action_conditioned_ranges = {
                action: [
                    {"hand": row["hand"],
                     "range_weight": weights[row["hand"]],
                     "action_probability": float(row["action_probabilities"][i]),
                     "unnormalized_action_mass": weights[row["hand"]] *
                         float(row["action_probabilities"][i])}
                    for row in compatible
                ]
                for i, action in enumerate(node["action_ids"])
            }
            conditioned.append({"node": node["node"], "acting_seat": acting_seat,
                                "hero_hand": hero["hand"], "compatible_count": len(compatible),
                                "compatible_mass": mass, "action_mass": action_mass,
                                "action_conditioned_opponent_ranges": action_conditioned_ranges})
    return {
        "schema": SCHEMA,
        "profile_id": row_profile["profile_id"],
        "tree_hash": profile["tree_hash"],
        "strategy_hash": profile["strategy_hash"],
        "decision_count": len(decisions),
        "combo_reach_row_count": sum(len(item["combos"]) for item in decisions),
        "decisions": decisions,
        "blocker_contexts": pair_rows,
        "hero_conditioned_opponent_actions": conditioned,
        "joint_mass": joint_mass,
        "reach_audit": reach_audit,
        "reach_audit_max_abs_delta": max(item["absolute_delta"] for item in reach_audit),
        "unsupported_fields": {
            "compatible_mass": "per-combo original range weights are not included in the exported manifest/profile rows",
            "opponent_action_mass": "opponent action is not jointly indexed with hero combo reach in these row exports",
            "pairwise_conditional_ev": "conditional_action_ev is already aggregated over compatible opponent combos",
            "showdown_equity": "no per-compatible-pair terminal payoff tensor is persisted",
            "continuation_value": "only aggregate conditional action EV is persisted; pair-conditioned continuation is absent",
        },
        "reach_values_status": "exported row reach weights are preserved; an independent path traversal requires combo range weights and joint reach provenance",
    }


def main() -> None:
    root = Path(__file__).resolve().parent
    bundle = json.loads((root / "fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    print(json.dumps(reconstruct(bundle), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
