"""Deterministic discovery and exact EV evaluation of bounded PLO4 hybrids.

This retrospective experiment composes three explicitly identified
decision-level changes from the target-fitted category argmax policy and the
certified transfer policy. It is an offline research tool and does not change
production solver defaults.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    exhaustive_pair_policy_values,
)
from native_process import NativeProcessError, strict_json
from opponent_robustness import load_fixture
from solver_profiles import SolverProfileError, _require, canonical_profile_hash

INTERVENTIONS = {
    "A": {"node": 0, "combo": 2, "hand": "AcAhKcKh",
          "from_action": "check", "to_action": "bet:0.5"},
    "B": {"node": 3, "combo": 0, "hand": "5c5d4h2c",
          "from_action": "fold", "to_action": "call"},
    "C": {"node": 3, "combo": 3, "hand": "9h9d7s7h",
          "from_action": "fold", "to_action": "call"},
}
SUBSETS = ("none", "A", "B", "C", "AB", "AC", "BC", "ABC")
FIXED_RANGE_TEXT = (
    "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
    "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
)
SOURCE_INPUT_PATHS = {
    "tree_manifest": (
        "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
        "plo4-solver-two-raise-1-tree-manifest.json"
    ),
    "target_solver": (
        "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
        "plo4-solver-two-raise-1-source-profile.json"
    ),
    "target_category_argmax": (
        "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
        "target-fit-made-category-argmax-profile.json"
    ),
    "certified_transfer": (
        "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
        "v4-profile0-to-v3-profile1-certified_transfer-profile.json"
    ),
    "historical_model_report": (
        "research/strategy_generalization/results/opponent-robustness-v1.json"
    ),
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    return _sha256(path.read_bytes())


def _source_file_hashes(root: Path) -> dict[str, str]:
    return {name: _file_sha256(root / relative)
            for name, relative in SOURCE_INPUT_PATHS.items()}


def _json_digest(value: Any) -> str:
    return _sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode())


def _historical_model_order(models: Mapping[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Keep the passive control last in the published historical matrix."""
    ordered = dict(models)
    passive = ordered.pop("check_call_passive_seat0")
    ordered["check_call_passive_seat0"] = passive
    return ordered


