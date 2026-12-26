"""Exact bounded interventions between compatible frozen policies.

This module is an offline research helper. A policy intervention replaces only
the declared seat/node/combo cells from a donor policy, then recomputes root EV
by traversing the complete manifest with the declared weighted ranges.
"""

from __future__ import annotations

import copy
import hashlib
import struct
from collections.abc import Iterable, Mapping
from typing import Any

import solver_profile_rows as rows_export
from fixed_opponent_profile_eval import exhaustive_pair_policy_values
from solver_profiles import (
    _is_finite_number,
    _is_int,
    _require,
    canonical_profile_hash,
)


def _decision_map(profile: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    decisions = profile.get("decisions")
    _require(isinstance(decisions, list), "policy decisions must be a list")
    result = {int(row["node"]): row for row in decisions}
    _require(len(result) == len(decisions), "policy contains duplicate decision nodes")
    return result


def _validate_policy_probabilities(profile: Mapping[str, Any], label: str) -> None:
    """Reject malformed or non-stochastic rows before trusting a content hash."""
    width = profile.get("combo_width")
    _require(_is_int(width) and width > 0,
             f"{label} policy combo_width must be a positive integer")
    decisions = profile.get("decisions")
    _require(isinstance(decisions, list) and decisions,
             f"{label} policy decisions must be a non-empty list")
    for row_index, row in enumerate(decisions):
        _require(isinstance(row, dict),
                 f"{label} policy decision {row_index} must be an object")
        actions = row.get("action_ids")
        probabilities = row.get("probabilities")
        _require(isinstance(actions, list) and actions and
                 all(isinstance(action, str) for action in actions) and
                 len(set(actions)) == len(actions),
                 f"{label} policy decision {row_index} has invalid action ids")
        _require(isinstance(probabilities, list) and len(probabilities) == len(actions),
                 f"{label} policy decision {row_index} action probability rows differ")
        for vector in probabilities:
            _require(isinstance(vector, list) and len(vector) == width,
                     f"{label} policy decision {row_index} probability width differs")
            _require(all(_is_finite_number(value) and 0.0 <= float(value) <= 1.0
                         for value in vector),
                     f"{label} policy decision {row_index} has invalid probabilities")
        for combo in range(width):
            total = sum(float(probabilities[action][combo])
                        for action in range(len(actions)))
            _require(abs(total - 1.0) <= 1e-9,
                     f"{label} policy decision {row_index} combo {combo} is not normalized")


def _by_node(mapping: Mapping[Any, Any] | None) -> dict[int, Any] | None:
    """Key a per-node selector by integer node ID, including JSON string keys."""
    if mapping is None:
        return None
    result = {int(node): value for node, value in mapping.items()}
    _require(len(result) == len(mapping), "per-node selector repeats a node")
    return result


def validate_evaluation_context(manifest: Mapping[str, Any],
                                baseline: Mapping[str, Any],
                                ranges: tuple[str, str]) -> None:
    """Require the tree, board and ordered ranges the policy was built for."""
    _require(manifest.get("tree_hash") == baseline.get("tree_hash"),
             "evaluation manifest tree differs from policy context")
    board = manifest.get("board")
    _require(isinstance(board, str) and
             sorted(board.split(",")) == sorted(baseline.get("board", [])),
             "evaluation manifest board differs from policy context")
    _require(manifest.get("ranges") is not None and
             [entry.get("hash") for entry in manifest["ranges"]] == baseline.get("range_hashes"),
             "evaluation manifest ordered ranges differ from policy context")
    _require(isinstance(ranges, tuple) and len(ranges) == 2 and
             all(isinstance(value, str) and value.strip() for value in ranges),
             "evaluation weighted ranges are invalid")
    supplied_range_hashes = [_weighted_range_hash(value, f"range{seat}")
                             for seat, value in enumerate(ranges)]
    _require(supplied_range_hashes == baseline.get("range_hashes"),
             "supplied ordered weighted ranges differ from policy context")


def _weighted_range_hash(range_text: str, label: str) -> str:
    """Mirror the native PLO4 canonical weighted-range identity."""
    combos = rows_export.parse_weighted_range(range_text, label)
    ranks = "23456789TJQKA"
    suits = "cdhs"
    canonical = [f"pe-plo4-weighted-range/v1|{len(combos)}|"]
    for combo in combos:
        card_ids = []
        for card in combo["cards"]:
            card_ids.append(ranks.index(card[0]) + 13 * suits.index(card[1]))
        bits = struct.unpack("<Q", struct.pack("<d", combo["weight"]))[0]
        canonical.append("[" + ",".join(map(str, sorted(card_ids))) + "]:" +
                         f"{bits:016x};")
    return "sha256:" + hashlib.sha256("".join(canonical).encode()).hexdigest()


def intervene_policy(
    reference: dict[str, Any],
    donor: dict[str, Any],
    *,
    seat: int,
    nodes: Iterable[int] | None = None,
    combos_by_node: Mapping[int, Iterable[int]] | None = None,
    categories_by_node: Mapping[int, Iterable[int]] | None = None,
    made_categories_by_node: Mapping[int, Iterable[int]] | None = None,
    intervention_id: str = "policy-intervention",
    direction: str = "reference_to_donor",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return a policy with explicit donor cells and a reproducible manifest.

    `nodes` selects all combos at each node. `combos_by_node` narrows the
    replacement to listed combo indices. `made_categories_by_node` narrows by
    per-node combo category using `categories_by_node`. If both combo and
    category selectors are supplied, their intersection is used.
    """
    _require(seat in (0, 1), "seat must be 0 or 1")
    _require(direction in {"reference_to_donor", "donor_to_reference"},
             "unsupported intervention direction")
    _validate_policy_probabilities(reference, "reference")
    _validate_policy_probabilities(donor, "donor")
    _require(reference.get("strategy_hash") == canonical_profile_hash(reference),
             "reference policy hash is stale or invalid")
    _require(donor.get("strategy_hash") == canonical_profile_hash(donor),
             "donor policy hash is stale or invalid")
    for field in ("tree_hash", "range_hashes", "board", "combo_width"):
        _require(reference.get(field) == donor.get(field),
                 f"intervention policies have different {field}")
    base, source = (reference, donor) if direction == "reference_to_donor" else (donor, reference)
    base_nodes, source_nodes = _decision_map(base), _decision_map(source)
    _require(set(base_nodes) == set(source_nodes), "intervention node coverage differs")
    combos_by_node = _by_node(combos_by_node)
    categories_by_node = _by_node(categories_by_node)
    made_categories_by_node = _by_node(made_categories_by_node)
    selector_maps = [mapping for mapping in (combos_by_node, made_categories_by_node)
                     if mapping is not None]
    selector_nodes = set().union(*(set(mapping) for mapping in selector_maps))
    selected_nodes = (selector_nodes if nodes is None and selector_maps else
                      set(base_nodes) if nodes is None else {int(node) for node in nodes})
    if nodes is not None and selector_maps:
        _require(selector_nodes <= selected_nodes,
                 "per-node selectors contain nodes outside explicit node selection")
    if (made_categories_by_node is not None and categories_by_node is not None):
        _require(set(map(int, made_categories_by_node)) <= set(map(int, categories_by_node)),
                 "category map contains no mapping for selected nodes")
    _require(bool(selected_nodes) and selected_nodes <= set(base_nodes),
             "intervention selects no nodes or an unknown node")
    width = int(base["combo_width"])
    result = copy.deepcopy(base)
    applied: list[dict[str, Any]] = []
    for node_id in sorted(selected_nodes):
        ref, src = base_nodes[node_id], source_nodes[node_id]
        _require(ref["player"] == src["player"] and ref["path"] == src["path"] and
                 ref["action_ids"] == src["action_ids"],
                 f"intervention semantics differ at node {node_id}")
        if int(ref["player"]) != seat:
            continue
        combo_set = (set(range(width)) if combos_by_node is None or node_id not in combos_by_node
                     else {int(combo) for combo in combos_by_node[node_id]})
        _require(combo_set <= set(range(width)), f"invalid combo index at node {node_id}")
        category_set = (None if made_categories_by_node is None or
                        node_id not in made_categories_by_node else
                        {int(cat) for cat in made_categories_by_node[node_id]})
        if category_set is not None:
            _require(categories_by_node is not None and node_id in categories_by_node,
                     f"missing category map at node {node_id}")
            category_map = list(categories_by_node[node_id])
            _require(len(category_map) == width, f"category map width differs at node {node_id}")
            combo_set &= {index for index, category in enumerate(category_map)
                          if int(category) in category_set}
        _require(bool(combo_set), f"intervention selects no combos at node {node_id}")
        for action_index in range(len(ref["action_ids"])):
            for combo in combo_set:
                result_row = next(row for row in result["decisions"]
                                  if int(row["node"]) == node_id)
                result_row["probabilities"][action_index][combo] = \
                    float(src["probabilities"][action_index][combo])
        applied.append({"node": node_id, "combos": sorted(combo_set)})
    _require(bool(applied), "intervention does not target the selected seat")
    if nodes is not None or selector_maps:
        _require(len(applied) == len(selected_nodes),
                 "explicitly selected node is not controlled by the selected seat")
    # Any edited strategy is an explicit declared policy, not the solver's
    # original average. Set provenance before hashing the resulting profile.
    result["averaging"] = "declared"
    result["strategy_hash"] = canonical_profile_hash(result)
    manifest = {
        "schema": "pe-policy-intervention/v1",
        "intervention_id": intervention_id,
        "direction": direction,
        "seat": seat,
        "reference_policy_hash": reference["strategy_hash"],
        "donor_policy_hash": donor["strategy_hash"],
        "base_policy_hash": base["strategy_hash"],
        "replaced_policy_hash": source["strategy_hash"],
        "result_policy_hash": result["strategy_hash"],
        "tree_hash": base["tree_hash"],
        "selected_nodes": applied,
        "resulting_policy": result,
    }
    return result, manifest


def evaluate_intervention(
    manifest: dict[str, Any],
    reference: dict[str, Any],
    donor: dict[str, Any],
    ranges: tuple[str, str],
    **selection: Any,
) -> dict[str, Any]:
    """Evaluate exact root EV and signed intervention delta against reference."""
    modified, record = intervene_policy(reference, donor, **selection)
    baseline = reference if selection.get("direction", "reference_to_donor") == \
        "reference_to_donor" else donor
    validate_evaluation_context(manifest, baseline, ranges)
    baseline_values = exhaustive_pair_policy_values(manifest, baseline, ranges)
    reference_values = (baseline_values if baseline is reference else
                        exhaustive_pair_policy_values(manifest, reference, ranges))
    donor_values = (baseline_values if baseline is donor else
                    exhaustive_pair_policy_values(manifest, donor, ranges))
    intervention_values = exhaustive_pair_policy_values(manifest, modified, ranges)
    seat = int(selection["seat"])
    return {
        **record,
        "baseline_policy_hash": baseline["strategy_hash"],
        "baseline_root_ev_chips": baseline_values[seat],
        "reference_root_ev_chips": reference_values[seat],
        "donor_root_ev_chips": donor_values[seat],
        "intervention_root_ev_chips": intervention_values[seat],
        "signed_root_ev_delta_chips": intervention_values[seat] - baseline_values[seat],
        "all_seat_root_values_reference": reference_values,
        "all_seat_root_values_donor": donor_values,
        "all_seat_root_values_baseline": baseline_values,
        "all_seat_root_values_intervention": intervention_values,
    }


def two_intervention_interaction(
    reference_value: float,
    value_a: float,
    value_b: float,
    value_ab: float,
) -> float:
    """Return exact discrete second difference for two interventions."""
    return value_ab - value_a - value_b + reference_value
