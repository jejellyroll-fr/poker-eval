#!/usr/bin/env python3
"""Evaluate complete policies against one fixed opponent on a finite tree.

This module is a policy/tree interface for research adapters. It intentionally
does not reconstruct a game tree or hand-conditioned payoff from exported
per-node aggregates. A later PLO4 adapter must supply the complete tree and
complete per-node policy distributions (or delegate value traversal to the
native solver). The small-tree tests provide an independent exhaustive oracle.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


class FixedOpponentEVError(ValueError):
    """Invalid tree or incomplete policy input."""


@dataclass(frozen=True)
class Evaluation:
    root_values: tuple[float, float]
    reach_probability: dict[str, float]
    terminal_probability: dict[str, float]


def _is_seat(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value in (0, 1)


def _finite_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FixedOpponentEVError(f"{label} contains a non-number")
    try:
        number = float(value)
    except OverflowError:
        raise FixedOpponentEVError(f"{label} contains a non-finite number") from None
    if not math.isfinite(number):
        raise FixedOpponentEVError(f"{label} contains a non-finite number")
    return number


def _probability_vector(values: Any, size: int, label: str) -> tuple[float, ...]:
    if not isinstance(values, (list, tuple)) or len(values) != size:
        raise FixedOpponentEVError(f"{label} must contain {size} probabilities")
    result: list[float] = []
    for value in values:
        probability = _finite_number(value, label)
        if not 0.0 <= probability <= 1.0:
            raise FixedOpponentEVError(f"{label} contains an invalid probability")
        result.append(probability)
    if not math.isclose(sum(result), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise FixedOpponentEVError(f"{label} must sum to one")
    return tuple(result)


def validate_tree(tree: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Validate and index a finite rooted tree.

    Node forms are ``{"id", "kind":"terminal", "utility":[u0,u1]}``,
    ``{"id", "kind":"chance", "outcomes":[{"probability", "child"}]}``,
    and ``{"id", "kind":"decision", "player", "actions":[{"id",
    "child"}]}``. Children refer to node IDs in the top-level ``nodes`` list.
    """
    if not isinstance(tree, dict) or set(tree) != {"schema", "root", "nodes"}:
        raise FixedOpponentEVError("tree must contain exactly schema, root, nodes")
    if not isinstance(tree["root"], str) or not tree["root"]:
        raise FixedOpponentEVError("root must be a non-empty string node id")
    if tree["schema"] != "pe-fixed-opponent-tree/v1":
        raise FixedOpponentEVError("unsupported tree schema")
    raw_nodes = tree["nodes"]
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise FixedOpponentEVError("tree nodes must be a non-empty list")
    nodes: dict[str, dict[str, Any]] = {}
    for node in raw_nodes:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str):
            raise FixedOpponentEVError("every node must have a string id")
        node_id = node["id"]
        if node_id in nodes:
            raise FixedOpponentEVError(f"duplicate node id {node_id}")
        kind = node.get("kind")
        if kind == "terminal":
            if set(node) != {"id", "kind", "utility"}:
                raise FixedOpponentEVError(f"terminal {node_id} has extra or missing fields")
            utility = node["utility"]
            if not isinstance(utility, list) or len(utility) != 2:
                raise FixedOpponentEVError(f"terminal {node_id} needs two finite utilities")
            for value in utility:
                _finite_number(value, f"terminal {node_id} utility")
        elif kind == "chance":
            if set(node) != {"id", "kind", "outcomes"}:
                raise FixedOpponentEVError(f"chance node {node_id} has extra or missing fields")
            outcomes = node["outcomes"]
            if not isinstance(outcomes, list) or not outcomes:
                raise FixedOpponentEVError(f"chance node {node_id} has no outcomes")
            if any(not isinstance(entry, dict) or set(entry) != {"probability", "child"}
                   for entry in outcomes):
                raise FixedOpponentEVError(f"chance node {node_id} outcome is malformed")
            _probability_vector([entry["probability"] for entry in outcomes],
                                len(outcomes), f"chance {node_id}")
        elif kind == "decision":
            if set(node) != {"id", "kind", "player", "actions"}:
                raise FixedOpponentEVError(f"decision {node_id} has extra or missing fields")
            if not _is_seat(node["player"]):
                raise FixedOpponentEVError(f"decision {node_id} player must be 0 or 1")
            actions = node["actions"]
            if not isinstance(actions, list) or not actions or any(
                not isinstance(action, dict) or set(action) != {"id", "child"} or
                not isinstance(action["id"], str) for action in actions
            ):
                raise FixedOpponentEVError(f"decision {node_id} actions are malformed")
            if len({action["id"] for action in actions}) != len(actions):
                raise FixedOpponentEVError(f"decision {node_id} repeats an action id")
        else:
            raise FixedOpponentEVError(f"node {node_id} has unknown kind {kind!r}")
        nodes[node_id] = node
    if tree["root"] not in nodes:
        raise FixedOpponentEVError("root does not name a node")
    for node in nodes.values():
        children = ([outcome["child"] for outcome in node["outcomes"]]
                    if node["kind"] == "chance" else
                    [action["child"] for action in node["actions"]]
                    if node["kind"] == "decision" else [])
        if any(not isinstance(child, str) or child not in nodes for child in children):
            raise FixedOpponentEVError(f"node {node['id']} references an unknown child")
    # Validate acyclicity once. A topological order also lets evaluation
    # aggregate shared subgraphs in O(nodes + edges), not once per path.
    indegree = {node_id: 0 for node_id in nodes}
    for node in nodes.values():
        children = ([outcome["child"] for outcome in node["outcomes"]]
                    if node["kind"] == "chance" else
                    [action["child"] for action in node["actions"]]
                    if node["kind"] == "decision" else [])
        for child in children:
            indegree[child] += 1
    ready = [node_id for node_id, degree in indegree.items() if degree == 0]
    visited = 0
    while ready:
        node_id = ready.pop()
        visited += 1
        node = nodes[node_id]
        children = ([outcome["child"] for outcome in node["outcomes"]]
                    if node["kind"] == "chance" else
                    [action["child"] for action in node["actions"]]
                    if node["kind"] == "decision" else [])
        for child in children:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if visited != len(nodes):
        raise FixedOpponentEVError("tree contains a cycle")
    # A node the root cannot reach is a broken child reference, not part of the
    # game: reject it instead of silently evaluating the rest.
    reachable = {tree["root"]}
    pending = [tree["root"]]
    while pending:
        node = nodes[pending.pop()]
        children = ([outcome["child"] for outcome in node["outcomes"]]
                    if node["kind"] == "chance" else
                    [action["child"] for action in node["actions"]]
                    if node["kind"] == "decision" else [])
        for child in children:
            if child not in reachable:
                reachable.add(child)
                pending.append(child)
    if len(reachable) != len(nodes):
        raise FixedOpponentEVError("tree has nodes unreachable from the root")
    return nodes


