"""Finite-set fixed-opponent robustness for compatible frozen PLO4 policies.

This is an offline research evaluator. It does not claim safety against every
legal opponent: its model set consists only of named persisted policies and
explicitly constructed stress perturbations.
"""

from __future__ import annotations

import argparse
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
from native_certificate_contract import (
    CertificateContractError,
    validate_native_plo4_certificate,
)
from opponent_model_registry import reference_for_policy_hash, resolve_registry_ref
from solver_profile_rows import parse_weighted_range
from solver_profiles import SolverProfileError, canonical_profile_hash

_MODEL_KINDS = {
    "target_solver_seat0": "persisted_policy",
    "target_mixed_fit_seat0": "persisted_policy",
    "target_category_argmax_seat0": "persisted_policy",
    "certified_transfer_seat0": "persisted_policy",
    "overfold_stress_seat0": "constructed_stress_policy",
    "underfold_stress_seat0": "constructed_stress_policy",
    "same_aggregate_different_combo_seat0": "constructed_policy",
    "check_call_passive_seat0": "constructed_policy",
    "target_solver_seat1": "persisted_policy",
    "target_mixed_fit_seat1": "persisted_policy",
    "target_category_argmax_seat1": "persisted_policy",
    "certified_transfer_seat1": "persisted_policy",
    "overfold_stress_seat1": "constructed_stress_policy",
    "underfold_stress_seat1": "constructed_stress_policy",
    "check_call_passive_seat1": "constructed_policy",
}

_REGISTRY_ARTIFACT = "research/strategy_generalization/results/opponent-model-registry-v1.json"


def _validate_profile(profile: dict[str, Any], reference: dict[str, Any], label: str) -> None:
    if profile.get("strategy_hash") != canonical_profile_hash(profile):
        raise SolverProfileError(f"{label} policy hash is stale")
    for field in ("tree_hash", "range_hashes", "board", "combo_width"):
        if profile.get(field) != reference.get(field):
            raise SolverProfileError(f"{label} policy {field} differs")
    expected = {int(row["node"]): row for row in reference["decisions"]}
    actual = {int(row["node"]): row for row in profile["decisions"]}
    if (len(expected) != len(reference["decisions"])
            or len(actual) != len(profile["decisions"])):
        raise SolverProfileError(f"{label} policy repeats a decision node")
    if set(expected) != set(actual):
        raise SolverProfileError(f"{label} policy node coverage differs")
    for node, ref in expected.items():
        row = actual[node]
        if (row["player"], row["path"], row["action_ids"]) != (
            ref["player"], ref["path"], ref["action_ids"]
        ):
            raise SolverProfileError(f"{label} policy semantics differ at node {node}")
        if len(row["probabilities"]) != len(row["action_ids"]):
            raise SolverProfileError(f"{label} policy action shape differs at node {node}")
        for combo in range(int(profile["combo_width"])):
            values = [float(vector[combo]) for vector in row["probabilities"]]
            if (not all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in values)
                    or abs(sum(values) - 1.0) > 1e-9):
                raise SolverProfileError(f"{label} policy probabilities invalid at node {node}")


def _fold_scaled_policy(
    profile: dict[str, Any], seat: int, *, multiplier: float, model_id: str
) -> dict[str, Any]:
    """Construct an explicit misspecification stress model by scaling folds."""
    if not math.isfinite(multiplier) or multiplier < 0.0:
        raise ValueError("fold multiplier must be finite and nonnegative")
    result = copy.deepcopy(profile)
    for row in result["decisions"]:
        if int(row["player"]) != seat or "fold" not in row["action_ids"]:
            continue
        fold_index = row["action_ids"].index("fold")
        for combo in range(int(result["combo_width"])):
            old_fold = float(row["probabilities"][fold_index][combo])
            new_fold = min(1.0, old_fold * multiplier)
            nonfold = 1.0 - old_fold
            row["probabilities"][fold_index][combo] = new_fold
            if nonfold <= 1e-15:
                for action in range(len(row["action_ids"])):
                    if action != fold_index:
                        row["probabilities"][action][combo] = 0.0
            else:
                factor = (1.0 - new_fold) / nonfold
                for action in range(len(row["action_ids"])):
                    if action != fold_index:
                        row["probabilities"][action][combo] *= factor
    result["strategy_hash"] = canonical_profile_hash(result)
    return result


