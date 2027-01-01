"""Exact small-set intervention attribution for frozen two-player policies."""

from __future__ import annotations

import copy
import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any

from fixed_opponent_profile_eval import exhaustive_pair_policy_values
from policy_interventions import validate_evaluation_context
from solver_profiles import SolverProfileError, canonical_profile_hash


def intervene_nodes(
    reference: Mapping[str, Any],
    candidate: Mapping[str, Any],
    target_seat: int,
    node_ids: Sequence[int],
) -> dict[str, Any]:
    """Copy candidate distributions at selected nodes for one seat only."""
    width = int(reference.get("combo_width", 0))
    return intervene_combos(
        reference, candidate, target_seat,
        {int(node): tuple(range(width)) for node in node_ids},
    )


def intervene_combos(
    reference: Mapping[str, Any],
    candidate: Mapping[str, Any],
    target_seat: int,
    selections: Mapping[int, Sequence[int]],
) -> dict[str, Any]:
    """Replace only selected combo columns at selected decisions."""
    if target_seat not in (0, 1):
        raise SolverProfileError("target seat must be 0 or 1")
    for label, profile in (("reference", reference), ("candidate", candidate)):
        rows = profile.get("decisions", [])
        if len({int(row["node"]) for row in rows}) != len(rows):
            raise SolverProfileError(f"{label} repeats a decision node")
    ref = {int(row["node"]): row for row in reference.get("decisions", [])}
    cand = {int(row["node"]): row for row in candidate.get("decisions", [])}
    if set(ref) != set(cand):
        raise SolverProfileError("reference and candidate node coverage differs")
    if any(reference.get(key) != candidate.get(key)
           for key in ("tree_hash", "range_hashes", "board", "combo_width")):
        raise SolverProfileError("reference and candidate provenance differs")
    for label, profile in (("reference", reference), ("candidate", candidate)):
        width = int(profile.get("combo_width", 0))
        for row in profile.get("decisions", []):
            probabilities = row.get("probabilities")
            actions = row.get("action_ids")
            if not isinstance(probabilities, list) or len(probabilities) != len(actions):
                raise SolverProfileError(f"{label} has an invalid action matrix")
            if any(not isinstance(vector, list) or len(vector) != width
                   or any(not math.isfinite(float(value)) or
                          not 0.0 <= float(value) <= 1.0 for value in vector)
                   for vector in probabilities):
                raise SolverProfileError(f"{label} has non-finite or invalid probabilities")
            if any(abs(sum(float(vector[combo]) for vector in probabilities) - 1.0) > 1e-9
                   for combo in range(width)):
                raise SolverProfileError(f"{label} action probabilities are not normalized")
        if profile.get("strategy_hash") != canonical_profile_hash(dict(profile)):
            raise SolverProfileError(f"{label} strategy hash is stale")
    selected = {int(node): {int(combo) for combo in combos}
                for node, combos in selections.items()}
    if not set(selected) <= set(ref):
        raise SolverProfileError("intervention references an unknown node")
    result = copy.deepcopy(dict(reference))
    for row in result["decisions"]:
        node = int(row["node"])
        other = cand[node]
        if (row["player"], row["path"], row["action_ids"]) != (
            other["player"], other["path"], other["action_ids"]
        ):
            raise SolverProfileError(f"decision semantics differ at node {node}")
        if node in selected:
            if int(row["player"]) != target_seat:
                raise SolverProfileError(f"node {node} is not controlled by target seat")
            width = int(reference["combo_width"])
            if not selected[node] <= set(range(width)):
                raise SolverProfileError(f"intervention has invalid combo index at node {node}")
            for action, target_vector in enumerate(row["probabilities"]):
                source_vector = other["probabilities"][action]
                for combo in selected[node]:
                    target_vector[combo] = source_vector[combo]
    result["averaging"] = "declared"
    result["strategy_hash"] = canonical_profile_hash(result)
    return result


def exact_subset_values(
    manifest: dict[str, Any],
    reference: dict[str, Any],
    candidate: dict[str, Any],
    target_seat: int,
    groups: Mapping[str, Sequence[int]],
    ranges_text: tuple[str, str],
) -> dict[frozenset[str], tuple[float, float]]:
    """Enumerate all subsets of named intervention groups exactly."""
    # The candidate is bound to the reference by intervene_combos.
    validate_evaluation_context(manifest, reference, ranges_text)
    names = tuple(groups)
    if len(names) > 16:
        raise SolverProfileError("exact subset attribution is limited to 16 groups")
    node_sets = [tuple(int(node) for node in groups[name]) for name in names]
    if any(not values for values in node_sets):
        raise SolverProfileError("intervention groups must be nonempty")
    result: dict[frozenset[str], tuple[float, float]] = {}
    for count in range(len(names) + 1):
        for selected_names in itertools.combinations(names, count):
            selected = frozenset(selected_names)
            nodes = tuple(node for name in selected for node in groups[name])
            policy = intervene_nodes(reference, candidate, target_seat, nodes)
            result[selected] = exhaustive_pair_policy_values(manifest, policy, ranges_text)
    return result


def shapley_values(
    subset_values: Mapping[frozenset[str], tuple[float, float]],
    *,
    seat: int,
) -> dict[str, float]:
    """Return exact Shapley contributions to seat EV for a complete subset table."""
    if seat not in (0, 1):
        raise SolverProfileError("seat must be 0 or 1")
    if not subset_values:
        raise SolverProfileError("subset value table has no complete coalition")
    players = tuple(sorted(set().union(*subset_values.keys())))
    if len(subset_values) != 2 ** len(players):
        raise SolverProfileError("subset value table is incomplete")
    if not all(math.isfinite(value[seat]) for value in subset_values.values()):
        raise SolverProfileError("subset value table has a non-finite value")
    n = len(players)
    output: dict[str, float] = {}
    for player in players:
        contribution = 0.0
        others = [name for name in players if name != player]
        for count in range(n):
            weight = math.factorial(count) * math.factorial(n - count - 1) / math.factorial(n)
            for coalition in itertools.combinations(others, count):
                before = frozenset(coalition)
                after = before | {player}
                contribution += weight * (
                    subset_values[after][seat] - subset_values[before][seat]
                )
        output[player] = contribution
    return output


def interaction_delta(
    subset_values: Mapping[frozenset[str], tuple[float, float]],
    first: str,
    second: str,
    *,
    seat: int,
) -> float:
    """Two-factor interaction: V(A+B)-V(A)-V(B)+V(reference)."""
    if seat not in (0, 1):
        raise SolverProfileError("seat must be 0 or 1")
    return (subset_values[frozenset((first, second))][seat]
            - subset_values[frozenset((first,))][seat]
            - subset_values[frozenset((second,))][seat]
            + subset_values[frozenset()][seat])
