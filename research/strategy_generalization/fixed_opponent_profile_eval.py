"""Evaluate one-seat PLO4 policy swaps against a frozen target opponent."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import solver_profile_rows as rows_export
from solver_profiles import (
    SolverProfileError,
    _require,
    _run_json,
    canonical_profile_hash,
    validate_certificate,
)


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


def build_identity_transfer_policy(
    target_profile: dict[str, Any],
    source_rows_profile: dict[str, Any],
    target_rows_profile: dict[str, Any],
) -> dict[str, Any]:
    """Apply the existing weighted made-category transfer under node-ID mapping.

    Source categories select the action maximizing reach-weighted conditional
    EV in the source node. The same action index is assigned to each target
    combo in that category. Any missing node/action/category support fails
    closed instead of inheriting target strategy probabilities.
    """
    source_nodes = {int(node["node"]): node for node in source_rows_profile["nodes"]}
    target_nodes = {int(node["node"]): node for node in target_rows_profile["nodes"]}
    transferred = json.loads(json.dumps(target_profile))
    decision_rows = {int(row["node"]): row for row in transferred["decisions"]}
    _require(set(source_nodes) == set(target_nodes) == set(decision_rows),
             "identity transfer node coverage is incomplete")
    for node_id, profile_row in decision_rows.items():
        source_node, target_node = source_nodes[node_id], target_nodes[node_id]
        _require(source_node["player"] == target_node["player"] == profile_row["player"],
                 f"identity transfer acting-seat mismatch at node {node_id}")
        _require(source_node["action_ids"] == target_node["action_ids"] == profile_row["action_ids"],
                 f"identity transfer ordered-action mismatch at node {node_id}")
        source_categories = sorted({int(row["made_category"]) for row in source_node["rows"]})
        target_categories = sorted({int(row["made_category"]) for row in target_node["rows"]})
        missing = sorted(set(target_categories) - set(source_categories))
        _require(not missing,
                 f"identity transfer unsupported categories at node {node_id}: {missing}")
        action_by_category: dict[int, int] = {}
        action_count = len(profile_row["action_ids"])
        for category in target_categories:
            weighted_values = [0.0] * action_count
            support = 0
            for row in source_node["rows"]:
                if int(row["made_category"]) != category:
                    continue
                evs = row["conditional_action_ev"]
                if not isinstance(evs, list) or len(evs) != action_count or any(v is None for v in evs):
                    continue
                support += 1
                for action, value in enumerate(evs):
                    weighted_values[action] += float(row["reach_weight"]) * float(value)
            _require(support > 0,
                     f"identity transfer category {category} has no source EV support at node {node_id}")
            action_by_category[category] = max(
                range(action_count), key=lambda action: (weighted_values[action], -action)
            )
        width = int(transferred["combo_width"])
        matrix = [[0.0] * width for _ in range(action_count)]
        for combo, row in enumerate(target_node["rows"]):
            action = action_by_category[int(row["made_category"])]
            matrix[action][combo] = 1.0
        profile_row["probabilities"] = matrix
    transferred["averaging"] = "declared"
    transferred["strategy_hash"] = canonical_profile_hash(transferred)
    return transferred


def build_row_argmax_transfer_policy(
    target_profile: dict[str, Any],
    source_rows_profile: dict[str, Any],
    target_rows_profile: dict[str, Any],
    *,
    mapping_strategy: str,
    certified_mappings: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply PR #700's source-row made-category argmax under either mapping."""
    _require(mapping_strategy in {"identity-node-id", "certified-decision-signature"},
             "unknown mapping strategy")
    source_nodes = {int(node["node"]): node for node in source_rows_profile["nodes"]}
    target_nodes = {int(node["node"]): node for node in target_rows_profile["nodes"]}
    transferred = json.loads(json.dumps(target_profile))
    mapped_by_signature = {tuple(item["target_action_ids"]): item
                           for item in (certified_mappings or [])}
    covered_nodes = 0
    covered_combos = 0
    rejected: list[dict[str, Any]] = []
    for profile_row in transferred["decisions"]:
        node_id = int(profile_row["node"])
        target_node = target_nodes.get(node_id)
        if target_node is None:
            rejected.append({"target_node": node_id, "reason": "target_rows_missing"})
            continue
        mapping = None
        if mapping_strategy == "identity-node-id":
            source_node = source_nodes.get(node_id)
            action_map = {index: index for index in range(len(profile_row["action_ids"]))}
        else:
            mapping = mapped_by_signature.get(tuple(profile_row["action_ids"]))
            source_id = None if mapping is None else mapping.get("source_node_by_seat", {}).get(str(profile_row["player"]))
            source_node = None if source_id is None else source_nodes.get(int(source_id))
            action_map = ({int(key): int(value) for key, value in mapping["action_mapping"].items()}
                          if mapping is not None else {})
        if source_node is None:
            rejected.append({"target_node": node_id, "reason": "source_node_missing"})
            continue
        expected_source_actions = (
            profile_row["action_ids"] if mapping is None
            else mapping.get("source_action_ids", [])
        )
        if (int(source_node["player"]) != int(profile_row["player"]) or
                source_node["action_ids"] != expected_source_actions or
                target_node["action_ids"] != profile_row["action_ids"]):
            rejected.append({"target_node": node_id, "reason": "seat_or_action_signature_mismatch"})
            continue
        categories = sorted({int(row["made_category"]) for row in target_node["rows"]})
        source_categories = sorted({int(row["made_category"]) for row in source_node["rows"]})
        if set(categories) - set(source_categories):
            rejected.append({"target_node": node_id, "reason": "uncovered_target_category"})
            continue
        if set(action_map) != set(range(len(source_node["action_ids"]))):
            rejected.append({"target_node": node_id, "reason": "incomplete_action_mapping"})
            continue
        chosen: dict[int, int] = {}
        for category in categories:
            action_mass = [0.0] * len(source_node["action_ids"])
            support = 0
            for row in source_node["rows"]:
                if int(row["made_category"]) != category:
                    continue
                evs = row["conditional_action_ev"]
                if not isinstance(evs, list) or any(value is None for value in evs):
                    continue
                support += 1
                for action, value in enumerate(evs):
                    action_mass[action] += float(row["reach_weight"]) * float(value)
            if not support:
                rejected.append({"target_node": node_id, "reason": "category_has_no_source_ev"})
                break
            chosen[category] = max(range(len(action_mass)),
                                   key=lambda action: (action_mass[action], -action))
        if len(chosen) != len(categories):
            continue
        width = int(transferred["combo_width"])
        matrix = [[0.0] * width for _ in profile_row["action_ids"]]
        for combo, row in enumerate(target_node["rows"]):
            action = action_map[chosen[int(row["made_category"])]]
            matrix[action][combo] = 1.0
        profile_row["probabilities"] = matrix
        covered_nodes += 1
        covered_combos += len(target_node["rows"])
    transferred["averaging"] = "declared"
    transferred["strategy_hash"] = canonical_profile_hash(transferred)
    coverage = {"mapped_nodes": covered_nodes,
                "total_nodes": len(transferred["decisions"]),
                "covered_combos": covered_combos,
                "rejected_nodes": rejected}
    return transferred, coverage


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
    composed_path = output_dir / f"{label}-seat-{target_seat}-composed.json"
    composed_path.write_text(json.dumps(composed, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
    command = [
        str(certify), "--tree-manifest", str(manifest_path),
        "--frozen-strategy", str(composed_path),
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
        identity_args = (args.identity_source_rows, args.identity_target_rows,
                         args.identity_source_profile_id, args.identity_target_profile_id)
        transfer_args = (args.transfer_source_rows, args.transfer_target_rows,
                         args.transfer_source_profile_id, args.transfer_target_profile_id,
                         args.mapping_strategy)
        if candidate_path is None:
            has_identity = all(value is not None for value in identity_args)
            has_transfer = all(value is not None for value in transfer_args)
            _require(has_identity ^ has_transfer,
                     "provide candidate-profile or exactly one complete mapping input set")
            target_profile = json.loads(args.target_profile.read_text(encoding="utf-8"))
            if has_identity:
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
            source_rows = next(profile for profile in source_report["profiles"]
                               if profile["profile_id"] == source_id)
            target_rows = next(profile for profile in target_report["profiles"]
                               if profile["profile_id"] == target_id)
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
            args.output_dir.mkdir(parents=True, exist_ok=True)
            candidate_path = args.output_dir / f"{mapping_strategy}-transfer-profile.json"
            candidate_path.write_text(json.dumps(candidate, indent=2, sort_keys=True) + "\n",
                                      encoding="utf-8")
        else:
            _require(not any(value is not None for value in identity_args + transfer_args),
                     "candidate profile and mapping inputs are mutually exclusive")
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