def _aggregate_preserving_policy(
    profile: dict[str, Any], seat: int, ranges_text: tuple[str, str], *,
    node_id: int, first_combo: int, second_combo: int, delta: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Shift fold/call mass between combos while preserving weighted totals."""
    result = copy.deepcopy(profile)
    ranges = [parse_weighted_range(text, f"range{index}")
              for index, text in enumerate(ranges_text)]
    row = next(item for item in result["decisions"] if int(item["node"]) == node_id)
    if int(row["player"]) != seat or "fold" not in row["action_ids"] or "call" not in row["action_ids"]:
        raise SolverProfileError("selected node must be an acting-seat fold/call decision")
    if not (0 <= first_combo < int(result["combo_width"]) and
            0 <= second_combo < int(result["combo_width"]) and first_combo != second_combo):
        raise ValueError("aggregate-preserving combo indices are invalid")
    weights = [float(hand["weight"]) for hand in ranges[seat]]
    ratio = weights[first_combo] / weights[second_combo]
    fold_index, call_index = row["action_ids"].index("fold"), row["action_ids"].index("call")
    call_first = float(row["probabilities"][call_index][first_combo])
    fold_second = float(row["probabilities"][fold_index][second_combo])
    _require_delta = min(call_first, fold_second / ratio)
    if delta <= 0.0 or delta > _require_delta:
        raise ValueError("delta exceeds available fold/call mass")
    row["probabilities"][fold_index][first_combo] += delta
    row["probabilities"][call_index][first_combo] -= delta
    row["probabilities"][fold_index][second_combo] -= ratio * delta
    row["probabilities"][call_index][second_combo] += ratio * delta
    result["strategy_hash"] = canonical_profile_hash(result)
    original = next(item for item in profile["decisions"] if int(item["node"]) == node_id)
    before = [sum(weights[c] * float(original["probabilities"][action][c])
                  for c in range(len(weights)))
              for action in range(len(row["action_ids"]))]
    after = [sum(weights[c] * float(row["probabilities"][action][c])
                 for c in range(len(weights)))
             for action in range(len(row["action_ids"]))]
    metadata = {"node": node_id, "combo_indices": [first_combo, second_combo],
                "delta": delta, "action_ids": row["action_ids"],
                "weighted_action_mass_before": before,
                "weighted_action_mass_after": after}
    return result, metadata


def _check_call_passive_policy(profile: dict[str, Any], seat: int) -> dict[str, Any]:
    """Deterministic opponent that checks, otherwise calls and never raises."""
    result = copy.deepcopy(profile)
    for row in result["decisions"]:
        if int(row["player"]) != seat:
            continue
        actions = row["action_ids"]
        preferred = ("check" if "check" in actions else
                     "call" if "call" in actions else
                     "call-all-in" if "call-all-in" in actions else None)
        if preferred is None:
            raise SolverProfileError(
                f"check_call_passive cannot act at node {row['node']}: no check or call action"
            )
        chosen = actions.index(preferred)
        for action_index, vector in enumerate(row["probabilities"]):
            for combo in range(int(result["combo_width"])):
                vector[combo] = 1.0 if action_index == chosen else 0.0
    result["strategy_hash"] = canonical_profile_hash(result)
    return result


def build_finite_model_set(
    reference: dict[str, Any],
    mixed: dict[str, Any],
    category_argmax: dict[str, Any],
    transfer: dict[str, Any],
    ranges_text: tuple[str, str],
    *, seat: int = 0, registry: Mapping[str, Any] | None = None,
    aggregate_revision: str = "v1",
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Build target-solver, fitted, transfer and explicit stress policies."""
    for label, profile in (("target_solver", reference), ("target_mixed", mixed),
                           ("target_category_argmax", category_argmax),
                           ("certified_transfer", transfer)):
        _validate_profile(profile, reference, label)
    if seat not in (0, 1):
        raise ValueError("seat must be 0 or 1")
    overfold = _fold_scaled_policy(reference, seat, multiplier=1.5, model_id="overfold_stress")
    underfold = _fold_scaled_policy(reference, seat, multiplier=0.5, model_id="underfold_stress")
    if registry is None:
        registry_path = Path(__file__).parent / "results" / "opponent-model-registry-v1.json"
        registry = json.loads(registry_path.read_text())
    registry_ref = None
    same_aggregate = None
    metadata = {"registry_status": "UNSUPPORTED_PENDING_REGISTRY_REVISION"}
    if seat == 0:
        registry_ref = {
            "model_id": "same_aggregate_different_combo_seat0",
            "revision": aggregate_revision,
        }
        entry = resolve_registry_ref(registry, registry_ref)
        parameters = entry["parameters"]
        same_aggregate, metadata = _aggregate_preserving_policy(
            reference, seat, ranges_text, node_id=int(parameters["node_id"]),
            first_combo=int(parameters["combo_indices"][0]),
            second_combo=int(parameters["combo_indices"][1]),
            delta=float(entry["effective_perturbation"] if entry["effective_perturbation"] is not None
                        else entry["requested_perturbation"]),
        )
        if same_aggregate["strategy_hash"] != entry["full_policy_artifact_hash"]:
            raise SolverProfileError("registry policy does not match regenerated aggregate model")
    passive = _check_call_passive_policy(reference, seat)
    suffix = f"seat{seat}"
    models = {
        f"target_solver_{suffix}": reference,
        f"target_mixed_fit_{suffix}": mixed,
        f"target_category_argmax_{suffix}": category_argmax,
        f"certified_transfer_{suffix}": transfer,
        f"overfold_stress_{suffix}": overfold,
        f"underfold_stress_{suffix}": underfold,
        f"check_call_passive_{suffix}": passive,
    }
    if same_aggregate is not None:
        models[f"same_aggregate_different_combo_{suffix}"] = same_aggregate
        metadata["registry_ref"] = registry_ref
    return models, metadata


def evaluate_finite_opponent_set(
    manifest: dict[str, Any],
    reference: dict[str, Any],
    candidate_profiles: Mapping[str, dict[str, Any]],
    opponent_models: Mapping[str, dict[str, Any]],
    ranges_text: tuple[str, str],
    *,
    hero_seat: int = 1,
    nominal_model: str = "target_solver_seat0",
) -> dict[str, Any]:
    """Evaluate candidate hero policies against every declared finite model."""
    if hero_seat not in (0, 1) or nominal_model not in opponent_models:
        raise SolverProfileError("invalid hero seat or missing nominal model")
    unknown_models = set(opponent_models) - set(_MODEL_KINDS)
    if unknown_models:
        raise SolverProfileError(
            f"opponent model provenance is undeclared: {sorted(unknown_models)}"
        )
    # A model that replaces the hero's own seat would silently equal the reference.
    hero_side = sorted(model_id for model_id in opponent_models
                       if not model_id.endswith(f"_seat{1 - hero_seat}"))
    if hero_side:
        raise SolverProfileError(f"opponent models do not act for the opponent seat: {hero_side}")
    if "target_solver" not in candidate_profiles:
        raise SolverProfileError("candidate set lacks the target_solver baseline")
    for label, model in opponent_models.items():
        _validate_profile(model, reference, label)
    result_rows: dict[str, dict[str, float]] = {}
    for candidate_id, candidate in candidate_profiles.items():
        _validate_profile(candidate, reference, candidate_id)
        result_rows[candidate_id] = {}
        for model_id, model in opponent_models.items():
            hero_policy = compose_one_seat_policy(reference, candidate, hero_seat)
            joint = compose_one_seat_policy(hero_policy, model, 1 - hero_seat)
            result_rows[candidate_id][model_id] = exhaustive_pair_policy_values(
                manifest, joint, ranges_text
            )[hero_seat]
    nominal = {key: values[nominal_model] for key, values in result_rows.items()}
    worst = {key: min(values.values()) for key, values in result_rows.items()}
    worst_model = {key: min(values, key=values.get) for key, values in result_rows.items()}
    reference_by_model = result_rows["target_solver"]
    deltas = {candidate: {model: value - reference_by_model[model]
                          for model, value in values.items()}
              for candidate, values in result_rows.items()}
    rankings = {model: sorted(result_rows, key=lambda candidate: result_rows[candidate][model],
                              reverse=True)
                for model in opponent_models}
    return {
        "schema": "pe-finite-opponent-robustness/v1",
        "hero_seat": hero_seat,
        "nominal_model": nominal_model,
        "finite_model_set_only": True,
        "candidate_ev_by_model_chips": result_rows,
        "nominal_ev_chips": nominal,
        "worst_case_ev_chips": worst,
        "worst_case_model": worst_model,
        "delta_vs_target_solver_candidate_by_model_chips": deltas,
        "maximum_downside_vs_target_solver_chips": {
            candidate: min(model_deltas.values())
            for candidate, model_deltas in deltas.items()
        },
        "coverage": {
            candidate: {"decision_nodes": len(profile["decisions"]),
                        "combo_columns": sum(
                            int(profile["combo_width"]) for _ in profile["decisions"]
                        ),
                        "complete": True}
            for candidate, profile in candidate_profiles.items()
        },
        "ranking_by_model": rankings,
        "ranking_reversals": _ranking_reversals(result_rows),
        "ranking_tie_transitions": _ranking_tie_transitions(result_rows),
        "model_provenance": {
            model_id: {"policy_hash": policy["strategy_hash"],
                       "model_kind": _MODEL_KINDS[model_id]}
            for model_id, policy in opponent_models.items()
        },
        "limitations": [
            "The stress policies are explicit modifications of persisted target policies, not observed held-out opponents.",
            "Worst case is over this finite declared model set only, not over all legal opponent strategies.",
            "No statistical uncertainty or population guarantee is estimated from these deterministic fixtures.",
        ],
    }


def write_combined_profile_documents(root: Path, destination: Path) -> int:
    """Write every combined candidate/model profile for native CLI checks."""
    _manifest, target, _mixed, argmax, transfer, ranges = load_fixture(root)
    registry = json.loads((root / _REGISTRY_ARTIFACT).read_text(encoding="utf-8"))
    models, _aggregate_check = build_finite_model_set(
        target,
        _mixed,
        argmax,
        transfer,
        ranges,
        registry=registry,
    )
    candidates = {
        "target_solver": target,
        "target_category_argmax": argmax,
        "certified_transfer": transfer,
    }
    destination.mkdir(parents=True, exist_ok=True)
    for candidate_id, candidate in candidates.items():
        for model_id, model in models.items():
            hero = compose_one_seat_policy(target, candidate, 1)
            joint = compose_one_seat_policy(hero, model, 0)
            profile_id = f"{candidate_id}__vs__{model_id}"
            (destination / f"{profile_id}.json").write_text(
                json.dumps(joint, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
    return len(candidates) * len(models)


def verify_native_certificate_documents(artifact_path: Path, certificates_dir: Path) -> dict[str, Any]:
    """Verify saved native JSON outputs against all persisted candidate/model pairs."""
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    expected = artifact["native_certification"]["profiles"]
    # The ledger cannot define its own completeness: it must cover exactly the
    # published matrix, and agree with it cell by cell.
    matrix = artifact.get("candidate_ev_by_model_chips")
    cells = {
        f"{candidate_id}__vs__{model_id}": value
        for candidate_id, row in (matrix.items() if isinstance(matrix, Mapping) else ())
        for model_id, value in (row.items() if isinstance(row, Mapping) else ())
    }
    if not expected and not cells:
        raise SolverProfileError("persisted native ledger declares no certificates")
    if not cells or not isinstance(expected, Mapping) or set(expected) != set(cells):
        raise SolverProfileError("native ledger does not cover every candidate and model of the EV matrix")
    for profile_id, record in expected.items():
        if record.get("python_hero_root_ev_chips") != cells[profile_id]:
            raise SolverProfileError(f"published EV matrix differs from the native ledger for {profile_id}")
    verified = 0
    maximum_delta = 0.0
    for profile_id, record in expected.items():
        certificate_path = certificates_dir / f"{profile_id}.json"
        certificate = json.loads(certificate_path.read_text(encoding="utf-8"))
        try:
            checked = validate_native_plo4_certificate(
                certificate,
                expected_tree_hash=artifact["target_context"]["tree_hash"],
                expected_strategy_hash=record["combined_policy_hash"],
                expected_range_hashes=artifact["target_context"]["range_hashes"],
                expected_board=artifact["target_context"]["board"],
                expected_root_ev_chips=[None, record["python_hero_root_ev_chips"]],
                comparison_tolerance_chips=artifact["native_certification"]["comparison_tolerance_chips"],
            )
        except (CertificateContractError, KeyError, TypeError) as error:
            raise SolverProfileError(f"native certificate mismatch for {profile_id}: {error}") from error
        native_value = checked["policy_value_chips"][1]
        delta = abs(native_value - float(record["python_hero_root_ev_chips"]))
        maximum_delta = max(maximum_delta, delta)
        verified += 1
    if verified != int(artifact["native_certification"]["combined_profile_count"]):
        raise SolverProfileError(
            f"expected {artifact['native_certification']['combined_profile_count']} native certificates, found {verified}"
        )
    return {"status": "VERIFIED", "profile_count": verified,
            "max_abs_python_vs_native_root_delta_chips": maximum_delta}


def _persisted_native_ledger(
    root: Path,
    target: dict[str, Any],
    candidates: Mapping[str, dict[str, Any]],
    models: Mapping[str, dict[str, Any]],
    python_values: Mapping[str, Mapping[str, float]],
) -> dict[str, Any]:
    ledger_path = root / "research/strategy_generalization/results/opponent-robustness-v1.json"
    previous = json.loads(ledger_path.read_text(encoding="utf-8"))["native_certification"]
    ledger = copy.deepcopy(previous)
    if ledger.get("manifest_path") != (
            "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
            "plo4-solver-two-raise-1-tree-manifest.json"):
        raise SolverProfileError("persisted native ledger uses a different tree manifest")
    tolerance = float(ledger["comparison_tolerance_chips"])
    if not math.isfinite(tolerance) or tolerance <= 0.0:
        raise SolverProfileError("persisted native ledger has an invalid comparison tolerance")
    certifier_path = root / "build-economic/tools/pe-plo4-certify"
    if not certifier_path.is_file():
        raise SolverProfileError(
            f"native certifier binary is unavailable for provenance refresh: {certifier_path}"
        )
    certifier_sha256 = hashlib.sha256(certifier_path.read_bytes()).hexdigest()
    expected_ids = set()
    maximum_delta = 0.0
    ledger["profiles"] = {}
    certificate_dir = root / "research/strategy_generalization/results/opponent-robustness-v1/native-certificates"
    for candidate_id, candidate in candidates.items():
        for model_id, model in models.items():
            combined_id = f"{candidate_id}__vs__{model_id}"
            expected_ids.add(combined_id)
            hero = compose_one_seat_policy(target, candidate, 1)
            joint = compose_one_seat_policy(hero, model, 0)
            certificate = json.loads((certificate_dir / f"{combined_id}.json").read_text(encoding="utf-8"))
            try:
                checked = validate_native_plo4_certificate(
                    certificate,
                    expected_tree_hash=target["tree_hash"],
                    expected_strategy_hash=joint["strategy_hash"],
                    expected_range_hashes=target["range_hashes"],
                    expected_board=target["board"],
                    expected_root_ev_chips=[None, python_values[candidate_id][model_id]],
                    comparison_tolerance_chips=tolerance,
                )
            except CertificateContractError as error:
                raise SolverProfileError(f"persisted certificate does not match {combined_id}: {error}") from error
            native_root = checked["policy_value_chips"]
            delta = abs(float(native_root[1]) - float(python_values[candidate_id][model_id]))
            maximum_delta = max(maximum_delta, delta)
            ledger["profiles"][combined_id] = {
                "candidate_policy_hash": candidate["strategy_hash"],
                "opponent_policy_hash": model["strategy_hash"],
                "combined_policy_hash": joint["strategy_hash"],
                "native_root_ev_chips": native_root,
                "python_hero_root_ev_chips": python_values[candidate_id][model_id],
                "native_verdict": certificate["verdict"],
                "converged": certificate["converged"],
                "certificate_path": f"research/strategy_generalization/results/opponent-robustness-v1/native-certificates/{combined_id}.json",
            }
    if set(ledger["profiles"]) != expected_ids:
        raise SolverProfileError("persisted native certificate IDs differ from this model set")
    ledger["combined_profile_count"] = len(expected_ids)
    ledger["max_abs_python_vs_native_root_delta_chips"] = maximum_delta
    ledger["certifier_sha256"] = certifier_sha256
    ledger["status"] = "VERIFIED"
    ledger["evidence_scope"] = (
        f"{len(expected_ids)} native exact certificates; certificate docs can be rerun externally"
    )
    return ledger


_RANKING_ABS_TOL = 1e-10
_RANKING_REL_TOL = 1e-12


def _compare_evs(left: float, right: float) -> str:
    """Compare finite chip EVs with an absolute and scale-aware tolerance."""
    if not math.isfinite(left) or not math.isfinite(right):
        return "INCONCLUSIVE"
    delta = left - right
    tolerance = max(_RANKING_ABS_TOL,
                    _RANKING_REL_TOL * max(abs(left), abs(right)))
    if abs(delta) <= tolerance:
        return "TIED"
    return "A_BETTER" if delta > 0 else "B_BETTER"


def _pairwise_model_comparisons(
    candidate_ev_by_model: Mapping[str, Mapping[str, float]],
) -> dict[tuple[str, str], dict[str, str]]:
    candidates = sorted(candidate_ev_by_model)
    models = sorted({model for values in candidate_ev_by_model.values() for model in values})
    comparisons: dict[tuple[str, str], dict[str, str]] = {}
    for i, first in enumerate(candidates):
        for second in candidates[i + 1:]:
            by_model = {}
            for model in models:
                if model not in candidate_ev_by_model[first] or model not in candidate_ev_by_model[second]:
                    by_model[model] = "UNSUPPORTED"
                else:
                    by_model[model] = _compare_evs(
                        float(candidate_ev_by_model[first][model]),
                        float(candidate_ev_by_model[second][model]),
                    )
            comparisons[(first, second)] = by_model
    return comparisons


def _ranking_reversals(
    candidate_ev_by_model: Mapping[str, Mapping[str, float]],
) -> list[dict[str, Any]]:
    """Return strict pairwise reversals from numerical EV comparisons."""
    comparisons = _pairwise_model_comparisons(candidate_ev_by_model)
    reversals = []
    for (first, second), by_model in comparisons.items():
        strict_models = [(model, relation) for model, relation in sorted(by_model.items())
                         if relation in ("A_BETTER", "B_BETTER")]
        for i, (left_model, left_relation) in enumerate(strict_models):
            for right_model, right_relation in strict_models[i + 1:]:
                if left_relation != right_relation:
                    reversals.append({"models": [left_model, right_model],
                                      "candidates": [first, second],
                                      "comparison": "STRICT_REVERSAL"})
    return reversals


def _ranking_tie_transitions(
    candidate_ev_by_model: Mapping[str, Mapping[str, float]],
) -> list[dict[str, Any]]:
    """Report model pairs with a tie in at least one model and strict ordering elsewhere."""
    rows = []
    for (first, second), by_model in _pairwise_model_comparisons(candidate_ev_by_model).items():
        tied = sorted(model for model, relation in by_model.items() if relation == "TIED")
        strict = sorted(model for model, relation in by_model.items()
                        if relation in ("A_BETTER", "B_BETTER"))
        if tied and strict:
            rows.append({"candidates": [first, second], "tied_models": tied,
                         "strictly_ordered_models": strict})
    return rows


def load_fixture(root: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], tuple[str, str]]:
    result = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1"
    manifest = json.loads((result / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    target = json.loads((result / "plo4-solver-two-raise-1-source-profile.json").read_text())
    mixed = json.loads((result / "plo4-solver-two-raise-1-fitted-profile.json").read_text())
    argmax = json.loads((result / "target-fit-made-category-argmax-profile.json").read_text())
    transfer = json.loads((result / "v4-profile0-to-v3-profile1-certified_transfer-profile.json").read_text())
    ranges = (
        "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
        "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
    )
    return manifest, target, mixed, argmax, transfer, ranges


def build_report(root: Any) -> dict[str, Any]:
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(root)
    registry = json.loads((root / _REGISTRY_ARTIFACT).read_text(encoding="utf-8"))
    models, aggregate_check = build_finite_model_set(
        target, mixed, argmax, transfer, ranges, registry=registry
    )
    candidates = {"target_solver": target, "target_category_argmax": argmax,
                  "certified_transfer": transfer}
    report = evaluate_finite_opponent_set(manifest, target, candidates, models, ranges)
    registry_refs = {}
    for model_id, model in models.items():
        try:
            registry_refs[model_id] = reference_for_policy_hash(registry, model["strategy_hash"])
        except ValueError as exc:
            raise SolverProfileError(
                f"opponent model lacks an immutable registry revision: {model_id}"
            ) from exc
    report["opponent_model_policy_documents"] = models
    report["opponent_model_registry"] = {
        "artifact": _REGISTRY_ARTIFACT,
        "schema": registry["schema"],
        "model_revisions": registry_refs,
    }
    report["model_provenance"]["same_aggregate_different_combo_seat0"]["registry_ref"] = registry_refs[
        "same_aggregate_different_combo_seat0"
    ]
    report["native_certification"] = _persisted_native_ledger(
        root, target, candidates, models, report["candidate_ev_by_model_chips"]
    )
    hands = [parse_weighted_range(ranges[seat], f"range{seat}") for seat in (0, 1)]
    compatible_pairs = sum(
        1 for hand0 in hands[0] for hand1 in hands[1]
        if not (hand0["mask"] & hand1["mask"])
    )
    joint_mass = sum(
        hand0["weight"] * hand1["weight"]
        for hand0 in hands[0] for hand1 in hands[1]
        if not (hand0["mask"] & hand1["mask"])
    )
    return {
        **report,
        "target_context": {"profile_id": "plo4-solver-two-raise-1",
                           "board": target["board"], "tree_hash": target["tree_hash"],
                           "range_hashes": target["range_hashes"],
                           "compatible_private_hand_pairs": compatible_pairs,
                           "joint_weighted_mass": joint_mass},
        "reproduction_ranges": {"range0": ranges[0], "range1": ranges[1]},
        "aggregate_preserving_model_check": aggregate_check,
        "policy_hashes": {"target_solver": target["strategy_hash"],
                          "target_mixed_fit": mixed["strategy_hash"],
                          "target_category_argmax": argmax["strategy_hash"],
                          "certified_transfer": transfer["strategy_hash"]},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--write-combined-profiles", type=Path,
                        help="write fixed profiles for the native certification shell script")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    if args.write_combined_profiles is not None:
        count = write_combined_profile_documents(root, args.write_combined_profiles)
        if count != 24:
            raise SolverProfileError(f"expected 24 combined profiles, wrote {count}")
        if args.output is None:
            return 0
    encoded = json.dumps(build_report(root), indent=2, sort_keys=True,
                         allow_nan=False) + "\n"
    if args.output is None:
        print(encoded, end="")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