def _rows(profile: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    decisions = profile.get("decisions")
    _require(isinstance(decisions, list), "policy decisions must be a list")
    result = {int(row["node"]): row for row in decisions}
    _require(len(result) == len(decisions), "duplicate decision nodes")
    return result


def build_hybrid_candidates(
    target: dict[str, Any],
    category_argmax: dict[str, Any],
    transfer: dict[str, Any],
    ordered_combos: list[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Create all eight complete policies and verify the declared cell edits."""
    _require(len(ordered_combos) == int(target.get("combo_width", -1)),
             "ordered combo list does not match policy width")
    base = compose_one_seat_policy(target, category_argmax, 1)
    donor = compose_one_seat_policy(target, transfer, 1)
    base_rows, donor_rows = _rows(base), _rows(donor)
    for label, item in INTERVENTIONS.items():
        combo = int(item["combo"])
        _require(ordered_combos[combo] == item["hand"],
                 f"{label} ordered combo identity differs")
        node = int(item["node"])
        _require(node in base_rows and node in donor_rows, f"{label} node is absent")
        _require(int(base_rows[node]["player"]) == 1,
                 f"{label} does not belong to hero seat 1")
        _require(item["from_action"] in base_rows[node]["action_ids"] and
                 item["to_action"] in donor_rows[node]["action_ids"],
                 f"{label} action identity is missing")
        before = [row[combo] for row in base_rows[node]["probabilities"]]
        after = [row[combo] for row in donor_rows[node]["probabilities"]]
        from_index = base_rows[node]["action_ids"].index(item["from_action"])
        to_index = donor_rows[node]["action_ids"].index(item["to_action"])
        _require(len(before) == len(after) and before != after,
                 f"{label} has no changed donor decision")
        _require(before[from_index] > after[from_index] and
                 after[to_index] > before[to_index],
                 f"{label} donor direction differs from the declared intervention")
        _require(math.isclose(sum(before), 1.0, abs_tol=1e-9) and
                 math.isclose(sum(after), 1.0, abs_tol=1e-9),
                 f"{label} action probabilities are not normalized")

    candidates: dict[str, dict[str, Any]] = {}
    provenance: dict[str, Any] = {}
    for subset in SUBSETS:
        profile = copy.deepcopy(base)
        selected = set() if subset == "none" else set(subset)
        applied = []
        for label in sorted(selected):
            item = INTERVENTIONS[label]
            node, combo = int(item["node"]), int(item["combo"])
            dst, src = _rows(profile)[node], donor_rows[node]
            for action in range(len(dst["action_ids"])):
                dst["probabilities"][action][combo] = src["probabilities"][action][combo]
            applied.append({"id": label, **item})
        profile["strategy_hash"] = canonical_profile_hash(profile)
        candidates[subset] = profile
        provenance[subset] = {
            "schema": "pe-hybrid-policy-intervention/v1",
            "subset": subset,
            "reference_policy_hash": base["strategy_hash"],
            "donor_policy_hash": donor["strategy_hash"],
            "result_policy_hash": profile["strategy_hash"],
            "tree_hash": profile["tree_hash"],
            "ordered_range_hashes": profile["range_hashes"],
            "interventions": applied,
            "full_policy_document": profile,
        }
    return candidates, provenance


def _validate_pair(
    manifest: Mapping[str, Any], profile: Mapping[str, Any], ranges: tuple[str, str]
) -> None:
    _require(profile.get("tree_hash") == manifest.get("tree_hash"),
             "combined policy tree identity differs from manifest")
    _require(profile.get("range_hashes") == [entry["hash"] for entry in manifest["ranges"]],
             "combined policy ordered range identities differ from manifest")
    profile_board = profile.get("board", [])
    manifest_board = manifest.get("board", "")
    if isinstance(profile_board, list):
        profile_board = "".join(str(card) for card in profile_board)
    if isinstance(manifest_board, list):
        manifest_board = "".join(str(card) for card in manifest_board)
    _require(str(profile_board).replace(",", "") ==
             str(manifest_board).replace(",", ""),
             "combined policy board differs from manifest")
    _require(len(ranges) == 2, "exactly two ordered ranges are required")
    _require(ranges == FIXED_RANGE_TEXT,
             "hybrid experiment requires the frozen ordered fixture ranges")


def _policy_node_combo_reach_probability(
    manifest: Mapping[str, Any],
    profile: Mapping[str, Any],
    ranges_text: tuple[str, str],
    *,
    hero_seat: int,
) -> dict[str, dict[str, float]]:
    """Return normalized reach mass for every node and ordered hero combo.

    Reach integrates the declared independent weighted ranges over legal
    disjoint private-hand pairs and the complete fixed policy. It is a
    probability under that finite joint prior, not a row-count coverage
    measure.
    """
    from solver_profile_rows import parse_weighted_range

    _require(hero_seat in (0, 1), "hero seat must be 0 or 1")
    nodes = {int(node["id"]): node for node in manifest["nodes"]}
    _require(bool(nodes) and len(nodes) == len(manifest["nodes"]),
             "tree manifest has missing or duplicate nodes")
    policy = {int(row["node"]): row["probabilities"] for row in profile["decisions"]}
    _require(len(policy) == len(profile["decisions"]), "duplicate policy decision nodes")
    _require(set(policy) == {node_id for node_id, node in nodes.items()
                             if node.get("terminal") is not True},
             "complete policy decision nodes do not match the tree")
    ranges = [parse_weighted_range(ranges_text[seat], f"range{seat}")
              for seat in (0, 1)]
    for node_id, rows in policy.items():
        node = nodes[node_id]
        actor = int(node["player"])
        _require(actor in (0, 1), f"invalid player at node {node_id}")
        _require(bool(rows) and len(rows) == len(node["actions"])
                 and all(len(row) == len(ranges[actor]) for row in rows),
                 f"policy action dimensions differ at node {node_id}")
        for combo in range(len(ranges[actor])):
            probabilities = [float(row[combo]) for row in rows]
            _require(all(math.isfinite(p) and 0.0 <= p <= 1.0 for p in probabilities)
                     and math.isclose(sum(probabilities), 1.0, rel_tol=0.0, abs_tol=1e-9),
                     f"invalid action distribution at node {node_id}")
    joint_mass = 0.0
    for hand0 in ranges[0]:
        for hand1 in ranges[1]:
            if hand0["mask"] & hand1["mask"] == 0:
                joint_mass += float(hand0["weight"]) * float(hand1["weight"])
    _require(math.isfinite(joint_mass) and joint_mass > 0.0,
             "fixed-opponent ranges have zero compatible mass")

    indegree = {node_id: 0 for node_id in nodes}
    for node in nodes.values():
        for edge in node.get("actions", []):
            child = int(edge["child"])
            _require(child in nodes, "tree edge points to an absent node")
            indegree[child] += 1
    ready = sorted(node_id for node_id, degree in indegree.items() if degree == 0)
    order: list[int] = []
    while ready:
        node_id = ready.pop(0)
        order.append(node_id)
        for edge in nodes[node_id].get("actions", []):
            child = int(edge["child"])
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
                ready.sort()
    _require(len(order) == len(nodes), "tree manifest contains a cycle")
    roots = [node_id for node_id, node in nodes.items()
             if not any(int(edge["child"]) == node_id
                        for parent in nodes.values()
                        for edge in parent.get("actions", []))]
    _require(roots == [0], "tree must have the single root node 0")

    hero_combo_count = len(ranges[hero_seat])
    reached = {node_id: [0.0] * hero_combo_count for node_id in nodes}
    for combo0, hand0 in enumerate(ranges[0]):
        for combo1, hand1 in enumerate(ranges[1]):
            if hand0["mask"] & hand1["mask"]:
                continue
            prior = (float(hand0["weight"]) * float(hand1["weight"]) / joint_mass)
            hero_combo = combo0 if hero_seat == 0 else combo1
            pair_reach = {0: 1.0}
            for node_id in order:
                reach = pair_reach.get(node_id, 0.0)
                reached[node_id][hero_combo] += prior * reach
                node = nodes[node_id]
                if node.get("terminal") is True:
                    continue
                actor = int(node["player"])
                actor_combo = combo0 if actor == 0 else combo1
                action_rows = policy[node_id]
                _require(len(action_rows) == len(node["actions"]),
                         f"policy action count differs at node {node_id}")
                for action, edge in enumerate(node["actions"]):
                    probability = float(action_rows[action][actor_combo])
                    _require(math.isfinite(probability) and 0.0 <= probability <= 1.0,
                             f"invalid action probability at node {node_id}")
                    child = int(edge["child"])
                    pair_reach[child] = (pair_reach.get(child, 0.0)
                                         + reach * probability)
    return {
        str(node_id): {str(combo): value for combo, value in enumerate(values)}
        for node_id, values in reached.items()
    }


def evaluate_hybrid_matrix(
    manifest: dict[str, Any],
    candidates: Mapping[str, dict[str, Any]],
    opponent_models: Mapping[str, dict[str, Any]],
    ranges: tuple[str, str],
    *,
    reference_candidates: Mapping[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate every hero policy against every opponent via exact traversal."""
    _require(set(candidates) == set(SUBSETS), "candidate set must contain all eight subsets")
    _require(bool(opponent_models), "opponent set is empty")
    matrix: dict[str, dict[str, float]] = {}
    combined_hashes: dict[str, dict[str, str]] = {}
    attribution_by_candidate_model: dict[str, dict[str, dict[str, Any]]] = {}
    for candidate_id, hero in candidates.items():
        matrix[candidate_id], combined_hashes[candidate_id] = {}, {}
        attribution_by_candidate_model[candidate_id] = {}
        for model_id, opponent in opponent_models.items():
            joint = compose_one_seat_policy(hero, opponent, 0)
            _validate_pair(manifest, joint, ranges)
            value = exhaustive_pair_policy_values(manifest, joint, ranges)[1]
            _require(math.isfinite(value), "root EV is nonfinite")
            matrix[candidate_id][model_id] = value
            combined_hashes[candidate_id][model_id] = joint["strategy_hash"]
            attribution_by_candidate_model[candidate_id][model_id] = {
                "hero_seat": 1,
                "root_ev_chips": value,
                "intervention_reach_probability_by_node_and_hero_combo": (
                    _policy_node_combo_reach_probability(
                        manifest, joint, ranges, hero_seat=1
                    )
                ),
            }
    interaction: dict[str, dict[str, float]] = {}
    for model_id in opponent_models:
        v = {subset: matrix[subset][model_id] for subset in SUBSETS}
        interaction[model_id] = {
            "AB": v["AB"] - v["A"] - v["B"] + v["none"],
            "AC": v["AC"] - v["A"] - v["C"] + v["none"],
            "BC": v["BC"] - v["B"] - v["C"] + v["none"],
            "ABC": (v["ABC"] - v["AB"] - v["AC"] - v["BC"] +
                    v["A"] + v["B"] + v["C"] - v["none"]),
        }
    if reference_candidates:
        for candidate_id, profile in reference_candidates.items():
            matrix[candidate_id] = {}
            combined_hashes[candidate_id] = {}
            for model_id, opponent in opponent_models.items():
                joint = compose_one_seat_policy(profile, opponent, 0)
                _validate_pair(manifest, joint, ranges)
                matrix[candidate_id][model_id] = exhaustive_pair_policy_values(
                    manifest, joint, ranges
                )[1]
                combined_hashes[candidate_id][model_id] = joint["strategy_hash"]
    dominance, equivalence = summarize_candidate_economics(matrix, tuple(opponent_models))
    # Compute report deltas only after all reference controls have been added.
    # The target category argmax is the declared reference for every candidate,
    # including the target solver and transferred-policy controls. The controls
    # are optional: the no-intervention row is the same argmax policy at the
    # hero seat, so it is the reference when the argmax control is absent.
    reference_id, reference_label = (
        ("target_category_argmax", "target_category_argmax")
        if "target_category_argmax" in matrix
        else ("none", "no-intervention (none)")
    )
    deltas = {
        candidate_id: {
            model_id: matrix[candidate_id][model_id]
            - matrix[reference_id][model_id]
            for model_id in opponent_models
        }
        for candidate_id in matrix
    }
    for candidate_id, model_values in attribution_by_candidate_model.items():
        for model_id, model_record in model_values.items():
            model_record["overall_root_ev_delta_vs_none_chips"] = (
                matrix[candidate_id][model_id] - matrix["none"][model_id]
            )
            for intervention_id in (() if candidate_id == "none" else candidate_id):
                prior_subset = candidate_id.replace(intervention_id, "") or "none"
                model_record.setdefault("interventions", {})[intervention_id] = {
                    "intervention_node": INTERVENTIONS[intervention_id]["node"],
                    "ordered_hero_combo_index": INTERVENTIONS[intervention_id]["combo"],
                    "hero_hand": INTERVENTIONS[intervention_id]["hand"],
                    "reach_probability": model_record[
                        "intervention_reach_probability_by_node_and_hero_combo"
                    ][str(INTERVENTIONS[intervention_id]["node"])][
                        str(INTERVENTIONS[intervention_id]["combo"])
                    ],
                    "zero_reach": model_record[
                        "intervention_reach_probability_by_node_and_hero_combo"
                    ][str(INTERVENTIONS[intervention_id]["node"])][
                        str(INTERVENTIONS[intervention_id]["combo"])
                    ] == 0.0,
                    "marginal_root_ev_delta_chips": (
                        matrix[candidate_id][model_id] - matrix[prior_subset][model_id]
                    ),
                    "marginal_delta_semantics": (
                        "candidate root EV minus the same subset with this single "
                        "intervention reverted; other intervention cells are held fixed"
                    ),
                }
    return {
        "schema": "pe-hybrid-policy-ev-matrix/v1",
        "evaluation_kind": "retrospective_in_sample_fixed_policy_root_ev",
        "hero_seat": 1,
        "candidate_ev_by_model_chips": matrix,
        "intervention_count": {subset: (0 if subset == "none" else len(subset))
                               for subset in candidates},
        "combined_policy_hashes": combined_hashes,
        "delta_vs_argmax_chips": deltas,
        # Retained as a compatibility alias. Values are signed differences,
        # despite the legacy field name.
        "absolute_delta_vs_argmax_chips": deltas,
        "delta_semantics": (
            f"signed candidate root EV minus {reference_label} root EV, in chips"
        ),
        "report_correction": {
            "scope": "signed deltas and all-candidate finite-model dominance/equivalence",
            "root_evs_changed": False,
            "native_certificate_values_changed": False,
            "delta_count": sum(map(len, deltas.values())),
            "dominance_candidate_count": len(matrix),
        },
        "pair_and_three_way_interactions_chips": interaction,
        "weak_dominance": dominance,
        "finite_model_ev_equivalence_classes": equivalence,
        "candidate_coverage": {key: len(_rows(profile)) for key, profile in candidates.items()},
        "candidate_coverage_semantics": (
            "candidate_coverage is the number of serialized policy decision rows, "
            "not realized policy reach or eligible-hand mass"
        ),
        "intervention_attribution_by_candidate_model": attribution_by_candidate_model,
        "candidate_policy_hashes": {key: profile["strategy_hash"]
                                    for key, profile in candidates.items()},
        "manifest_hash": _json_digest(manifest),
        "ranges_sha256": [_sha256(value.encode()) for value in ranges],
    }


def summarize_candidate_economics(
    candidate_ev: Mapping[str, Mapping[str, float]], model_ids: tuple[str, ...],
    *, tolerance: float = 1e-10,
) -> tuple[list[dict[str, Any]], list[list[str]]]:
    """Compare every candidate over every declared model using fixed chip tolerance."""
    _require(bool(candidate_ev) and bool(model_ids), "candidate and model sets must be nonempty")
    _require(math.isfinite(tolerance) and tolerance >= 0, "invalid EV tolerance")
    candidates = tuple(candidate_ev)
    for candidate in candidates:
        _require(set(candidate_ev[candidate]) == set(model_ids),
                 f"candidate {candidate} does not cover the declared model set")
        _require(all(math.isfinite(float(candidate_ev[candidate][model])) for model in model_ids),
                 f"candidate {candidate} has nonfinite EV")
    dominance: list[dict[str, Any]] = []
    for left in candidates:
        for right in candidates:
            if left == right:
                continue
            diffs = {model: float(candidate_ev[left][model])
                     - float(candidate_ev[right][model]) for model in model_ids}
            if all(delta >= -tolerance for delta in diffs.values()):
                dominance.append({"dominant": left, "dominated": right,
                                  "strict_models": [model for model, delta in diffs.items()
                                                    if delta > tolerance]})
    # Tolerance-based closeness is not transitive. Form deterministic,
    # disjoint groups whose members are pairwise within the tolerance.
    groups: list[list[str]] = []
    for candidate in sorted(candidates):
        for group in groups:
            if all(abs(float(candidate_ev[candidate][model])
                       - float(candidate_ev[other][model])) <= tolerance
                   for other in group for model in model_ids):
                group.append(candidate)
                break
        else:
            groups.append([candidate])
    equivalence = [group for group in groups if len(group) > 1]
    return dominance, equivalence


def attach_intervention_attribution(
    report: Mapping[str, Any], provenance: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Bind reach and marginal EV attribution beside each intervention list."""
    by_candidate = report.get("intervention_attribution_by_candidate_model")
    _require(isinstance(by_candidate, dict), "intervention attribution is required")
    for candidate_id, details in provenance.items():
        candidate_attribution = by_candidate.get(candidate_id)
        _require(isinstance(candidate_attribution, dict),
                 f"intervention attribution is missing for {candidate_id}")
        details["attribution_by_model"] = candidate_attribution
    return provenance


def verify_baseline_rows(
    result: Mapping[str, Any],
    existing_matrix: Mapping[str, Mapping[str, float]],
    *,
    tolerance: float = 1e-9,
) -> None:
    """Ensure the no-intervention policy reproduces persisted argmax EVs."""
    observed = result["candidate_ev_by_model_chips"]["none"]
    expected = existing_matrix["target_category_argmax"]
    _require(set(observed) == set(expected), "baseline model IDs differ")
    for model_id, value in observed.items():
        if not math.isclose(value, float(expected[model_id]), rel_tol=0.0,
                            abs_tol=tolerance):
            raise SolverProfileError(f"baseline EV mismatch for {model_id}")


def verify_registry_v2_control_rows(
    result: Mapping[str, Any],
    registry_report: Mapping[str, Any],
    *,
    tolerance: float = 1e-9,
) -> None:
    """Bind the v2 hybrid controls to the independently certified source matrix."""
    candidate_ev = result.get("candidate_ev_by_model_chips")
    model_set = result.get("model_set")
    source = registry_report.get("candidate_by_opponent")
    _require(isinstance(candidate_ev, dict) and isinstance(model_set, list),
             "hybrid result matrix and model_set are required")
    _require(isinstance(source, dict), "registry source candidate matrix is required")
    controls = {
        "none": "target_category_argmax",
        "target_category_argmax": "target_category_argmax",
        "target_solver": "target_solver",
        "certified_transfer": "certified_transfer",
    }
    for candidate_id, source_candidate_id in controls.items():
        _require(candidate_id in candidate_ev,
                 f"hybrid control row is missing: {candidate_id}")
        source_row = source.get(source_candidate_id)
        _require(isinstance(source_row, dict),
                 f"registry source control row is missing: {source_candidate_id}")
        _require(set(candidate_ev[candidate_id]) == set(model_set),
                 f"hybrid control model set differs: {candidate_id}")
        _require(set(source_row) == set(model_set),
                 f"registry control model set differs: {source_candidate_id}")
        for model_id in model_set:
            cell = source_row[model_id]
            root_evs = cell.get("independent_python_root_ev_chips_by_seat")
            _require(isinstance(root_evs, list) and len(root_evs) == 2,
                     f"registry source EV vector is missing for {source_candidate_id}/{model_id}")
            expected = float(root_evs[1])
            observed = float(candidate_ev[candidate_id][model_id])
            _require(math.isfinite(expected) and math.isfinite(observed),
                     f"non-finite registry control EV for {candidate_id}/{model_id}")
            if not math.isclose(observed, expected, rel_tol=0.0, abs_tol=tolerance):
                raise SolverProfileError(
                    f"registry control EV mismatch for {candidate_id}/{model_id}"
                )


def build_hybrid_report_inputs(
    manifest: dict[str, Any],
    target: dict[str, Any],
    argmax: dict[str, Any],
    transfer: dict[str, Any],
    models: Mapping[str, dict[str, Any]],
    ranges: tuple[str, str],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Build candidates, evaluate all reference controls, and attach provenance."""
    from solver_profile_rows import parse_weighted_range

    hands = parse_weighted_range(ranges[1], "range1")
    candidates, provenance = build_hybrid_candidates(
        target, argmax, transfer, ["".join(row["cards"]) for row in hands]
    )
    report = evaluate_hybrid_matrix(
        manifest, candidates, models, ranges,
        reference_candidates={"target_solver": target,
                              "target_category_argmax": argmax,
                              "certified_transfer": transfer},
    )
    report["intervention_provenance"] = attach_intervention_attribution(
        report, provenance
    )
    report["model_set"] = list(models)
    report["model_policy_hashes"] = {
        key: value["strategy_hash"] for key, value in models.items()
    }
    return report, candidates


def build_report(root: Any) -> dict[str, Any]:
    """Rebuild the historical experiment from checked-in frozen documents."""
    from opponent_robustness import build_finite_model_set
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(root)
    models, _ = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    models = _historical_model_order(models)
    result, _ = build_hybrid_report_inputs(
        manifest, target, argmax, transfer, models, ranges
    )
    verify_baseline_rows(result, build_existing_matrix(
        manifest, target, argmax, transfer, models, ranges
    ))
    result["source_policy_hashes"] = {
        "target_solver": target["strategy_hash"],
        "target_category_argmax": argmax["strategy_hash"],
        "certified_transfer": transfer["strategy_hash"],
    }
    result["model_policy_hashes"] = {
        key: value["strategy_hash"] for key, value in models.items()
    }
    result["model_set"] = list(models)
    return result


def evaluate_existing_candidates(
    target: dict[str, Any], argmax: dict[str, Any], transfer: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Return complete seat-1 candidate policies for the control family."""
    return {"target_solver": target, "target_category_argmax": argmax,
            "certified_transfer": transfer}


def build_existing_matrix(
    manifest: dict[str, Any], target: dict[str, Any], argmax: dict[str, Any],
    transfer: dict[str, Any], models: Mapping[str, dict[str, Any]],
    ranges: tuple[str, str],
) -> dict[str, dict[str, float]]:
    """Recompute the original three candidates for the control comparison."""
    from opponent_robustness import evaluate_finite_opponent_set

    candidates = evaluate_existing_candidates(target, argmax, transfer)
    return evaluate_finite_opponent_set(
        manifest, target, candidates, models, ranges
    )["candidate_ev_by_model_chips"]


def write_artifacts(
    root: Path, output_dir: Path, *, generation: str = "v1"
) -> dict[str, Any]:
    """Persist deterministic hybrid policy, joint-profile, and EV documents."""
    from opponent_robustness import build_finite_model_set

    _require(generation in {"v1", "v3", "v4"},
             "supported hybrid artifact generations are v1, v3 and v4")

    manifest, target, mixed, argmax, transfer, ranges = load_fixture(root)
    models, _ = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    models = _historical_model_order(models)
    report, candidates = build_hybrid_report_inputs(
        manifest, target, argmax, transfer, models, ranges
    )
    provenance = report["intervention_provenance"]
    verify_baseline_rows(
        report,
        build_existing_matrix(manifest, target, argmax, transfer, models, ranges),
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    policy_dir = output_dir / "policies"
    combined_dir = output_dir / "combined-profiles"
    policy_dir.mkdir(exist_ok=True)
    combined_dir.mkdir(exist_ok=True)
    for candidate_id, profile in candidates.items():
        (policy_dir / f"hybrid-{candidate_id}.json").write_text(
            json.dumps(profile, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        provenance[candidate_id]["policy_document_path"] = str(
            (policy_dir / f"hybrid-{candidate_id}.json").relative_to(output_dir)
        )
        for model_id, opponent in models.items():
            joint = compose_one_seat_policy(profile, opponent, 0)
            filename = f"hybrid-{candidate_id}__vs__{model_id}.json"
            (combined_dir / filename).write_text(
                json.dumps(joint, indent=2, sort_keys=True, allow_nan=False) + "\n",
                encoding="utf-8",
            )
    report["source_policy_hashes"] = {
        "target_solver": target["strategy_hash"],
        "target_category_argmax": argmax["strategy_hash"],
        "certified_transfer": transfer["strategy_hash"],
    }
    report["model_policy_hashes"] = {
        key: value["strategy_hash"] for key, value in models.items()
    }
    report["model_set"] = list(models)
    report["source_file_sha256"] = _source_file_hashes(root)
    report["native_certificates"] = {
        "status": "not_generated",
        "expected_count": len(candidates) * len(models),
        "certificate_contract": "pe-plo4-tree-certification/v1",
    }
    report["schema"] = f"pe-hybrid-policy-ev-matrix/{generation}"
    report["artifact_generation"] = f"hybrid-policy-discovery-{generation}"
    path = output_dir / f"hybrid-policy-ev-matrix-{generation}.json"
    path.write_text(json.dumps(report, indent=2, sort_keys=True,
                               allow_nan=False) + "\n", encoding="utf-8")
    return report


def load_registry_v2_opponents(
    root: Path, registry_v2_dir: Path
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Reconstruct role-compatible v2 opponents and verify registry identities.

    The v2 pair files contain a composed policy. This function derives each
    opponent document from the target source metadata and the opponent seat's
    rows, preserving the original averaging field used by the registry hash.
    """
    from opponent_robustness import load_fixture

    manifest, target, _mixed, _argmax, _transfer, _ranges = load_fixture(root)
    historical = _read_json(
        root / "research/strategy_generalization/results/opponent-robustness-v1.json"
    )
    matrix_report = _read_json(registry_v2_dir / "matrix-report.json")
    _require(matrix_report.get("matrix_revision") == "v2",
             "registry matrix is not the canonical v2 generation")
    base_models = historical["opponent_model_policy_documents"]
    models: dict[str, dict[str, Any]] = {}
    records: dict[str, Any] = {}
    for record in matrix_report["opponent_set"]:
        source_id = str(record["model_id"])
        revision = str(record["revision"])
        model_id = source_id if revision == "v1" else f"{source_id}@{revision}"
        if revision == "v1":
            _require(source_id in base_models, f"historical v1 model is absent: {source_id}")
            profile = copy.deepcopy(base_models[source_id])
        else:
            _require(revision == "v2", f"unsupported opponent revision: {revision}")
            combined_path = (registry_v2_dir / "combined-profiles" /
                             f"target_solver__vs__{model_id}.json")
            combined = _read_json(combined_path)
            profile = copy.deepcopy(target)
            combined_rows, profile_rows = _rows(combined), _rows(profile)
            for node_id, dst in profile_rows.items():
                if int(dst["player"]) == 0:
                    _require(int(combined_rows[node_id]["player"]) == 0,
                             "canonical opponent actor seat changed")
                    dst["probabilities"] = copy.deepcopy(
                        combined_rows[node_id]["probabilities"]
                    )
            profile["strategy_hash"] = canonical_profile_hash(profile)
        _require(profile.get("tree_hash") == target.get("tree_hash") ==
                 manifest.get("tree_hash"), f"tree identity differs for {model_id}")
        expected_hash = record["full_policy_artifact_hash"]
        _require(profile.get("strategy_hash") == expected_hash,
                 f"registry full policy identity differs for {model_id}")
        models[model_id] = profile
        records[model_id] = record
    _require(len(models) == 9, "canonical registry v2 opponent set must have 9 models")
    return models, records


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return strict_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, NativeProcessError) as error:
        raise SolverProfileError("invalid hybrid input JSON") from error


def write_registry_v2_hybrid_artifacts(
    root: Path, registry_v2_dir: Path, output_dir: Path, *, generation: str = "v2"
) -> dict[str, Any]:
    """Persist the same eight hybrids against all nine canonical v2 opponents."""
    from opponent_robustness import load_fixture

    _require(generation in {"v2", "v3", "v4"},
             "supported registry hybrid generations are v2, v3 and v4")
    manifest, target, _mixed, argmax, transfer, ranges = load_fixture(root)
    models, records = load_registry_v2_opponents(root, registry_v2_dir)
    report, candidates = build_hybrid_report_inputs(
        manifest, target, argmax, transfer, models, ranges
    )
    verify_registry_v2_control_rows(
        report, _read_json(registry_v2_dir / "matrix-report.json")
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "policies").mkdir(exist_ok=True)
    (output_dir / "combined-profiles").mkdir(exist_ok=True)
    for candidate_id, profile in candidates.items():
        (output_dir / "policies" / f"hybrid-{candidate_id}.json").write_text(
            json.dumps(profile, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        for model_id, opponent in models.items():
            joint = compose_one_seat_policy(profile, opponent, 0)
            path = output_dir / "combined-profiles" / f"hybrid-{candidate_id}__vs__{model_id}.json"
            path.write_text(json.dumps(joint, indent=2, sort_keys=True,
                                       allow_nan=False) + "\n", encoding="utf-8")
    report["schema"] = f"pe-hybrid-policy-ev-matrix/{generation}"
    report["artifact_generation"] = f"hybrid-policy-discovery-{generation}-registry-v2"
    report["registry_revision"] = "v2"
    report["registry_source_matrix_sha256"] = hashlib.sha256(
        (registry_v2_dir / "matrix-report.json").read_bytes()
    ).hexdigest()
    report["opponent_registry_records"] = records
    report["model_policy_hashes"] = {
        key: value["strategy_hash"] for key, value in models.items()
    }
    report["model_set"] = list(models)
    report["source_policy_hashes"] = {
        "target_solver": target["strategy_hash"],
        "target_category_argmax": argmax["strategy_hash"],
        "certified_transfer": transfer["strategy_hash"],
    }
    report["source_file_sha256"] = _source_file_hashes(root)
    report["native_certificates"] = {"status": "not_generated",
                                       "expected_count": 8 * len(models)}
    (output_dir / f"hybrid-policy-ev-matrix-{generation}.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return report
