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


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    return _sha256(path.read_bytes())


def _json_digest(value: Any) -> str:
    return _sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode())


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
    for candidate_id, hero in candidates.items():
        matrix[candidate_id], combined_hashes[candidate_id] = {}, {}
        for model_id, opponent in opponent_models.items():
            joint = compose_one_seat_policy(hero, opponent, 0)
            _validate_pair(manifest, joint, ranges)
            value = exhaustive_pair_policy_values(manifest, joint, ranges)[1]
            _require(math.isfinite(value), "root EV is nonfinite")
            matrix[candidate_id][model_id] = value
            combined_hashes[candidate_id][model_id] = joint["strategy_hash"]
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
    # including the target solver and transferred-policy controls.
    deltas = {
        candidate_id: {
            model_id: matrix[candidate_id][model_id]
            - matrix["target_category_argmax"][model_id]
            for model_id in opponent_models
        }
        for candidate_id in matrix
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
            "signed candidate root EV minus target_category_argmax root EV, in chips"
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
    equivalence: list[list[str]] = []
    assigned: set[str] = set()
    for candidate in candidates:
        if candidate in assigned:
            continue
        group = [other for other in candidates
                 if all(abs(float(candidate_ev[candidate][model])
                            - float(candidate_ev[other][model])) <= tolerance
                        for model in model_ids)]
        if len(group) > 1:
            equivalence.append(group)
            assigned.update(group)
    return dominance, equivalence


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


def build_report(root: Any) -> dict[str, Any]:
    """Rebuild the historical experiment from checked-in frozen documents."""
    from opponent_robustness import build_finite_model_set
    from solver_profile_rows import parse_weighted_range

    manifest, target, mixed, argmax, transfer, ranges = load_fixture(root)
    models, _ = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    parsed_hero_range = parse_weighted_range(ranges[1], "range1")
    ordered_combos = ["".join(row["cards"]) for row in parsed_hero_range]
    candidates, provenance = build_hybrid_candidates(
        target, argmax, transfer, ordered_combos
    )
    existing = evaluate_existing_candidates(
        manifest, target, argmax, transfer, models, ranges
    )
    result = evaluate_hybrid_matrix(
        manifest, candidates, models, ranges, reference_candidates=existing
    )
    verify_baseline_rows(result, build_existing_matrix(
        manifest, target, argmax, transfer, models, ranges
    ))
    result["intervention_provenance"] = provenance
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
    manifest: dict[str, Any], target: dict[str, Any], argmax: dict[str, Any],
    transfer: dict[str, Any], models: Mapping[str, dict[str, Any]],
    ranges: tuple[str, str],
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

    candidates = evaluate_existing_candidates(manifest, target, argmax,
                                               transfer, models, ranges)
    return evaluate_finite_opponent_set(
        manifest, target, candidates, models, ranges
    )["candidate_ev_by_model_chips"]


def write_artifacts(root: Path, output_dir: Path) -> dict[str, Any]:
    """Persist deterministic hybrid policy, joint-profile, and EV documents."""
    from opponent_robustness import build_finite_model_set

    manifest, target, mixed, argmax, transfer, ranges = load_fixture(root)
    models, _ = build_finite_model_set(target, mixed, argmax, transfer, ranges)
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
    report["intervention_provenance"] = provenance
    report["source_policy_hashes"] = {
        "target_solver": target["strategy_hash"],
        "target_category_argmax": argmax["strategy_hash"],
        "certified_transfer": transfer["strategy_hash"],
    }
    report["model_policy_hashes"] = {
        key: value["strategy_hash"] for key, value in models.items()
    }
    report["model_set"] = list(models)
    report["source_file_sha256"] = {
        name: _file_sha256(root / relative)
        for name, relative in {
            "tree_manifest": "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json",
            "target_solver": "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-source-profile.json",
            "target_category_argmax": "research/strategy_generalization/results/fixed-opponent-plo4-v1/target-fit-made-category-argmax-profile.json",
            "certified_transfer": "research/strategy_generalization/results/fixed-opponent-plo4-v1/v4-profile0-to-v3-profile1-certified_transfer-profile.json",
            "historical_model_report": "research/strategy_generalization/results/opponent-robustness-v1.json",
        }.items()
    }
    report["native_certificates"] = {
        "status": "not_generated",
        "expected_count": len(candidates) * len(models),
        "certificate_contract": "pe-plo4-tree-certification/v1",
    }
    path = output_dir / "hybrid-policy-ev-matrix-v1.json"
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
    value = json.loads(path.read_text(encoding="utf-8"))
    _require(isinstance(value, dict), f"expected JSON object in {path}")
    return value


def write_registry_v2_hybrid_artifacts(
    root: Path, registry_v2_dir: Path, output_dir: Path
) -> dict[str, Any]:
    """Persist the same eight hybrids against all nine canonical v2 opponents."""
    from opponent_robustness import load_fixture
    from solver_profile_rows import parse_weighted_range

    manifest, target, _mixed, argmax, transfer, ranges = load_fixture(root)
    models, records = load_registry_v2_opponents(root, registry_v2_dir)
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
    report["schema"] = "pe-hybrid-policy-ev-matrix/v2"
    report["registry_revision"] = "v2"
    report["registry_source_matrix_sha256"] = hashlib.sha256(
        (registry_v2_dir / "matrix-report.json").read_bytes()
    ).hexdigest()
    report["opponent_registry_records"] = records
    report["model_policy_hashes"] = {
        key: value["strategy_hash"] for key, value in models.items()
    }
    report["model_set"] = list(models)
    report["intervention_provenance"] = provenance
    report["source_policy_hashes"] = {
        "target_solver": target["strategy_hash"],
        "target_category_argmax": argmax["strategy_hash"],
        "certified_transfer": transfer["strategy_hash"],
    }
    report["source_file_sha256"] = {
        name: _file_sha256(root / relative)
        for name, relative in {
            "tree_manifest": "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json",
            "target_solver": "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-source-profile.json",
            "target_category_argmax": "research/strategy_generalization/results/fixed-opponent-plo4-v1/target-fit-made-category-argmax-profile.json",
            "certified_transfer": "research/strategy_generalization/results/fixed-opponent-plo4-v1/v4-profile0-to-v3-profile1-certified_transfer-profile.json",
            "historical_model_report": "research/strategy_generalization/results/opponent-robustness-v1.json",
        }.items()
    }
    report["native_certificates"] = {"status": "not_generated",
                                       "expected_count": 8 * len(models)}
    (output_dir / "hybrid-policy-ev-matrix-v2.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return report
