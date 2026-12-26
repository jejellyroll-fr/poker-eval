"""Reconstruct blocker-conditioned policy context from persisted PLO4 rows.

Explicit weighted ranges and the frozen tree/policy are sufficient to recover
joint reach, hero-conditioned action mass, and exact pairwise continuation EVs.
The pairwise values are reconstructed from the tree and evaluator, then checked
against the persisted aggregate conditional-EV rows.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from functools import cache
from pathlib import Path
from typing import Any

from solver_profile_rows import omaha_best_value, parse_weighted_range
from solver_profiles import validate_profile_payload

SCHEMA = "pe-plo4-blocker-context-reconstruction/v1"
REACH_TOLERANCE = 1e-12
EV_TOLERANCE_CHIPS = 1e-9


def _weighted_range_hash(range_text: str, label: str) -> str:
    """Match pe_plo4_weighted_range_hash over canonical combo masks/weights."""
    combos = parse_weighted_range(range_text, label)
    payload = [f"pe-plo4-weighted-range/v1|{len(combos)}|"]
    for combo in combos:
        card_ids = [card_id for card_id in range(52)
                    if (int(combo["mask"]) >> card_id) & 1]
        weight_bits = struct.pack(">d", float(combo["weight"])).hex()
        payload.append(f"[{','.join(map(str, card_ids))}]:{weight_bits};")
    digest = hashlib.sha256("".join(payload).encode("ascii")).hexdigest()
    return f"sha256:{digest}"


def _validate_supplied_ranges(
    manifest: dict[str, Any], ranges_text: tuple[str, str] | list[str]
) -> list[list[dict[str, Any]]]:
    if not isinstance(ranges_text, (tuple, list)) or len(ranges_text) != 2:
        raise ValueError("two explicit weighted ranges are required")
    ranges = [parse_weighted_range(value, f"range{seat}")
              for seat, value in enumerate(ranges_text)]
    declared = [manifest["ranges"][seat]["hash"] for seat in (0, 1)]
    supplied = [_weighted_range_hash(value, f"range{seat}")
                for seat, value in enumerate(ranges_text)]
    if supplied != declared:
        raise ValueError("supplied weighted ranges differ from manifest range hashes")
    board = manifest["board"].split(",")
    if any(set(combo["cards"]) & set(board) for seat in ranges for combo in seat):
        raise ValueError("weighted range contains a board card")
    return ranges


def _validate_profile_context(manifest: dict[str, Any], profile: dict[str, Any]) -> None:
    """Validate exported decisions against the native tree, even when rehashed."""
    if profile.get("tree_hash") != manifest.get("tree_hash"):
        raise ValueError("profile and manifest tree hashes differ")
    if profile.get("range_hashes") != [entry["hash"] for entry in manifest["ranges"]]:
        raise ValueError("profile and manifest range hashes differ")
    nodes = manifest["nodes"]
    if len({node["id"] for node in nodes}) != len(nodes):
        raise ValueError("manifest contains duplicate nodes")
    decisions = {node["id"]: node for node in nodes if not node["terminal"]}
    # The profile validator normally consumes the validated native manifest
    # adapter. These fields are the subset needed for decision validation.
    adapted = {"hash": manifest["tree_hash"], "ranges": manifest["ranges"],
               "decisions": len(decisions), "decision_nodes": decisions}
    validate_profile_payload(profile, adapted, {"board": manifest["board"].replace(",", "")})


def _opponent_path_reach(
    decisions_by_path: dict[str, dict[str, Any]], node_path: str, actor_seat: int, hand: str
) -> float:
    """Probability of the opponent's own actions on a public history for one combo."""
    reach = 1.0
    parent_path = "r"
    for action_id in node_path.split("/")[1:]:
        parent = decisions_by_path[parent_path]
        if parent["player"] == actor_seat:
            parent_combo = next(row for row in parent["combos"] if row["hand"] == hand)
            reach *= float(parent_combo["action_probabilities"][action_id])
        parent_path += "/" + action_id
    return reach