def evaluate_complete_profile(
    tree: dict[str, Any],
    policies: dict[int, dict[str, list[float]]],
) -> Evaluation:
    """Evaluate both players' utilities with policy-dependent reach.

    Policies map seat -> node ID -> probabilities aligned to the node's ordered
    actions. Every decision node needs exactly one policy row. Reach is
    recomputed top down on every call, so comparing a replacement policy never
    reuses reach weights from another profile.
    """
    nodes = validate_tree(tree)
    if not isinstance(policies, dict) or set(policies) != {0, 1} or any(
        not isinstance(policy, dict) for policy in policies.values()
    ):
        raise FixedOpponentEVError("policies must contain seats 0 and 1")
    parsed: dict[tuple[int, str], tuple[float, ...]] = {}
    expected_keys = {node_id for node_id, node in nodes.items()
                     if node["kind"] == "decision"}
    for seat in (0, 1):
        if set(policies[seat]) != {node_id for node_id in expected_keys
                                  if nodes[node_id]["player"] == seat}:
            raise FixedOpponentEVError(f"seat {seat} policy must cover every decision node")
        for node_id, vector in policies[seat].items():
            parsed[(seat, node_id)] = _probability_vector(
                vector, len(nodes[node_id]["actions"]), f"policy {seat}/{node_id}"
            )

    # Compute node values bottom-up. Shared descendants are evaluated once;
    # each incoming edge still contributes separately to its parent value.
    remaining = {node_id: 0 for node_id in nodes}
    parents: dict[str, list[tuple[str, float, int | None]]] = {
        node_id: [] for node_id in nodes
    }
    for parent_id, node in nodes.items():
        if node["kind"] == "chance":
            for outcome in node["outcomes"]:
                parents[outcome["child"]].append((parent_id, float(outcome["probability"]), None))
                remaining[parent_id] += 1
        elif node["kind"] == "decision":
            seat = int(node["player"])
            for index, action in enumerate(node["actions"]):
                parents[action["child"]].append((parent_id, parsed[(seat, parent_id)][index], index))
                remaining[parent_id] += 1
    # Kahn order reversed: leaves first.
    ready = [node_id for node_id, degree in remaining.items() if degree == 0]
    values_by_node: dict[str, tuple[float, float]] = {}
    order: list[str] = []
    while ready:
        node_id = ready.pop()
        order.append(node_id)
        for parent_id, _, _ in parents[node_id]:
            remaining[parent_id] -= 1
            if remaining[parent_id] == 0:
                ready.append(parent_id)
    if len(order) != len(nodes):
        raise FixedOpponentEVError("tree contains a cycle")
    for node_id in order:
        node = nodes[node_id]
        if node["kind"] == "terminal":
            values_by_node[node_id] = (float(node["utility"][0]), float(node["utility"][1]))
            continue
        total = [0.0, 0.0]
        if node["kind"] == "chance":
            edges = [(outcome["child"], float(outcome["probability"])) for outcome in node["outcomes"]]
        else:
            seat = int(node["player"])
            edges = [(action["child"], probability)
                     for action, probability in zip(node["actions"], parsed[(seat, node_id)], strict=True)]
        for child, probability in edges:
            for seat in (0, 1):
                total[seat] += probability * values_by_node[child][seat]
        if not all(math.isfinite(value) for value in total):
            raise FixedOpponentEVError(f"node {node_id} expected value is not finite")
        values_by_node[node_id] = (total[0], total[1])

    reach: dict[str, float] = {node_id: 0.0 for node_id in nodes}
    terminal_probability: dict[str, float] = {}
    reach[tree["root"]] = 1.0
    # Forward propagation is linear in edges and sums mass at shared nodes.
    forward_order = list(reversed(order))
    for node_id in forward_order:
        probability = reach[node_id]
        node = nodes[node_id]
        if node["kind"] == "terminal":
            terminal_probability[node_id] = probability
        elif node["kind"] == "chance":
            for outcome in node["outcomes"]:
                reach[outcome["child"]] += probability * float(outcome["probability"])
        else:
            seat = int(node["player"])
            for action, action_probability in zip(node["actions"], parsed[(seat, node_id)], strict=True):
                reach[action["child"]] += probability * action_probability
    values = values_by_node[tree["root"]]
    return Evaluation((values[0], values[1]), reach, terminal_probability)


