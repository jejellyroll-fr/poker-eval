"""Evaluate one-seat PLO4 policy swaps against a frozen target opponent."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import solver_profile_rows as rows_export
from decision_signature_mapping import resolve_node_mapping
from solver_profile_transfer import TransferError, build_source_candidate
from solver_profiles import (
    SolverProfileError,
    _require,
    _run_json,
    canonical_profile_hash,
    validate_certificate,
)


def _row_profile_tree_hash(profile: dict[str, Any]) -> str | None:
    tree = profile.get("tree")
    return tree.get("hash") if isinstance(tree, dict) else None


def _board_cards(value: Any) -> list[str]:
    if isinstance(value, list):
        cards = [str(card) for card in value]
    elif isinstance(value, str):
        normalized = value.replace(",", "").replace(" ", "")
        cards = [normalized[index:index + 2] for index in range(0, len(normalized), 2)]
    else:
        raise SolverProfileError("board must be a card string or list")
    _require(len(cards) == 5 and len(set(cards)) == 5,
             "board must contain five distinct cards")
    return sorted(cards)


def validate_target_row_profile_context(
    target_profile: dict[str, Any],
    target_rows_profile: dict[str, Any],
    manifest: dict[str, Any],
    *,
    expected_profile_id: str,
) -> None:
    """Bind target exported rows to the actual tree/policy/range context."""
    _require(target_rows_profile.get("profile_id") == expected_profile_id,
             "target row profile ID differs from requested profile")
    tree_hash = manifest.get("tree_hash")
    _require(isinstance(tree_hash, str) and
             target_profile.get("tree_hash") == tree_hash and
             _row_profile_tree_hash(target_rows_profile) == tree_hash,
             "target rows, policy, and manifest tree hashes differ")
    expected_board = _board_cards(manifest.get("board"))
    _require(_board_cards(target_profile.get("board")) == expected_board and
             _board_cards(target_rows_profile.get("board")) == expected_board,
             "target rows, policy, and manifest boards differ")
    manifest_ranges = [entry.get("hash") for entry in manifest.get("ranges", [])]
    row_ranges = [entry.get("hash") for entry in target_rows_profile.get("ranges", [])]
    _require(len(manifest_ranges) == 2 and
             target_profile.get("range_hashes") == manifest_ranges == row_ranges,
             "target rows, policy, and manifest ordered ranges differ")
    width = target_profile.get("combo_width")
    _require(isinstance(width, int) and width > 0,
             "target policy combo width is invalid")
    decisions = {int(row["node"]): row for row in target_profile.get("decisions", [])}
    exported = {int(node["node"]): node for node in target_rows_profile.get("nodes", [])}
    _require(bool(decisions) and set(decisions) == set(exported),
             "target rows do not cover the policy decision nodes")
    for node_id, decision in decisions.items():
        node = exported[node_id]
        _require(node.get("player") == decision.get("player") and
                 node.get("path") == decision.get("path") and
                 node.get("action_ids") == decision.get("action_ids"),
                 f"target row decision context differs at node {node_id}")
        rows = node.get("rows")
        _require(isinstance(rows, list) and len(rows) == width and
                 len({row.get("hand") for row in rows}) == width and
                 len({row.get("hand_mask") for row in rows}) == width,
                 f"target row combo identities are incomplete or duplicated at node {node_id}")


def _candidate_actions_by_category(
    node: dict[str, Any],
) -> dict[int, int]:
    """Use the shared solver-row candidate generator and its tie breaker."""
    digest = str(node.get("decision_context_hash", "")).removeprefix("sha256:")
    try:
        candidate = build_source_candidate(node, digest)
    except TransferError as error:
        raise SolverProfileError(str(error)) from error
    chosen: dict[int, int] = {}
    category_mass: dict[int, float] = {}
    for row in node.get("rows", []):
        category = int(row["made_category"])
        category_mass[category] = category_mass.get(category, 0.0) + float(row["reach_weight"])
    _require(all(mass > 0.0 for mass in category_mass.values()),
             "candidate categories require positive reach-weighted EV support")
    for rule in candidate["rules"]:
        scores = rule["action_scores"]
        chosen[int(rule["threshold"])] = max(
            candidate["legal_actions"], key=lambda action: (scores[str(action)], -action)
        )
    return chosen


def _publish_immutable(path: Path, payload: bytes) -> None:
    """Publish a complete file atomically, accepting identical reruns only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        _require(path.read_bytes() == payload,
                 f"refusing to replace existing artifact with different content: {path.name}")
        return
    fd, staged_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".stage",
                                       dir=path.parent)
    staged = Path(staged_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(staged, path)
        except FileExistsError:
            _require(path.read_bytes() == payload,
                     f"refusing to replace concurrently published artifact: {path.name}")
    finally:
        staged.unlink(missing_ok=True)


def compose_one_seat_policy(
    target_profile: dict[str, Any],
    candidate_profile: dict[str, Any],
    target_seat: int,
) -> dict[str, Any]:
    """Use candidate rows only for `target_seat`, freezing the other seat."""
    _require(target_seat in (0, 1), "target seat must be 0 or 1")
    for field in ("tree_hash", "range_hashes", "board", "combo_width"):
        _require(target_profile.get(field) == candidate_profile.get(field),
                 f"candidate {field} differs from target profile")
    target_rows = {int(row["node"]): row for row in target_profile["decisions"]}
    candidate_rows = {int(row["node"]): row for row in candidate_profile["decisions"]}
    _require(len(target_rows) == len(target_profile["decisions"]) and
             len(candidate_rows) == len(candidate_profile["decisions"]),
             "duplicate decision nodes")
    _require(set(target_rows) == set(candidate_rows),
             "candidate decision node coverage differs from target profile")
    composed = json.loads(json.dumps(target_profile))
    for row in composed["decisions"]:
        node_id = int(row["node"])
        candidate = candidate_rows[node_id]
        _require(row["player"] == candidate["player"] and
                 row["path"] == candidate["path"] and
                 row["action_ids"] == candidate["action_ids"],
                 f"candidate decision semantics differ at node {node_id}")
        width = int(target_profile["combo_width"])
        for owner, policy_row in (("target", row), ("candidate", candidate)):
            matrix = policy_row["probabilities"]
            _require(isinstance(matrix, list) and
                     len(matrix) == len(policy_row["action_ids"]),
                     f"{owner} action matrix has wrong action count at node {node_id}")
            _require(all(isinstance(vector, list) and len(vector) == width
                         for vector in matrix),
                     f"{owner} action matrix has wrong combo width at node {node_id}")
            for combo in range(width):
                values = [float(vector[combo]) for vector in matrix]
                _require(all(math.isfinite(value) and 0.0 <= value <= 1.0
                             for value in values) and
                         abs(sum(values) - 1.0) <= 1e-9,
                         f"{owner} probabilities are invalid at node {node_id} combo {combo}")
        if int(row["player"]) == target_seat:
            row["probabilities"] = candidate["probabilities"]
    composed["averaging"] = "declared"
    composed["strategy_hash"] = canonical_profile_hash(composed)
    return composed


def exhaustive_pair_policy_values(
    manifest: dict[str, Any],
    profile: dict[str, Any],
    ranges_text: tuple[str, str],
) -> tuple[float, float]:
    """Directly enumerate compatible private-hand pairs and policy paths."""
    nodes = {int(node["id"]): node for node in manifest["nodes"]}
    policy = {int(row["node"]): row["probabilities"]
              for row in profile["decisions"]}
    ranges = [rows_export.parse_weighted_range(ranges_text[seat], f"range{seat}")
              for seat in (0, 1)]
    board_text = manifest["board"].replace(",", "")
    board = [board_text[index:index + 2] for index in range(0, len(board_text), 2)]
    ranks = [[rows_export.omaha_best_value(combo["cards"], board)
              for combo in ranges[seat]] for seat in (0, 1)]
    joint_mass = sum(
        ranges[0][i]["weight"] * ranges[1][j]["weight"]
        for i in range(len(ranges[0])) for j in range(len(ranges[1]))
        if ranges[0][i]["mask"] & ranges[1][j]["mask"] == 0
    )
    _require(joint_mass > 0.0, "fixed-opponent ranges have zero compatible mass")

    def path_value(node_id: int, combo0: int, combo1: int, hero: int) -> float:
        node = nodes[node_id]
        if node.get("terminal") is True:
            if node.get("terminal_kind") == "fold":
                return float(node["payoff"][hero])
            hero_rank, opponent_rank = ranks[hero][combo0 if hero == 0 else combo1], ranks[1-hero][combo1 if hero == 0 else combo0]
            pot = float(node["pot"]) - float(node.get("rake", 0.0))
            invested = float(node["invested"][hero])
            if hero_rank > opponent_rank:
                return pot - invested
            if hero_rank < opponent_rank:
                return -invested
            return pot * 0.5 - invested
        actor = int(node["player"])
        combo = combo0 if actor == 0 else combo1
        matrix = policy[node_id]
        return sum(float(matrix[action][combo]) *
                   path_value(int(edge["child"]), combo0, combo1, hero)
                   for action, edge in enumerate(node["actions"]))

    totals = [0.0, 0.0]
    for combo0, hand0 in enumerate(ranges[0]):
        for combo1, hand1 in enumerate(ranges[1]):
            if hand0["mask"] & hand1["mask"]:
                continue
            mass = float(hand0["weight"]) * float(hand1["weight"]) / joint_mass
            for hero in (0, 1):
                totals[hero] += mass * path_value(0, combo0, combo1, hero)
    return totals[0], totals[1]


def exhaustive_pair_best_response_details(
    manifest: dict[str, Any],
    profile: dict[str, Any],
    ranges_text: tuple[str, str],
) -> tuple[tuple[float, float], dict[int, dict[int, list[int]]]]:
    """Independent exact best responses under the information-set constraint.

    An action may depend on the acting player's private combo and public
    history, but never on the opponent's hidden combo. Opponent reach weights
    therefore aggregate compatible opponent hands before each hero choice.
    """
    nodes = {int(node["id"]): node for node in manifest["nodes"]}
    policy = {int(row["node"]): row["probabilities"]
              for row in profile["decisions"]}
    ranges = [rows_export.parse_weighted_range(ranges_text[seat], f"range{seat}")
              for seat in (0, 1)]
    board_text = manifest["board"].replace(",", "")
    board = [board_text[index:index + 2] for index in range(0, len(board_text), 2)]
    ranks = [[rows_export.omaha_best_value(combo["cards"], board)
              for combo in ranges[seat]] for seat in (0, 1)]
    joint_mass = sum(
        ranges[0][i]["weight"] * ranges[1][j]["weight"]
        for i in range(len(ranges[0])) for j in range(len(ranges[1]))
        if ranges[0][i]["mask"] & ranges[1][j]["mask"] == 0
    )
    _require(joint_mass > 0.0, "best-response ranges have zero compatible mass")

    order: list[int] = []
    seen: set[int] = set()

    def postorder(node_id: int) -> None:
        if node_id in seen:
            return
        seen.add(node_id)
        node = nodes[node_id]
        for edge in node.get("actions", []):
            postorder(int(edge["child"]))
        order.append(node_id)

    postorder(0)
    totals: list[float] = []
    response_actions: dict[int, dict[int, list[int]]] = {}
    for hero in (0, 1):
        opponent = 1 - hero
        hero_actions: dict[int, list[int]] = {}
        opponent_reach = {node_id: [0.0] * len(ranges[opponent]) for node_id in nodes}
        opponent_reach[0] = [1.0] * len(ranges[opponent])
        for node_id in reversed(order):
            node = nodes[node_id]
            if node.get("terminal") is True:
                continue
            actor = int(node["player"])
            for action, edge in enumerate(node["actions"]):
                child = int(edge["child"])
                if actor == opponent:
                    for opponent_combo in range(len(ranges[opponent])):
                        opponent_reach[child][opponent_combo] += (
                            opponent_reach[node_id][opponent_combo] *
                            float(policy[node_id][action][opponent_combo])
                        )
                else:
                    for opponent_combo in range(len(ranges[opponent])):
                        opponent_reach[child][opponent_combo] += opponent_reach[node_id][opponent_combo]

        pair_values: dict[int, list[list[float]]] = {}
        for node_id in order:
            node = nodes[node_id]
            if node.get("terminal") is True:
                values = [[0.0] * len(ranges[1]) for _ in ranges[0]]
                for combo0, hand0 in enumerate(ranges[0]):
                    for combo1, hand1 in enumerate(ranges[1]):
                        if hand0["mask"] & hand1["mask"]:
                            continue
                        if node.get("terminal_kind") == "fold":
                            value = float(node["payoff"][hero])
                        else:
                            hero_combo = combo0 if hero == 0 else combo1
                            opponent_combo = combo1 if hero == 0 else combo0
                            hero_rank = ranks[hero][hero_combo]
                            opponent_rank = ranks[opponent][opponent_combo]
                            pot = float(node["pot"]) - float(node.get("rake", 0.0))
                            invested = float(node["invested"][hero])
                            if hero_rank > opponent_rank:
                                value = pot - invested
                            elif hero_rank < opponent_rank:
                                value = -invested
                            else:
                                value = pot * 0.5 - invested
                        values[combo0][combo1] = value
                pair_values[node_id] = values
                continue
            actor = int(node["player"])
            children = [int(edge["child"]) for edge in node["actions"]]
            values = [[0.0] * len(ranges[1]) for _ in ranges[0]]
            if actor == hero:
                choices = [0] * len(ranges[hero])
                for hero_combo, hero_hand in enumerate(ranges[hero]):
                    best_action = 0
                    best_value = -math.inf
                    for action, child in enumerate(children):
                        action_value = 0.0
                        for opponent_combo, opponent_hand in enumerate(ranges[opponent]):
                            if hero_hand["mask"] & opponent_hand["mask"]:
                                continue
                            pair_indices = ((hero_combo, opponent_combo) if hero == 0
                                            else (opponent_combo, hero_combo))
                            action_value += (
                                float(opponent_hand["weight"]) *
                                opponent_reach[node_id][opponent_combo] *
                                pair_values[child][pair_indices[0]][pair_indices[1]]
                            )
                        if action_value > best_value:
                            best_value, best_action = action_value, action
                    choices[hero_combo] = best_action
                    for opponent_combo, opponent_hand in enumerate(ranges[opponent]):
                        if hero_hand["mask"] & opponent_hand["mask"]:
                            continue
                        pair_indices = ((hero_combo, opponent_combo) if hero == 0
                                        else (opponent_combo, hero_combo))
                        values[pair_indices[0]][pair_indices[1]] = (
                            pair_values[children[best_action]][pair_indices[0]][pair_indices[1]]
                        )
                hero_actions[node_id] = choices
            else:
                for combo0, hand0 in enumerate(ranges[0]):
                    for combo1, hand1 in enumerate(ranges[1]):
                        if hand0["mask"] & hand1["mask"]:
                            continue
                        opponent_combo = combo0 if opponent == 0 else combo1
                        values[combo0][combo1] = sum(
                            float(policy[node_id][action][opponent_combo]) *
                            pair_values[child][combo0][combo1]
                            for action, child in enumerate(children)
                        )
            pair_values[node_id] = values
        total = 0.0
        for combo0, hand0 in enumerate(ranges[0]):
            for combo1, hand1 in enumerate(ranges[1]):
                if hand0["mask"] & hand1["mask"]:
                    continue
                mass = float(hand0["weight"]) * float(hand1["weight"]) / joint_mass
                total += mass * pair_values[0][combo0][combo1]
        totals.append(total)
        response_actions[hero] = hero_actions
    return (totals[0], totals[1]), response_actions


def exhaustive_pair_best_response_values(
    manifest: dict[str, Any],
    profile: dict[str, Any],
    ranges_text: tuple[str, str],
) -> tuple[float, float]:
    """Return exact BR values from the information-set response oracle."""
    values, _ = exhaustive_pair_best_response_details(manifest, profile, ranges_text)
    return values


def build_identity_transfer_policy(
    target_profile: dict[str, Any],
    source_rows_profile: dict[str, Any],
    target_rows_profile: dict[str, Any],
) -> dict[str, Any]:
    """Apply the shared category argmax under canonical identity mapping."""
    transferred, coverage = build_row_argmax_transfer_policy(
        target_profile, source_rows_profile, target_rows_profile,
        mapping_strategy="identity-node-id",
    )
    _require(coverage["mapped_nodes"] == coverage["total_nodes"] and
             not coverage["rejected_nodes"],
             f"identity transfer mapping unsupported: {coverage}")
    return transferred


def build_row_argmax_transfer_policy(
    target_profile: dict[str, Any],
    source_rows_profile: dict[str, Any],
    target_rows_profile: dict[str, Any],
    *,
    mapping_strategy: str,
    certified_mappings: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply the shared category argmax using the canonical node resolver."""
    _require(mapping_strategy in {"identity-node-id", "certified-decision-signature"},
             "unknown mapping strategy")
    source_nodes = {int(node["node"]): node for node in source_rows_profile["nodes"]}
    target_nodes = {int(node["node"]): node for node in target_rows_profile["nodes"]}
    resolution = resolve_node_mapping(
        source_rows_profile, target_rows_profile, strategy=mapping_strategy,
        certified_mappings=certified_mappings,
    )
    resolved_by_target = {int(item["target_node"]): item for item in resolution["resolved"]}
    rejected_by_target = {int(item["target_node"]): item["reason"]
                          for item in resolution["rejected"]}
    mapped_by_signature = {tuple(item["target_action_ids"]): item
                           for item in (certified_mappings or [])}
    transferred = json.loads(json.dumps(target_profile))
    covered_nodes = 0
    covered_combos = 0
    rejected: list[dict[str, Any]] = []
    for profile_row in transferred["decisions"]:
        node_id = int(profile_row["node"])
        target_node = target_nodes.get(node_id)
        pair = resolved_by_target.get(node_id)
        if target_node is None:
            rejected.append({"target_node": node_id, "reason": "target_rows_missing"})
            continue
        if pair is None:
            rejected.append({"target_node": node_id,
                             "reason": rejected_by_target.get(node_id, "source_node_missing")})
            continue
        source_node = source_nodes.get(int(pair["source_node"]))
        mapping = None
        if mapping_strategy == "identity-node-id":
            action_map = {index: index for index in range(len(profile_row["action_ids"]))}
        else:
            mapping = mapped_by_signature.get(tuple(profile_row["action_ids"]))
            action_map = ({int(key): int(value) for key, value in mapping["action_mapping"].items()}
                          if mapping is not None else {})
        if source_node is None:
            rejected.append({"target_node": node_id, "reason": "source_node_missing"})
            continue
        if (int(source_node["node"]) != int(pair["source_node"]) or
                int(source_node["player"]) != int(profile_row["player"]) or
                target_node["action_ids"] != profile_row["action_ids"]):
            rejected.append({"target_node": node_id, "reason": "resolver_pair_mismatch"})
            continue
        categories = sorted({int(row["made_category"]) for row in target_node["rows"]})
        try:
            source_actions = _candidate_actions_by_category(source_node)
        except (SolverProfileError, TypeError, ValueError) as error:
            rejected.append({"target_node": node_id,
                             "reason": "invalid_or_incomplete_source_rows",
                             "detail": str(error)})
            continue
        missing_categories = sorted(set(categories) - set(source_actions))
        if missing_categories:
            rejected.append({"target_node": node_id,
                             "reason": "uncovered_target_category",
                             "categories": missing_categories})
            continue
        action_count = len(source_node["action_ids"])
        target_action_count = len(profile_row["action_ids"])
        if (set(action_map) != set(range(action_count)) or
                set(action_map.values()) != set(range(target_action_count)) or
                action_count != target_action_count):
            rejected.append({"target_node": node_id,
                             "reason": "incomplete_or_illegal_action_mapping"})
            continue
        width = int(transferred["combo_width"])
        matrix = [[0.0] * width for _ in profile_row["action_ids"]]
        for combo, row in enumerate(target_node["rows"]):
            source_action = source_actions[int(row["made_category"])]
            matrix[action_map[source_action]][combo] = 1.0
        profile_row["probabilities"] = matrix
        covered_nodes += 1
        covered_combos += len(target_node["rows"])
    transferred["averaging"] = "declared"
    transferred["strategy_hash"] = canonical_profile_hash(transferred)
    coverage = {
        "mapped_nodes": covered_nodes,
        "total_nodes": len(transferred["decisions"]),
        "covered_combos": covered_combos,
        "rejected_nodes": rejected,
        "resolver_rejected_nodes": resolution["rejected"],
        "resolver_rejection_reasons": resolution["rejection_reasons"],
    }
    return transferred, coverage


def build_target_fit_argmax_policy(
    target_profile: dict[str, Any],
    target_rows_profile: dict[str, Any],
) -> dict[str, Any]:
    """Fit the shared weighted made-category argmax on target rows."""
    target_nodes = {int(node["node"]): node for node in target_rows_profile["nodes"]}
    transferred = json.loads(json.dumps(target_profile))
    for profile_row in transferred["decisions"]:
        node_id = int(profile_row["node"])
        node = target_nodes[node_id]
        _require(node["action_ids"] == profile_row["action_ids"] and
                 int(node["player"]) == int(profile_row["player"]),
                 f"target-fit decision semantics differ at node {node_id}")
        actions_by_category = _candidate_actions_by_category(node)
        width = int(transferred["combo_width"])
        action_count = len(profile_row["action_ids"])
        matrix = [[0.0] * width for _ in range(action_count)]
        for combo, row in enumerate(node["rows"]):
            category = int(row["made_category"])
            _require(category in actions_by_category,
                     f"target-fit category {category} lacks support at node {node_id}")
            matrix[actions_by_category[category]][combo] = 1.0
        profile_row["probabilities"] = matrix
    transferred["averaging"] = "declared"
    transferred["strategy_hash"] = canonical_profile_hash(transferred)
    return transferred


def evaluate_candidate(
    *,
    certify: Path,
    manifest_path: Path,
    target_profile_path: Path,
    candidate_profile_path: Path,
    target_seat: int,
    ranges: tuple[str, str],
    max_iterations: int,
    output_dir: Path,
    label: str,
) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target = json.loads(target_profile_path.read_text(encoding="utf-8"))
    candidate = json.loads(candidate_profile_path.read_text(encoding="utf-8"))
    _require(manifest.get("schema") == "pe-plo4-river-tree/v1",
             "unsupported tree manifest schema")
    manifest_hash = manifest.get("tree_hash")
    expected_ranges = [entry["hash"] for entry in manifest.get("ranges", [])]
    _require(isinstance(manifest_hash, str) and len(expected_ranges) == 2,
             "tree manifest hash or range provenance is missing")
    for role, profile in (("target", target), ("candidate", candidate)):
        _require(profile.get("tree_hash") == manifest_hash,
                 f"{role} policy tree hash differs from manifest")
        _require(profile.get("range_hashes") == expected_ranges,
                 f"{role} policy range hashes differ from manifest")
        _require(profile.get("strategy_hash") == canonical_profile_hash(profile),
                 f"{role} policy canonical hash differs")
    composed = compose_one_seat_policy(target, candidate, target_seat)
    _require(composed.get("strategy_hash") == canonical_profile_hash(composed),
             "composed policy canonical hash differs")
    output_dir.mkdir(parents=True, exist_ok=True)
    composed_name = f"{label}-seat-{target_seat}-composed.json"
    composed_bytes = (json.dumps(composed, indent=2, sort_keys=True) + "\n").encode()
    with tempfile.TemporaryDirectory(prefix=".fixed-opponent-certify-", dir=output_dir) as staged:
        staged_path = Path(staged) / "composed-policy.json"
        staged_path.write_bytes(composed_bytes)
        command = [
            str(certify), "--tree-manifest", str(manifest_path),
            "--frozen-strategy", str(staged_path),
            "--range0", ranges[0], "--range1", ranges[1],
            "--max-iterations", str(max_iterations),
        ]
        certificate = _run_json(command, 300, f"fixed-opponent {label}")
        validated = validate_certificate(
            certificate,
            expected_tree_hash=manifest_hash,
            expected_strategy_hash=composed["strategy_hash"],
            expected_range_hashes=expected_ranges,
            board=("".join(manifest["board"]) if isinstance(manifest["board"], list)
                   else str(manifest["board"]).replace(",", "")),
            label=f"fixed-opponent {label}",
        )
        policy_value = certificate.get("policy_value", {}).get("chips")
        _require(isinstance(policy_value, list) and len(policy_value) == 2 and
                 all(math.isfinite(float(value)) for value in policy_value),
                 "certifier policy_value.chips must contain two finite values")
        oracle_values = exhaustive_pair_policy_values(manifest, composed, ranges)
        _require(all(abs(float(policy_value[seat]) - oracle_values[seat]) <= 1e-10
                     for seat in (0, 1)),
                 "certifier policy values differ from exhaustive pair traversal")
        ranges_parsed = [rows_export.parse_weighted_range(ranges[seat], f"range{seat}")
                         for seat in (0, 1)]
        reach = rows_export._forward_reach(manifest, composed, ranges_parsed)
        joint_mass = sum(
            ranges_parsed[0][i]["weight"] * ranges_parsed[1][j]["weight"]
            for i in range(len(ranges_parsed[0]))
            for j in range(len(ranges_parsed[1]))
            if ranges_parsed[0][i]["mask"] & ranges_parsed[1][j]["mask"] == 0
        )
        _require(joint_mass > 0.0, "fixed-opponent ranges have zero compatible mass")
        node_reach = []
        for node in manifest["nodes"]:
            node_id = int(node["id"])
            mass = sum(
                ranges_parsed[0][i]["weight"] * reach[node_id][0][i] *
                ranges_parsed[1][j]["weight"] * reach[node_id][1][j]
                for i in range(len(ranges_parsed[0]))
                for j in range(len(ranges_parsed[1]))
                if ranges_parsed[0][i]["mask"] & ranges_parsed[1][j]["mask"] == 0
            ) / joint_mass
            node_reach.append({"node": node_id, "public_history": node["path"],
                               "acting_seat": node.get("player"),
                               "joint_reach_probability": mass})
    composed_path = output_dir / composed_name
    _publish_immutable(composed_path, composed_bytes)
    return {
        "label": label,
        "target_seat": target_seat,
        "opponent_policy": "target solver policy frozen at every opposing-seat node",
        "tree_hash": manifest_hash,
        "range_hashes": expected_ranges,
        "target_solver_policy_hash": target["strategy_hash"],
        "candidate_policy_hash": candidate["strategy_hash"],
        "composed_policy_hash": composed["strategy_hash"],
        "composed_policy_path": composed_path.name,
        "policy_value_chips": [float(value) for value in policy_value],
        "independent_exhaustive_policy_value_chips": list(oracle_values),
        "exhaustive_oracle_max_abs_delta_chips": max(
            abs(float(policy_value[seat]) - oracle_values[seat]) for seat in (0, 1)
        ),
        "policy_dependent_node_reach": node_reach,
        "br_gap_chips": validated["br_gap_chips"],
        "nashconv_chips": validated["nashconv_chips"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--target-profile", type=Path, required=True)
    parser.add_argument("--candidate-profile", type=Path)
    parser.add_argument("--target-fit-argmax-rows", type=Path)
    parser.add_argument("--target-fit-argmax-profile-id")
    parser.add_argument("--identity-source-rows", type=Path)
    parser.add_argument("--identity-target-rows", type=Path)
    parser.add_argument("--identity-source-profile-id")
    parser.add_argument("--identity-target-profile-id")
    parser.add_argument("--transfer-source-rows", type=Path)
    parser.add_argument("--transfer-target-rows", type=Path)
    parser.add_argument("--transfer-source-profile-id")
    parser.add_argument("--transfer-target-profile-id")
    parser.add_argument("--mapping-plan", type=Path)
    parser.add_argument("--mapping-strategy",
                        choices=("identity-node-id", "certified-decision-signature"))
    parser.add_argument("--target-seat", type=int, choices=(0, 1), required=True)
    parser.add_argument("--range0", required=True)
    parser.add_argument("--range1", required=True)
    parser.add_argument("--max-iterations", type=int, default=128)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--label", required=True)
    args = parser.parse_args(argv)
    try:
        candidate_path = args.candidate_profile
        candidate_coverage = None
        generated_policy_bytes: bytes | None = None
        generated_policy_name: str | None = None
        identity_args = (args.identity_source_rows, args.identity_target_rows,
                         args.identity_source_profile_id, args.identity_target_profile_id)
        transfer_args = (args.transfer_source_rows, args.transfer_target_rows,
                         args.transfer_source_profile_id, args.transfer_target_profile_id,
                         args.mapping_strategy)
        target_fit_args = (args.target_fit_argmax_rows,
                           args.target_fit_argmax_profile_id)
        if candidate_path is None:
            has_identity = all(value is not None for value in identity_args)
            has_transfer = all(value is not None for value in transfer_args)
            has_target_fit = all(value is not None for value in target_fit_args)
            _require(not any(value is not None for value in identity_args) or has_identity,
                     "identity mapping inputs must be supplied together")
            _require(not any(value is not None for value in transfer_args) or has_transfer,
                     "transfer mapping inputs must be supplied together")
            _require(not any(value is not None for value in target_fit_args) or has_target_fit,
                     "target-fit argmax inputs must be supplied together")
            _require(sum((has_identity, has_transfer, has_target_fit)) == 1,
                     "provide exactly one complete candidate-generation input set")
            target_profile = json.loads(args.target_profile.read_text(encoding="utf-8"))
            manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
            if has_target_fit:
                target_report = json.loads(args.target_fit_argmax_rows.read_text(encoding="utf-8"))
                source_id = None
                target_id = args.target_fit_argmax_profile_id
                target_rows = next(profile for profile in target_report["profiles"]
                                   if profile["profile_id"] == target_id)
                validate_target_row_profile_context(
                    target_profile, target_rows, manifest, expected_profile_id=target_id
                )
                candidate = build_target_fit_argmax_policy(target_profile, target_rows)
                generated_policy_name = "target-fit-made-category-argmax-profile.json"
                generated_policy_bytes = (json.dumps(candidate, indent=2, sort_keys=True) +
                                          "\n").encode()
                mapping_strategy = "target-fit-made-category-argmax"
                candidate_coverage = {"mapped_nodes": len(candidate["decisions"]),
                                      "total_nodes": len(candidate["decisions"]),
                                      "covered_combos": sum(
                                          int(target_profile["combo_width"])
                                          for _ in candidate["decisions"]
                                      ),
                                      "rejected_nodes": []}
            elif has_identity:
                source_report = json.loads(args.identity_source_rows.read_text(encoding="utf-8"))
                target_report = json.loads(args.identity_target_rows.read_text(encoding="utf-8"))
                source_id, target_id = args.identity_source_profile_id, args.identity_target_profile_id
                mappings = None
                mapping_strategy = "identity-node-id"
            else:
                source_report = json.loads(args.transfer_source_rows.read_text(encoding="utf-8"))
                target_report = json.loads(args.transfer_target_rows.read_text(encoding="utf-8"))
                source_id, target_id = args.transfer_source_profile_id, args.transfer_target_profile_id
                mapping_strategy = args.mapping_strategy
                mappings = None
                if mapping_strategy == "certified-decision-signature":
                    _require(args.mapping_plan is not None,
                             "certified mapping requires --mapping-plan")
                    plan = json.loads(args.mapping_plan.read_text(encoding="utf-8"))
                    experiment = next(
                        entry for entry in plan["experiments"]
                        if entry["source_profile"] == source_id and
                        entry["target_profile"] == target_id
                    )
                    mappings = experiment["node_type_mappings"]
            if not has_target_fit:
                source_rows = next(profile for profile in source_report["profiles"]
                                   if profile["profile_id"] == source_id)
                target_rows = next(profile for profile in target_report["profiles"]
                                   if profile["profile_id"] == target_id)
                validate_target_row_profile_context(
                    target_profile, target_rows, manifest, expected_profile_id=target_id
                )
                _require(source_rows.get("profile_id") == source_id and
                         _row_profile_tree_hash(source_rows) ==
                         source_rows.get("source_profile", {}).get("certificate", {}).get("tree_hash") and
                         [entry.get("hash") for entry in source_rows.get("ranges", [])] ==
                         source_rows.get("source_profile", {}).get("certificate", {}).get("range_hashes"),
                         "source row profile identity or certified tree provenance is inconsistent")
                if has_identity:
                    candidate = build_identity_transfer_policy(target_profile, source_rows, target_rows)
                else:
                    candidate, coverage = build_row_argmax_transfer_policy(
                        target_profile, source_rows, target_rows,
                        mapping_strategy=mapping_strategy,
                        certified_mappings=mappings,
                    )
                    _require(coverage["mapped_nodes"] == coverage["total_nodes"] and
                             not coverage["rejected_nodes"],
                             f"transfer mapping unsupported: {coverage}")
                    candidate_coverage = coverage
                generated_policy_name = f"{mapping_strategy}-transfer-profile.json"
                generated_policy_bytes = (json.dumps(candidate, indent=2, sort_keys=True) +
                                          "\n").encode()
        else:
            _require(not any(value is not None for value in
                             identity_args + transfer_args + target_fit_args),
                     "candidate profile and mapping inputs are mutually exclusive")
        args.output_dir.mkdir(parents=True, exist_ok=True)
        if generated_policy_bytes is not None:
            _require(generated_policy_name is not None,
                     "generated candidate path is missing")
            with tempfile.TemporaryDirectory(prefix=".candidate-stage-",
                                             dir=args.output_dir) as staged:
                candidate_path = Path(staged) / "candidate-policy.json"
                candidate_path.write_bytes(generated_policy_bytes)
                result = evaluate_candidate(
                    certify=args.certify,
                    manifest_path=args.manifest,
                    target_profile_path=args.target_profile,
                    candidate_profile_path=candidate_path,
                    target_seat=args.target_seat,
                    ranges=(args.range0, args.range1),
                    max_iterations=args.max_iterations,
                    output_dir=args.output_dir,
                    label=args.label,
                )
            final_candidate_path = args.output_dir / generated_policy_name
            _publish_immutable(final_candidate_path, generated_policy_bytes)
            result["candidate_policy_path"] = final_candidate_path.name
        else:
            _require(candidate_path is not None, "candidate policy path is missing")
            result = evaluate_candidate(
                certify=args.certify,
                manifest_path=args.manifest,
                target_profile_path=args.target_profile,
                candidate_profile_path=candidate_path,
                target_seat=args.target_seat,
                ranges=(args.range0, args.range1),
                max_iterations=args.max_iterations,
                output_dir=args.output_dir,
                label=args.label,
            )
        if candidate_coverage is not None:
            result["mapping_coverage"] = candidate_coverage
        encoded = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except (SolverProfileError, OSError, UnicodeError, json.JSONDecodeError,
            TypeError, ValueError) as error:
        print(f"fixed-opponent-profile-eval: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