def evaluate_profile_root(
    manifest: dict[str, Any], profile: dict[str, Any], ranges_text: tuple[str, str] | list[str]
) -> list[float]:
    """Independent exact two-hand traversal of the declared frozen profile."""
    _validate_profile_context(manifest, profile)
    ranges = _validate_supplied_ranges(manifest, ranges_text)
    if profile.get("range_hashes") != [
        manifest["ranges"][seat]["hash"] for seat in (0, 1)
    ]:
        raise ValueError("profile and manifest range hashes differ")
    for seat in (0, 1):
        if len(ranges[seat]) != int(manifest["ranges"][seat]["declared_combos"]):
            raise ValueError("range combo count differs from manifest")
        if abs(sum(x["weight"] for x in ranges[seat]) -
               float(manifest["ranges"][seat]["declared_weight_sum"])) > 1e-12:
            raise ValueError("range weight sum differs from manifest")
    policy = {row["node"]: row for row in profile["decisions"]}
    nodes = {node["id"]: node for node in manifest["nodes"]}
    board_text = manifest["board"]
    board = (board_text.split(",") if isinstance(board_text, str) and "," in board_text else
             [board_text[offset:offset + 2] for offset in range(0, len(board_text), 2)]
             if isinstance(board_text, str) else list(board_text))
    ranks = [[omaha_best_value(combo["cards"], board) for combo in player_range]
             for player_range in ranges]
    @cache
    def value(node_id: int, c0: int, c1: int) -> tuple[float, float]:
        node = nodes[node_id]
        if node.get("terminal"):
            if node["terminal_kind"] == "fold":
                return tuple(map(float, node["payoff"]))
            pot = float(node["pot"]) - float(node.get("rake", 0.0))
            invested = list(map(float, node["invested"]))
            if ranks[0][c0] > ranks[1][c1]:
                return pot - invested[0], -invested[1]
            if ranks[0][c0] < ranks[1][c1]:
                return -invested[0], pot - invested[1]
            return pot * .5 - invested[0], pot * .5 - invested[1]
        strategy = policy[node_id]
        combo = c0 if node["player"] == 0 else c1
        ev = [0.0, 0.0]
        for action_index, action in enumerate(node["actions"]):
            p = float(strategy["probabilities"][action_index][combo])
            child = value(int(action["child"]), c0, c1)
            ev[0] += p * child[0]
            ev[1] += p * child[1]
        return ev[0], ev[1]
    joint_mass = 0.0
    totals = [0.0, 0.0]
    for c0, hand0 in enumerate(ranges[0]):
        for c1, hand1 in enumerate(ranges[1]):
            if hand0["mask"] & hand1["mask"]:
                continue
            mass = float(hand0["weight"]) * float(hand1["weight"])
            joint_mass += mass
            pair = value(0, c0, c1)
            totals[0] += mass * pair[0]
            totals[1] += mass * pair[1]
    if joint_mass <= 0.0:
        raise ValueError("ranges have no compatible private-card pairs")
    return [value / joint_mass for value in totals]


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
    _validate_profile_context(manifest, profile)
    ranges = _validate_supplied_ranges(manifest, ranges_text)
    if profile.get("range_hashes") != [
        manifest["ranges"][seat]["hash"] for seat in (0, 1)
    ]:
        raise ValueError("profile and manifest range hashes differ")
    for seat in (0, 1):
        if len(ranges[seat]) != int(manifest["ranges"][seat]["declared_combos"]):
            raise ValueError("range combo count differs from manifest")
        if abs(sum(x["weight"] for x in ranges[seat]) -
               float(manifest["ranges"][seat]["declared_weight_sum"])) > 1e-12:
            raise ValueError("range weight sum differs from manifest")
    if not 0 <= hero_combo_index < len(ranges[hero_seat]):
        raise ValueError("hero combo index is out of range")
    if any(len(ranges[seat]) != int(profile["combo_width"]) for seat in (0, 1)):
        raise ValueError("weighted range ordering/width differs from frozen profile combo width")
    decisions = {item["node"]: item for item in profile["decisions"]}
    by_path = {item["path"]: item for item in profile["decisions"]}
    node = decisions.get(node_id)
    if node is None or node["player"] == hero_seat:
        raise ValueError("node must be an opponent decision for the selected hero seat")
    opponent_seat = 1 - hero_seat
    opponent_hand = ranges[hero_seat][hero_combo_index]
    path_actions = node["path"].split("/")[1:]
    hero_reach = 1.0
    hero_parent_path = "r"
    for action_id in path_actions:
        parent = by_path[hero_parent_path]
        if parent["player"] == hero_seat:
            parent_action = parent["action_ids"].index(action_id)
            hero_reach *= float(parent["probabilities"][parent_action][hero_combo_index])
        hero_parent_path += "/" + action_id
    if hero_reach <= 0.0:
        return {"status": "UNSUPPORTED_ZERO_HERO_REACH", "hero_reach": hero_reach,
                "action_ids": node["action_ids"], "probabilities": None,
                "compatible_opponent_combos": [], "compatible_mass": 0.0,
                "action_conditioned_continuation": None,
                "actor_combo_continuation_ev": None}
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
        compatible.append({"combo_index": combo_index, "hand": list(hand["cards"]),
                           "range_weight": float(hand["weight"]), "reach": reach,
                           "mass": float(hand["weight"]) * reach})
    mass = math.fsum(item["mass"] for item in compatible)
    if mass <= 0.0:
        return {"status": "UNSUPPORTED_ZERO_MASS", "action_ids": node["action_ids"],
                "probabilities": None, "compatible_opponent_combos": compatible,
                "compatible_mass": mass,
                "action_conditioned_continuation": None,
                "actor_combo_continuation_ev": None}
    action_mass = [
        math.fsum(item["mass"] * float(node["probabilities"][action][item["combo_index"]])
            for item in compatible) / mass
        for action in range(len(node["action_ids"]))
    ]
    tree_nodes = {item["id"]: item for item in manifest["nodes"]}
    policy_by_node = {item["node"]: item for item in profile["decisions"]}
    board_text = manifest["board"]
    board = (board_text.split(",") if isinstance(board_text, str) and "," in board_text else
             [board_text[offset:offset + 2] for offset in range(0, len(board_text), 2)]
             if isinstance(board_text, str) else list(board_text))
    hand_ranks = [[omaha_best_value(combo["cards"], board) for combo in seat_range]
                  for seat_range in ranges]
    def terminal(node: dict[str, Any], c0: int, c1: int) -> tuple[float, float, float, float, float, float]:
        if node["terminal_kind"] == "fold":
            return (float(node["payoff"][0]), float(node["payoff"][1]), 0.0, 0.0, 0.0, 0.0)
        r0, r1 = hand_ranks[0][c0], hand_ranks[1][c1]
        pot = float(node["pot"]) - float(node.get("rake", 0.0))
        i0, i1 = map(float, node["invested"])
        if r0 > r1:
            return (pot - i0, -i1, 1.0, 1.0, 0.0, 0.0)
        if r0 < r1:
            return (-i0, pot - i1, 1.0, 0.0, 1.0, 0.0)
        return (pot * 0.5 - i0, pot * 0.5 - i1, 1.0, 0.0, 0.0, 1.0)

    def pair_value(current_id: int, c0: int, c1: int,
                   force: tuple[int, int] | None = None) -> tuple[float, float, float, float, float, float]:
        current = tree_nodes[current_id]
        if current.get("terminal"):
            return terminal(current, c0, c1)
        policy = policy_by_node[int(current_id)]
        acting = int(current["player"])
        combo = c0 if acting == 0 else c1
        actions = current["actions"]
        values = [0.0] * 6
        for action_index, action in enumerate(actions):
            if force is not None and current_id == force[0]:
                probability = 1.0 if action_index == force[1] else 0.0
            else:
                probability = float(policy["probabilities"][action_index][combo])
            if probability == 0.0:
                continue
            child = pair_value(int(action["child"]), c0, c1, force)
            values = [total + probability * component for total, component in zip(values, child)]
        return tuple(values)  # type: ignore[return-value]

    action_values: list[dict[str, Any]] = []
    for action_index, action_id in enumerate(node["action_ids"]):
        total_mass = 0.0
        totals = [0.0] * 6
        pair_values = []
        for combo_index, hand in enumerate(ranges[opponent_seat]):
            if opponent_hand["mask"] & hand["mask"]:
                continue
            path_reach = 1.0
            parent_path = "r"
            for path_action in path_actions:
                parent = by_path[parent_path]
                if parent["player"] == opponent_seat:
                    parent_action = parent["action_ids"].index(path_action)
                    path_reach *= float(parent["probabilities"][parent_action][combo_index])
                parent_path += "/" + path_action
            weight = float(hand["weight"]) * path_reach
            c0, c1 = ((combo_index, hero_combo_index) if opponent_seat == 0
                      else (hero_combo_index, combo_index))
            continuation = pair_value(node_id, c0, c1, (node_id, action_index))
            total_mass += weight
            totals = [total + weight * component for total, component in zip(totals, continuation)]
            pair_values.append({"opponent_combo_index": combo_index,
                                "opponent_hand": hand["label"], "weight": weight,
                                "utility_chips": continuation[opponent_seat],
                                "showdown_probability": continuation[2],
                                "win_probability": continuation[3 + opponent_seat],
                                "tie_probability": continuation[5]})
        action_values.append({"action_id": action_id,
                              "continuation_ev_chips": totals[opponent_seat] / total_mass,
                              "showdown_probability": totals[2] / total_mass,
                              "showdown_win_probability": (
                                  (totals[3] if opponent_seat == 0 else
                                   totals[3 + opponent_seat]) / totals[2]
                                  if totals[2] else None
                              ),
                              "showdown_tie_probability": totals[5] / totals[2] if totals[2] else None,
                              "compatible_pairs": pair_values})
    actor_combo_values = []
    for actor_combo, actor_hand in enumerate(ranges[opponent_seat]):
        compatible_hero = []
        for hero_index, hero_hand in enumerate(ranges[hero_seat]):
            if actor_hand["mask"] & hero_hand["mask"]:
                continue
            reach = 1.0
            parent_path = "r"
            for path_action in path_actions:
                parent = by_path[parent_path]
                if parent["player"] == hero_seat:
                    parent_action = parent["action_ids"].index(path_action)
                    reach *= float(parent["probabilities"][parent_action][hero_index])
                parent_path += "/" + path_action
            compatible_hero.append((hero_index, float(hero_hand["weight"]) * reach))
        combo_mass = math.fsum(weight for _, weight in compatible_hero)
        values = []
        for action_index in range(len(node["action_ids"])):
            total = 0.0
            for hero_index, weight in compatible_hero:
                c0, c1 = ((actor_combo, hero_index) if opponent_seat == 0
                          else (hero_index, actor_combo))
                total += weight * pair_value(node_id, c0, c1, (node_id, action_index))[opponent_seat]
            values.append(total / combo_mass if combo_mass > 0 else None)
        actor_combo_values.append({"combo_index": actor_combo, "hand": actor_hand["label"],
                                   "compatible_mass": combo_mass,
                                   "conditional_action_ev": values})
    result = {"status": "SUPPORTED", "action_ids": node["action_ids"],
            "hero_reach": hero_reach,
            "probabilities": action_mass, "compatible_opponent_combos": compatible,
            "compatible_mass": mass, "action_conditioned_continuation": action_values,
            "actor_combo_continuation_ev": actor_combo_values}
    return result


