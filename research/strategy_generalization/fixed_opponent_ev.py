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


def _probability_vector(values: Any, size: int, label: str) -> tuple[float, ...]:
    if not isinstance(values, (list, tuple)) or len(values) != size:
        raise FixedOpponentEVError(f"{label} must contain {size} probabilities")
    result: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise FixedOpponentEVError(f"{label} contains a non-number")
        probability = float(value)
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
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
            if not isinstance(utility, list) or len(utility) != 2 or any(
                isinstance(v, bool) or not isinstance(v, (int, float)) or
                not math.isfinite(float(v)) for v in utility
            ):
                raise FixedOpponentEVError(f"terminal {node_id} needs two finite utilities")
        elif kind == "chance":
            if set(node) != {"id", "kind", "outcomes"}:
                raise FixedOpponentEVError(f"chance node {node_id} has extra or missing fields")
            outcomes = node["outcomes"]
            if not isinstance(outcomes, list) or not outcomes:
                raise FixedOpponentEVError(f"chance node {node_id} has no outcomes")
            _probability_vector([entry.get("probability") for entry in outcomes],
                                len(outcomes), f"chance {node_id}")
            if any(not isinstance(entry, dict) or set(entry) != {"probability", "child"}
                   for entry in outcomes):
                raise FixedOpponentEVError(f"chance node {node_id} outcome is malformed")
        elif kind == "decision":
            if set(node) != {"id", "kind", "player", "actions"}:
                raise FixedOpponentEVError(f"decision {node_id} has extra or missing fields")
            if node["player"] not in (0, 1):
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
        if any(child not in nodes for child in children):
            raise FixedOpponentEVError(f"node {node['id']} references an unknown child")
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
    if set(policies) != {0, 1}:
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

    reach: dict[str, float] = {node_id: 0.0 for node_id in nodes}
    terminal_probability: dict[str, float] = {}
    values = [0.0, 0.0]

    def visit(node_id: str, probability: float, active: frozenset[str]) -> None:
        if node_id in active:
            raise FixedOpponentEVError("tree contains a cycle")
        reach[node_id] += probability
        node = nodes[node_id]
        if node["kind"] == "terminal":
            terminal_probability[node_id] = terminal_probability.get(node_id, 0.0) + probability
            for seat in (0, 1):
                values[seat] += probability * float(node["utility"][seat])
            return
        next_active = active | {node_id}
        if node["kind"] == "chance":
            for outcome in node["outcomes"]:
                visit(outcome["child"], probability * float(outcome["probability"]), next_active)
        else:
            seat = int(node["player"])
            vector = parsed[(seat, node_id)]
            for action, action_probability in zip(node["actions"], vector, strict=True):
                visit(action["child"], probability * action_probability, next_active)

    visit(tree["root"], 1.0, frozenset())
    return Evaluation((values[0], values[1]), reach, terminal_probability)


def fixed_opponent_comparison(
    tree: dict[str, Any],
    target_seat: int,
    opponent_policy: dict[str, list[float]],
    candidates: dict[str, dict[str, list[float]]],
) -> dict[str, Any]:
    """Score complete target candidates against one unchanged opponent policy."""
    if target_seat not in (0, 1) or not candidates:
        raise FixedOpponentEVError("target seat and at least one candidate are required")
    nodes = validate_tree(tree)
    scores: dict[str, float] = {}
    reaches: dict[str, dict[str, float]] = {}
    for name, target_policy in candidates.items():
        if not isinstance(name, str) or not name:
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
        if not math.isclose(simplification + additional_transfer, total,
                            rel_tol=0.0, abs_tol=1e-12):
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
