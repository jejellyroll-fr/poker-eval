#!/usr/bin/env python3
"""Validate paired betting trees with exactly one declared flop-lead branch.

This benchmark adapter reuses the existing pe-solver-benchmark-cases/v1
manifest and example tree JSON. It validates structural pairing only; it does
not assert that a tree is solved correctly or comparable in the full game.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any


MAX_TREE_BYTES = 64 * 1024 * 1024
MAX_TREE_NODES = 500_000
REQUIRED_CASE_FIELDS = (
    "game",
    "street",
    "effective_stack_bb",
    "initial_stacks_bb",
    "seats",
    "blinds_bb",
    "antes_bb",
    "rake",
    "payoff",
    "ranges",
    "flop_state",
)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _load_json(path: Path) -> tuple[dict[str, Any], bytes]:
    raw = path.read_bytes()
    if len(raw) > MAX_TREE_BYTES:
        raise ValueError(f"JSON input exceeds {MAX_TREE_BYTES} bytes: {path}")
    data = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(data, dict):
        raise ValueError(f"JSON document must be an object: {path}")
    return data, raw


def _safe_repo_path(repo_root: Path, relative_path: Any) -> Path:
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("paired case tree must be a non-empty relative path")
    path = (repo_root / relative_path).resolve()
    root = repo_root.resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"tree path escapes repository root: {relative_path!r}")
    if not path.is_file():
        raise ValueError(f"paired tree does not exist: {relative_path!r}")
    return path


def _validate_tree(data: dict[str, Any], label: str) -> dict[str, dict[str, Any]]:
    root = data.get("root")
    nodes = data.get("nodes")
    if not isinstance(root, str) or not root:
        raise ValueError(f"{label}: tree root must be a non-empty id")
    if not isinstance(nodes, list) or not nodes or len(nodes) > MAX_TREE_NODES:
        raise ValueError(f"{label}: nodes must be a non-empty bounded array")
    indexed: dict[str, dict[str, Any]] = {}
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError(f"{label}: each tree node must be an object")
        node_id = node.get("id")
        actions = node.get("actions")
        if not isinstance(node_id, str) or not node_id:
            raise ValueError(f"{label}: each tree node needs an id")
        if node_id in indexed:
            raise ValueError(f"{label}: duplicate node id {node_id!r}")
        if not isinstance(actions, list):
            raise ValueError(f"{label}: node {node_id!r} actions must be an array")
        indexed[node_id] = node
    if root not in indexed:
        raise ValueError(f"{label}: root {root!r} is not present in nodes")
    for node_id, node in indexed.items():
        for action in node["actions"]:
            if not isinstance(action, dict):
                raise ValueError(f"{label}: actions at {node_id!r} must be objects")
            target = action.get("next")
            if not isinstance(target, str) or target not in indexed:
                raise ValueError(
                    f"{label}: action at {node_id!r} targets unknown node {target!r}"
                )
    reachable: set[str] = set()
    pending = [root]
    indegree = {node_id: 0 for node_id in indexed}
    for node in indexed.values():
        for action in node["actions"]:
            indegree[action["next"]] += 1
    while pending:
        node_id = pending.pop()
        if node_id in reachable:
            continue
        reachable.add(node_id)
        pending.extend(action["next"] for action in indexed[node_id]["actions"])
    if reachable != set(indexed):
        raise ValueError(f"{label}: tree contains nodes unreachable from root")
    roots = [node_id for node_id, degree in indegree.items() if degree == 0]
    if roots != [root]:
        raise ValueError(f"{label}: tree must have exactly one root")
    topological = list(roots)
    processed = 0
    while topological:
        node_id = topological.pop()
        processed += 1
        for action in indexed[node_id]["actions"]:
            target = action["next"]
            indegree[target] -= 1
            if indegree[target] == 0:
                topological.append(target)
    if processed != len(indexed):
        raise ValueError(f"{label}: tree contains a cycle")
    return indexed


def _effective_case(defaults: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    effective = dict(defaults)
    effective.update(case)
    return effective


def _resolve_raise_size(
    tree: dict[str, Any], node: dict[str, Any], action: dict[str, Any], pair_id: str
) -> dict[str, Any]:
    """Resolve a native raise size_index through its node bet profile."""
    if action.get("type") != "raise":
        raise ValueError(f"{pair_id}: aggressive action must use native type 'raise'")
    profile_id = node.get("bet_profile")
    profiles = tree.get("betProfiles")
    if not isinstance(profile_id, str) or not isinstance(profiles, list):
        raise ValueError(f"{pair_id}: raise node must reference a bet profile")
    matches = [
        profile for profile in profiles
        if isinstance(profile, dict) and profile.get("id") == profile_id
    ]
    if len(matches) != 1 or not isinstance(matches[0].get("sizes"), list):
        raise ValueError(f"{pair_id}: raise node references an unknown bet profile")
    sizes = matches[0]["sizes"]
    size_index = action.get("size_index")
    if (
        isinstance(size_index, bool)
        or not isinstance(size_index, int)
        or size_index < 0
        or size_index >= len(sizes)
    ):
        raise ValueError(f"{pair_id}: raise size_index is outside its bet profile")
    size = sizes[size_index]
    if (
        isinstance(size, bool)
        or not isinstance(size, (int, float))
        or not math.isfinite(size)
        or size <= 0
    ):
        raise ValueError(f"{pair_id}: resolved raise size must be positive and finite")
    return {
        "value": size,
        "pot_sizing": matches[0].get("pot_sizing", False),
        "bet_profile": profile_id,
    }


def _validate_flop_state(
    case: dict[str, Any], node: dict[str, Any], case_id: str
) -> None:
    declared = case.get("flop_state")
    if not isinstance(declared, dict) or set(declared) != {"pot_bb", "stacks_bb"}:
        raise ValueError(f"{case_id}: flop_state must declare pot_bb and stacks_bb")
    pot = declared["pot_bb"]
    stacks = declared["stacks_bb"]
    if (
        isinstance(pot, bool)
        or not isinstance(pot, (int, float))
        or not math.isfinite(pot)
        or pot < 0
        or not isinstance(stacks, list)
        or len(stacks) != 2
        or any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
            for value in stacks
        )
    ):
        raise ValueError(
            f"{case_id}: flop_state must contain finite nonnegative BB values"
        )
    snapshot = node.get("snapshot")
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("pot") != pot
        or snapshot.get("stacks") != stacks
    ):
        raise ValueError(
            f"{case_id}: lead-node snapshot does not match declared flop_state"
        )


def validate_pair(
    manifest: dict[str, Any], pair: dict[str, Any], repo_root: Path
) -> dict[str, Any]:
    """Validate one paired tree intervention and return reproducible metadata."""
    if manifest.get("schema") != "pe-solver-benchmark-cases/v1":
        raise ValueError("paired trees require pe-solver-benchmark-cases/v1")
    cases = manifest.get("cases")
    defaults = manifest.get("defaults", {})
    if not isinstance(cases, list) or not isinstance(defaults, dict):
        raise ValueError("manifest cases/defaults have invalid types")
    if not isinstance(pair, dict):
        raise ValueError("paired tree control must be an object")
    pair_id = pair.get("id")
    baseline_id = pair.get("baseline_case")
    intervention_id = pair.get("intervention_case")
    intervention = pair.get("intervention")
    if not all(isinstance(value, str) and value for value in
               (pair_id, baseline_id, intervention_id)):
        raise ValueError("paired control needs id, baseline_case and intervention_case")
    if baseline_id == intervention_id:
        raise ValueError(f"{pair_id}: baseline and intervention cases must differ")
    if not isinstance(intervention, dict):
        raise ValueError(f"{pair_id}: intervention descriptor must be an object")
    node_id = intervention.get("node_id")
    expected_action = intervention.get("action")
    branch_root = intervention.get("branch_root")
    if not isinstance(node_id, str) or not node_id or not isinstance(expected_action, dict):
        raise ValueError(f"{pair_id}: intervention needs node_id and action")
    if not isinstance(branch_root, str) or not branch_root:
        raise ValueError(f"{pair_id}: intervention needs branch_root")
    if expected_action.get("type") != "raise" or not isinstance(
        expected_action.get("size_index"), int
    ) or isinstance(expected_action.get("size_index"), bool):
        raise ValueError(f"{pair_id}: declared flop lead must name a native raise size_index")
    history = intervention.get("required_history")
    if not isinstance(history, list) or len(history) != 3:
        raise ValueError(f"{pair_id}: declare limp, BTN isolation and CO call history")

    by_id: dict[str, dict[str, Any]] = {}
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str):
            raise ValueError("manifest cases must be objects with string ids")
        case_id = case["id"]
        if case_id in by_id:
            raise ValueError(f"duplicate benchmark case id {case_id!r}")
        by_id[case_id] = case
    if baseline_id not in by_id or intervention_id not in by_id:
        raise ValueError(f"{pair_id}: baseline or intervention case is missing")
    baseline_case = _effective_case(defaults, by_id[baseline_id])
    intervention_case = _effective_case(defaults, by_id[intervention_id])
    for key in REQUIRED_CASE_FIELDS:
        if key not in baseline_case or key not in intervention_case:
            raise ValueError(f"{pair_id}: both cases must declare {key!r}")
    if baseline_case["game"] != "plo4" or baseline_case["street"] != "flop":
        raise ValueError(f"{pair_id}: paired lead cases must be PLO4 flop cases")
    frozen_baseline = {
        key: value for key, value in baseline_case.items()
        if key not in {"id", "tags", "tree"}
    }
    frozen_intervention = {
        key: value for key, value in intervention_case.items()
        if key not in {"id", "tags", "tree"}
    }
    for key in set(frozen_baseline) | set(frozen_intervention):
        if frozen_baseline.get(key) != frozen_intervention.get(key):
            raise ValueError(f"{pair_id}: cases differ in frozen field {key!r}")
    if baseline_case["seats"] != ["CO", "BTN"] or baseline_case.get("players", 2) != 2:
        raise ValueError(f"{pair_id}: first experiment must be heads-up CO vs BTN")
    stack = baseline_case["effective_stack_bb"]
    if (
        isinstance(stack, bool)
        or not isinstance(stack, (int, float))
        or not math.isfinite(stack)
        or stack <= 0
    ):
        raise ValueError(f"{pair_id}: effective stack must be positive and finite")
    initial_stacks = baseline_case["initial_stacks_bb"]
    if (
        not isinstance(initial_stacks, list)
        or len(initial_stacks) != 2
        or any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
            for value in initial_stacks
        )
        or min(initial_stacks) != stack
    ):
        raise ValueError(
            f"{pair_id}: initial stacks must be two positive BB values "
            "matching effective stack"
        )
    for field in ("blinds_bb", "antes_bb"):
        values = baseline_case[field]
        if (not isinstance(values, list) or len(values) != 2 or
            any(isinstance(value, bool) or not isinstance(value, (int, float)) or
                not math.isfinite(value) or value < 0 for value in values)):
            raise ValueError(f"{pair_id}: {field} must contain two finite BB values")
    if baseline_case["payoff"] != "chip_ev" or baseline_case["rake"] not in (
        "none", 0, {"kind": "none", "rate": 0}
    ):
        raise ValueError(f"{pair_id}: first experiment requires zero-rake chip EV")
    if not isinstance(baseline_case["ranges"], list) or len(baseline_case["ranges"]) != 2:
        raise ValueError(f"{pair_id}: first experiment must declare both ranges")

    baseline_path = _safe_repo_path(repo_root, baseline_case.get("tree"))
    intervention_path = _safe_repo_path(repo_root, intervention_case.get("tree"))
    baseline_tree, baseline_bytes = _load_json(baseline_path)
    intervention_tree, intervention_bytes = _load_json(intervention_path)
    baseline_nodes = _validate_tree(baseline_tree, baseline_id)
    intervention_nodes = _validate_tree(intervention_tree, intervention_id)
    if {key: value for key, value in baseline_tree.items() if key != "nodes"} != {
        key: value for key, value in intervention_tree.items() if key != "nodes"
    }:
        raise ValueError(f"{pair_id}: top-level tree configuration differs")
    if node_id not in baseline_nodes or node_id not in intervention_nodes:
        raise ValueError(f"{pair_id}: intervention node is absent from one tree")
    lead_node = baseline_nodes[node_id]
    if (
        lead_node.get("type") != "player"
        or lead_node.get("street") != "FLOP"
        or lead_node.get("player") != 0
    ):
        raise ValueError(f"{pair_id}: declared lead node must be a CO player node on the flop")
    _validate_flop_state(baseline_case, lead_node, baseline_id)
    _validate_flop_state(intervention_case, intervention_nodes[node_id], intervention_id)

    current_id = baseline_tree["root"]
    expected_actors = (0, 1, 0)  # CO limp, BTN isolation, CO call.
    expected_types = ("call", "raise", "call")
    for index, expected_step in enumerate(history):
        if not isinstance(expected_step, dict) or not isinstance(
            expected_step.get("action"), dict
        ):
            raise ValueError(f"{pair_id}: malformed ordered preflop history")
        step_node_id = expected_step.get("node_id")
        if step_node_id != current_id or step_node_id not in baseline_nodes:
            raise ValueError(f"{pair_id}: declared preflop history is not a tree path")
        step_node = baseline_nodes[step_node_id]
        if (
            step_node.get("type") != "player"
            or step_node.get("street") != "PREFLOP"
            or step_node.get("player") != expected_actors[index]
        ):
            raise ValueError(
                f"{pair_id}: history step {index + 1} must be the expected "
                "preflop CO/BTN actor"
            )
        if expected_step["action"].get("type") != expected_types[index]:
            raise ValueError(f"{pair_id}: history must be CO limp, BTN raise, then CO call")
        candidates = [
            action for action in step_node["actions"]
            if {key: value for key, value in action.items() if key != "next"}
                == expected_step["action"]
        ]
        if len(candidates) != 1:
            raise ValueError(f"{pair_id}: declared history action is absent or ambiguous")
        if expected_types[index] == "raise":
            _resolve_raise_size(baseline_tree, step_node, candidates[0], pair_id)
        current_id = candidates[0]["next"]
    if current_id != node_id:
        raise ValueError(f"{pair_id}: limp/iso/call sequence does not reach lead node")

    baseline_actions = baseline_nodes[node_id]["actions"]
    intervention_actions = intervention_nodes[node_id]["actions"]
    if len(intervention_actions) != len(baseline_actions) + 1:
        raise ValueError(f"{pair_id}: intervention must add exactly one action")
    added_actions = [
        action for action in intervention_actions if action not in baseline_actions
    ]
    if len(added_actions) != 1:
        raise ValueError(f"{pair_id}: cannot isolate exactly one added lead action")
    added_action = added_actions[0]
    existing_intervention_actions = [
        action for action in intervention_actions if action is not added_action
    ]
    if existing_intervention_actions != baseline_actions:
        raise ValueError(f"{pair_id}: existing action order or definitions changed")
    added_identity = {key: value for key, value in added_action.items() if key != "next"}
    if added_identity != expected_action or added_action.get("next") != branch_root:
        raise ValueError(f"{pair_id}: added action does not match the declared lead")
    resolved_lead_size = _resolve_raise_size(
        intervention_tree, intervention_nodes[node_id], added_action, pair_id
    )

    baseline_ids = set(baseline_nodes)
    intervention_ids = set(intervention_nodes)
    added_ids = intervention_ids - baseline_ids
    if not added_ids or branch_root not in added_ids:
        raise ValueError(f"{pair_id}: lead branch must begin at a new tree node")
    if intervention_tree.get("root") != baseline_tree.get("root"):
        raise ValueError(f"{pair_id}: tree roots differ")
    baseline_order = [node["id"] for node in baseline_tree["nodes"]]
    intervention_common_order = [
        node["id"] for node in intervention_tree["nodes"]
        if node["id"] in baseline_ids
    ]
    if intervention_common_order != baseline_order:
        raise ValueError(f"{pair_id}: shared node order changed")
    for common_id in baseline_ids:
        if common_id == node_id:
            node_without_added = dict(intervention_nodes[common_id])
            node_without_added["actions"] = existing_intervention_actions
            if node_without_added != baseline_nodes[common_id]:
                raise ValueError(f"{pair_id}: declared decision node changed beyond lead")
        elif intervention_nodes.get(common_id) != baseline_nodes[common_id]:
            raise ValueError(f"{pair_id}: common node {common_id!r} changed")

    reached: set[str] = set()
    pending = [branch_root]
    while pending:
        current = pending.pop()
        if current in reached:
            continue
        if current not in added_ids:
            raise ValueError(f"{pair_id}: lead branch reaches a shared or missing node")
        reached.add(current)
        pending.extend(action["next"] for action in intervention_nodes[current]["actions"])
    if reached != added_ids:
        unreachable = sorted(added_ids - reached)
        raise ValueError(f"{pair_id}: added nodes are unreachable: {unreachable[:5]}")

    return {
        "id": pair_id,
        "baseline_case": baseline_id,
        "intervention_case": intervention_id,
        "effective_stack_bb": baseline_case["effective_stack_bb"],
        "intervention_node": node_id,
        "added_action": added_identity,
        "resolved_lead_size": resolved_lead_size,
        "new_branch_nodes": len(added_ids),
        "baseline_tree_sha256": hashlib.sha256(baseline_bytes).hexdigest(),
        "intervention_tree_sha256": hashlib.sha256(intervention_bytes).hexdigest(),
        "structural_match": True,
    }


def validate_manifest_pairs(manifest: dict[str, Any], repo_root: Path) -> list[dict[str, Any]]:
    pairs = manifest.get("paired_tree_controls", [])
    if not isinstance(pairs, list):
        raise ValueError("paired_tree_controls must be an array")
    seen: set[str] = set()
    results = []
    for pair in pairs:
        if not isinstance(pair, dict) or not isinstance(pair.get("id"), str):
            raise ValueError("paired_tree_controls entries need string ids")
        if pair["id"] in seen:
            raise ValueError(f"duplicate paired control id {pair['id']!r}")
        seen.add(pair["id"])
        results.append(validate_pair(manifest, pair, repo_root))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--pair-id")
    args = parser.parse_args()
    manifest, _ = _load_json(args.manifest)
    results = validate_manifest_pairs(manifest, args.repo_root)
    if args.pair_id:
        results = [result for result in results if result["id"] == args.pair_id]
        if not results:
            raise SystemExit(f"paired control {args.pair_id!r} not found")
    print(json.dumps({"schema": "pe-solver-paired-tree-validation/v1",
                      "controls": results}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