def _validate(bundle: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    profile, rows = bundle.get("profile"), bundle.get("rows")
    if not isinstance(profile, dict) or not isinstance(rows, dict):
        raise TypeError("profile and row report are required")
    _validate_profile_context(bundle["manifest"], profile)
    if bundle.get("profile_id") != rows.get("profile_id") or not bundle.get("profile_id"):
        raise ValueError("bundle and rows have different profile IDs")
    source = rows.get("source_profile", {})
    certificate = source.get("certificate", {})
    for label, evidence in (("source profile", source), ("certificate", certificate)):
        if evidence.get("strategy_hash") != profile.get("strategy_hash"):
            raise ValueError(f"{label} and profile strategy hashes differ")
    if certificate.get("tree_hash") != profile.get("tree_hash"):
        raise ValueError("certificate and profile tree hashes differ")
    if certificate.get("range_hashes") != profile.get("range_hashes"):
        raise ValueError("certificate and profile range hashes differ")
    if profile.get("tree_hash") != rows.get("tree", {}).get("hash"):
        raise ValueError("profile and rows have different tree hashes")
    if profile.get("range_hashes") != [x.get("hash") for x in rows.get("ranges", [])]:
        raise ValueError("profile and rows have different ordered range hashes")
    row_board = rows.get("board", "")
    if sorted(profile.get("board", [])) != sorted(
        [row_board[offset:offset + 2] for offset in range(0, len(row_board), 2)]
    ):
        raise ValueError("profile and rows have different boards")
    ranges_text = bundle.get("weighted_ranges")
    if not isinstance(ranges_text, list) or len(ranges_text) != 2:
        raise ValueError("two explicit weighted ranges are required")
    parsed_ranges = [parse_weighted_range(value, f"range{seat}")
                     for seat, value in enumerate(ranges_text)]
    if [_weighted_range_hash(value, f"range{seat}")
            for seat, value in enumerate(ranges_text)] != [
                item.get("hash") for item in rows.get("ranges", [])
            ]:
        raise ValueError("supplied weighted ranges differ from row range hashes")
    policies = {node["node"]: node for node in profile["decisions"]}
    row_nodes = rows.get("nodes", [])
    if len({node["node"] for node in row_nodes}) != len(row_nodes) or {
        node["node"] for node in row_nodes
    } != set(policies):
        raise ValueError("policy and row node coverage differs")
    for node in row_nodes:
        policy = policies[node["node"]]
        if (node["path"], node["player"], node["action_ids"]) != (
            policy["path"], policy["player"], policy["action_ids"]
        ):
            raise ValueError(f"node {node['node']} policy/row semantics differ")
        combos = parsed_ranges[node["player"]]
        if [row["hand"] for row in node["rows"]] != [combo["label"] for combo in combos]:
            raise ValueError(f"node {node['node']} combo ordering differs from canonical range ordering")
        for index, (row, combo) in enumerate(zip(node["rows"], combos, strict=True)):
            if row["hand_mask"] != combo["mask"]:
                raise ValueError(f"node {node['node']} hand mask differs from range")
            reach = float(row["reach_weight"])
            if not math.isfinite(reach) or reach < 0:
                raise ValueError(f"node {node['node']} reach audit has invalid weight")
            evs = row["conditional_action_ev"]
            if len(evs) != len(policy["action_ids"]) or not all(
                math.isfinite(float(value)) for value in evs
            ):
                raise ValueError(f"node {node['node']} conditional EV audit has invalid values")
            probabilities = row["action_probabilities"]
            expected = [vector[index] for vector in policy["probabilities"]]
            if len(probabilities) != len(expected) or not all(
                math.isclose(float(actual), float(want), rel_tol=0.0, abs_tol=1e-12)
                for actual, want in zip(probabilities, expected, strict=True)
            ):
                raise ValueError(f"node {node['node']} row probabilities differ from policy")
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
    by_path = {item["path"]: item for item in decisions}
    pair_rows = []
    # Condition the acting player's exported per-combo action vectors on each
    # compatible hero hand from the other seat. Exported reach_weight is the
    # actor-side combo weight after the public history and is the mass used by
    # the row exporter for this decision node.
    conditioned: list[dict[str, Any]] = []
    range_weights = {
        seat: {combo["label"]: combo["weight"]
               for combo in parse_weighted_range(text, f"range{seat}")}
        for seat, text in enumerate(bundle["weighted_ranges"])
    }
    if set(range_weights) != {0, 1}:
        raise ValueError("both explicit weighted ranges are required")
    for node in decisions:
        hero_seat = node["player"]
        opponent_seat = 1 - hero_seat
        opponent_node = next(item for item in decisions if item["player"] == opponent_seat)
        node_combos_by_hand = {combo["hand"]: combo for combo in node["combos"]}
        path_actions = node["path"].split("/")[1:]
        by_path = {item["path"]: item for item in decisions}
        for hero in opponent_node["combos"]:
            compatible = [node_combos_by_hand[actor["hand"]] for actor in node["combos"]
                          if not (int(hero["hand_mask"]) & int(actor["hand_mask"]))]
            mass_by_hand = {
                actor["hand"]: range_weights[hero_seat][actor["hand"]] *
                _opponent_path_reach(by_path, node["path"], hero_seat, actor["hand"])
                for actor in compatible
            }
            mass = math.fsum(mass_by_hand.values())
            action_mass = {
                action: math.fsum(mass_by_hand[actor["hand"]] *
                            float(actor["action_probabilities"][action]) for actor in compatible) / mass
                for index, action in enumerate(node["action_ids"])
            } if mass > 0 else None
            hero_reach = _opponent_path_reach(by_path, node["path"], opponent_seat, hero["hand"])
            if hero_reach <= 0.0:
                action_mass = None
            pair_rows.append({
                "node": node["node"], "hero_hand": hero["hand"],
                "compatible_opponent_count": len(compatible),
                "compatible_opponent_hands": [actor["hand"] for actor in compatible],
                "compatible_mass": mass,
                "opponent_path_reach_by_hand": mass_by_hand,
                "compatible_mass_status": (
                    "UNSUPPORTED_ZERO_HERO_REACH" if hero_reach <= 0.0 else
                    "SUPPORTED" if mass > 0 else "UNSUPPORTED_ZERO_MASS"
                ),
                "opponent_action_mass": action_mass,
            })
    range_rows = {seat: rows for seat, rows in range_weights.items()}
    masks_by_seat = {seat: {row["hand"]: int(row["hand_mask"])
                            for row in rows_by_node[next(n["node"] for n in decisions
                                                         if n["player"] == seat)]["rows"]}
                      for seat in (0, 1)}
    joint_mass = math.fsum(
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
            path_actions = node["path"].split("/")[1:]
            reach_by_hand = {
                row["hand"]: _opponent_path_reach(by_path, node["path"], acting_seat, row["hand"])
                for row in compatible
            }
            mass_by_hand = {row["hand"]: weights[row["hand"]] * reach_by_hand[row["hand"]]
                            for row in compatible}
            mass = math.fsum(mass_by_hand.values())
            hero_reach = _opponent_path_reach(by_path, node["path"], hero_seat, hero["hand"])
            if hero_reach <= 0.0:
                conditioned.append({"node": node["node"], "hero_hand": hero["hand"],
                                    "compatible_count": len(compatible), "compatible_mass": mass,
                                    "status": "UNSUPPORTED_ZERO_HERO_REACH", "action_mass": None})
                continue
            if mass <= 0.0:
                conditioned.append({"node": node["node"], "hero_hand": hero["hand"],
                                    "compatible_count": len(compatible), "compatible_mass": mass,
                                    "action_mass": None})
                continue
            action_mass = {
                action: math.fsum(mass_by_hand[row["hand"]] * float(row["action_probabilities"][i])
                            for row in compatible) / mass
                for i, action in enumerate(node["action_ids"])
            }
            action_conditioned_ranges = {
                action: [
                    {"hand": row["hand"],
                     "range_weight": weights[row["hand"]],
                     "opponent_path_reach": reach_by_hand[row["hand"]],
                     "action_probability": float(row["action_probabilities"][i]),
                     "unnormalized_action_mass": mass_by_hand[row["hand"]] *
                         float(row["action_probabilities"][i])}
                    for row in compatible
                ]
                for i, action in enumerate(node["action_ids"])
            }
            conditioned.append({"node": node["node"], "acting_seat": acting_seat,
                                "hero_hand": hero["hand"], "compatible_count": len(compatible),
                                "compatible_mass": mass, "opponent_path_reach_by_hand": reach_by_hand,
                                "action_mass": action_mass,
                                "action_conditioned_opponent_ranges": action_conditioned_ranges})
    pairwise_audit = []
    for node in decisions:
        # Actor EVs do not depend on the hero combo, so any reachable one serves.
        hero_count = len(rows_by_node[node["node"]]["rows"])
        for hero_index in range(hero_count):
            result = conditional_opponent_actions(
                bundle["manifest"], profile, bundle["weighted_ranges"],
                1 - node["player"], node["node"], hero_index,
            )
            if result["status"] == "SUPPORTED":
                break
        else:
            raise ValueError(f"node {node['node']} has no reachable hero combo to audit")
        for actor_combo in result["actor_combo_continuation_ev"]:
            exported = rows_by_node[node["node"]]["rows"][actor_combo["combo_index"]]["conditional_action_ev"]
            delta = max(abs(float(a) - float(b)) for a, b in
                        zip(actor_combo["conditional_action_ev"], exported, strict=True))
            pairwise_audit.append({"node": node["node"], "hand": actor_combo["hand"],
                                   "exact_pairwise_action_ev": actor_combo["conditional_action_ev"],
                                   "exported_conditional_action_ev": exported,
                                   "absolute_delta": delta})
            combo = next(item for item in node["combos"] if item["hand"] == actor_combo["hand"])
            combo["conditional_action_ev_pairwise"] = actor_combo["conditional_action_ev"]
    reach_delta = max(item["absolute_delta"] for item in reach_audit)
    if not reach_delta <= REACH_TOLERANCE:
        raise ValueError(f"reach audit disagrees with the exported rows by {reach_delta!r}")
    ev_delta = max(item["absolute_delta"] for item in pairwise_audit)
    if not ev_delta <= EV_TOLERANCE_CHIPS:
        raise ValueError(f"conditional EV audit disagrees with the exported rows by {ev_delta!r}")
    hero_names = {"5c5d4h2c", "QcQdJdJh", "AcAhKcKh", "9h9d7s7h"}
    exact_contexts = []
    for node_id in (30, 45):
        for hero_index, hero in enumerate(hero_by_seat[1]):
            if hero["hand"] not in hero_names:
                continue
            exact_contexts.append(conditional_opponent_actions(
                bundle["manifest"], profile, bundle["weighted_ranges"], 1, node_id, hero_index
            ))
    gap = row_profile["source_profile"]["certificate"]["nashconv_chips"]
    return {
        "schema": SCHEMA,
        "reference_policy_status": (
            f"the frozen solver profile has certified NashConv {gap:.4f} chips: "
            "it is not an equilibrium"),
        "profile_id": row_profile["profile_id"],
        "tree_hash": profile["tree_hash"],
        "strategy_hash": profile["strategy_hash"],
        "combo_order_binding": "each decision-row hand order equals the canonical mask-sorted weighted range",
        "decision_count": len(decisions),
        "combo_reach_row_count": sum(len(item["combos"]) for item in decisions),
        "decisions": decisions,
        "blocker_contexts": pair_rows,
        "hero_conditioned_opponent_actions": conditioned,
        "exact_pairwise_node_30_45": exact_contexts,
        "joint_mass": joint_mass,
        "reach_audit": reach_audit,
        "reach_audit_max_abs_delta": reach_delta,
        "pairwise_ev_audit": pairwise_audit,
        "pairwise_ev_audit_max_abs_delta": ev_delta,
        "independent_profile_root_value_chips": evaluate_profile_root(
            bundle["manifest"], profile, bundle["weighted_ranges"]
        ),
        "campaign_status": "PARTIAL: one frozen solver profile reconstructed; blocker policy arms/held-out models not generated",
        "unsupported_fields": {
            "held_out_opponent_models": "only the frozen target solver policy is present",
            "blocker_candidate_policy_arms": "blocker-blind, nuts-only, and full conditional policies are not persisted",
            "per_pair_ev_artifact": "all pairwise EVs are reconstructed at runtime and validated; no native solver per-pair EV export exists",
        },
        "reach_values_status": "SUPPORTED: all 80 combo-node reach values reconstructed from explicit ranges and policy paths; maximum absolute delta versus export is reported in reach_audit_max_abs_delta",
    }


def main() -> None:
    root = Path(__file__).resolve().parent
    bundle = json.loads((root / "fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    print(json.dumps(reconstruct(bundle), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