def fixed_opponent_comparison(
    tree: dict[str, Any],
    target_seat: int,
    opponent_policy: dict[str, list[float]],
    candidates: dict[str, dict[str, list[float]]],
) -> dict[str, Any]:
    """Score complete target candidates against one unchanged opponent policy."""
    if (not _is_seat(target_seat) or
            not isinstance(candidates, dict) or not candidates or
            not isinstance(opponent_policy, dict)):
        raise FixedOpponentEVError("target seat and at least one candidate are required")
    validate_tree(tree)
    scores: dict[str, float] = {}
    reaches: dict[str, dict[str, float]] = {}
    for name, target_policy in candidates.items():
        if not isinstance(name, str) or not name or not isinstance(target_policy, dict):
            raise FixedOpponentEVError("candidate names must be non-empty strings")
        policies = {target_seat: target_policy,
                    1 - target_seat: opponent_policy}
        result = evaluate_complete_profile(tree, policies)
        scores[name] = result.root_values[target_seat]
        reaches[name] = result.reach_probability
    decomposition: dict[str, float] | None = None
    if {"reference", "target_fit", "transfer"} <= set(scores):
        simplification = scores["reference"] - scores["target_fit"]
        additional_transfer = scores["target_fit"] - scores["transfer"]
        total = scores["reference"] - scores["transfer"]
        scale = max(abs(scores["reference"]), abs(scores["target_fit"]),
                    abs(scores["transfer"]), 1.0)
        tolerance = 8.0 * math.ulp(scale)
        if not all(math.isfinite(loss) for loss in
                   (simplification, additional_transfer, total)):
            raise FixedOpponentEVError("signed EV decomposition is not finite")
        if not math.isclose(
            simplification + additional_transfer, total, rel_tol=0.0, abs_tol=tolerance
        ):
            raise AssertionError("signed EV decomposition does not close")
        decomposition = {
            "simplification_loss_chips": simplification,
            "additional_transfer_loss_chips": additional_transfer,
            "total_loss_chips": total,
        }
    return {
        "schema": "pe-fixed-opponent-root-ev/v1",
        "target_seat": target_seat,
        "opponent_policy_is_fixed": True,
        "root_ev_chips": scores,
        "signed_decomposition_chips": decomposition,
        "policy_dependent_reach_probability": reaches,
        "nashconv_or_local_regret_included": False,
        "inputs_required": [
            "complete tree with terminal utilities for the declared range/payoff model",
            "complete policy rows for both seats and every decision node",
        ],
    }
