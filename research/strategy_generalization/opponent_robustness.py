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
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    exhaustive_pair_policy_values,
)
from solver_profile_rows import parse_weighted_range
from solver_profiles import SolverProfileError, canonical_profile_hash


def _validate_profile(profile: dict[str, Any], reference: dict[str, Any], label: str) -> None:
    if profile.get("strategy_hash") != canonical_profile_hash(profile):
        raise SolverProfileError(f"{label} policy hash is stale")
    for field in ("tree_hash", "range_hashes", "board", "combo_width"):
        if profile.get(field) != reference.get(field):
            raise SolverProfileError(f"{label} policy {field} differs")
    expected = {int(row["node"]): row for row in reference["decisions"]}
    actual = {int(row["node"]): row for row in profile["decisions"]}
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
    node_id: int = 30, first_combo: int = 0, second_combo: int = 1,
    delta: float = 0.05,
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


def build_finite_model_set(
    reference: dict[str, Any],
    mixed: dict[str, Any],
    category_argmax: dict[str, Any],
    transfer: dict[str, Any],
    ranges_text: tuple[str, str],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Build target-solver, fitted, transfer and explicit stress policies."""
    for label, profile in (("target_solver", reference), ("target_mixed", mixed),
                           ("target_category_argmax", category_argmax),
                           ("certified_transfer", transfer)):
        _validate_profile(profile, reference, label)
    overfold = _fold_scaled_policy(reference, 0, multiplier=1.5, model_id="overfold_stress")
    underfold = _fold_scaled_policy(reference, 0, multiplier=0.5, model_id="underfold_stress")
    same_aggregate, metadata = _aggregate_preserving_policy(reference, 0, ranges_text)
    models = {
        "target_solver_seat0": reference,
        "target_mixed_fit_seat0": mixed,
        "target_category_argmax_seat0": category_argmax,
        "certified_transfer_seat0": transfer,
        "overfold_stress_seat0": overfold,
        "underfold_stress_seat0": underfold,
        "same_aggregate_different_combo_seat0": same_aggregate,
    }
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
        "ranking_reversals": _ranking_reversals(rankings),
        "model_provenance": {
            model_id: {"policy_hash": policy["strategy_hash"],
                       "model_kind": "persisted_policy" if "stress" not in model_id and
                       "same_aggregate" not in model_id else "constructed_stress_policy"}
            for model_id, policy in opponent_models.items()
        },
        "limitations": [
            "The stress policies are explicit modifications of persisted target policies, not observed held-out opponents.",
            "Worst case is over this finite declared model set only, not over all legal opponent strategies.",
            "No statistical uncertainty or population guarantee is estimated from these deterministic fixtures.",
        ],
    }


def certify_finite_opponent_set(
    certifier: Path,
    manifest_path: Path,
    manifest: dict[str, Any],
    reference: dict[str, Any],
    candidate_profiles: Mapping[str, dict[str, Any]],
    opponent_models: Mapping[str, dict[str, Any]],
    ranges_text: tuple[str, str],
    python_values: Mapping[str, Mapping[str, float]],
    *,
    hero_seat: int = 1,
    max_iterations: int = 64,
    tolerance: float = 1e-10,
) -> dict[str, Any]:
    """Cross-check all combined finite-model profiles with native certifier."""
    certifier = certifier.resolve()
    manifest_path = manifest_path.resolve()
    if certifier.name != "pe-plo4-certify" or not certifier.is_file():
        raise FileNotFoundError("certifier must be the built pe-plo4-certify executable")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"tree manifest not found: {manifest_path.name}")
    certificates: dict[str, dict[str, Any]] = {}
    max_delta = 0.0
    with tempfile.TemporaryDirectory(prefix="poker-eval-robustness-") as temp_dir:
        temp = Path(temp_dir)
        for candidate_id, candidate in candidate_profiles.items():
            for model_id, model in opponent_models.items():
                hero_policy = compose_one_seat_policy(reference, candidate, hero_seat)
                joint = compose_one_seat_policy(hero_policy, model, 1 - hero_seat)
                combined_id = f"{candidate_id}__vs__{model_id}"
                policy_path = temp / f"{combined_id}.json"
                policy_path.write_text(
                    json.dumps(joint, indent=2, sort_keys=True) + "\n", encoding="utf-8"
                )
                command = [
                    "pe-plo4-certify", "--tree-manifest", str(manifest_path),
                    "--frozen-strategy", str(policy_path),
                    "--range0", ranges_text[0], "--range1", ranges_text[1],
                    "--max-iterations", str(max_iterations),
                ]
                completed = subprocess.run(  # nosec B603, B607
                    command, executable=str(certifier), capture_output=True, text=True,
                    timeout=120, check=False
                )
                if completed.returncode != 0:
                    raise SolverProfileError(
                        f"native certifier failed for {combined_id}: {completed.stderr.strip()}"
                    )
                certificate = json.loads(completed.stdout)
                native_value = float(certificate["policy_value"]["chips"][hero_seat])
                python_value = float(python_values[candidate_id][model_id])
                delta = abs(native_value - python_value)
                max_delta = max(max_delta, delta)
                if (certificate.get("verdict") != "certified" or not certificate.get("converged")
                        or certificate.get("strategy_hash") != joint["strategy_hash"]
                        or delta > tolerance):
                    raise SolverProfileError(
                        f"native/Python mismatch for {combined_id}: {delta:.17g} chips"
                    )
                certificates[combined_id] = {
                    "candidate_id": candidate_id,
                    "opponent_model_id": model_id,
                    "candidate_policy_hash": candidate["strategy_hash"],
                    "opponent_policy_hash": model["strategy_hash"],
                    "combined_policy_hash": joint["strategy_hash"],
                    "native_root_ev_chips": certificate["policy_value"]["chips"],
                    "native_best_response_ev_chips": certificate["br_value"]["chips"],
                    "native_nashconv_chips": certificate["nashconv"]["chips"],
                    "native_verdict": certificate["verdict"],
                    "python_hero_root_ev_chips": python_value,
                    "absolute_root_ev_delta_chips": delta,
                    "br_iterations": certificate["br_iterations"],
                }
    return {
        "status": "VERIFIED",
        "method": "pe-plo4-certify exact declared-tree root and BR",
        "certifier": certifier.name,
        "certifier_sha256": hashlib.sha256(certifier.read_bytes()).hexdigest(),
        "manifest_path": "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json",
        "max_iterations": max_iterations,
        "comparison_tolerance_chips": tolerance,
        "combined_profile_count": len(certificates),
        "max_abs_python_vs_native_root_delta_chips": max_delta,
        "profiles": certificates,
    }


def _ranking_reversals(rankings: Mapping[str, list[str]]) -> list[dict[str, Any]]:
    rows = list(rankings.items())
    reversals = []
    for left_index, (left_model, left_rank) in enumerate(rows):
        for right_model, right_rank in rows[left_index + 1:]:
            for first in left_rank:
                for second in left_rank:
                    if first >= second:
                        continue
                    if left_rank.index(first) < left_rank.index(second) and \
                            right_rank.index(first) > right_rank.index(second):
                        reversals.append({"models": [left_model, right_model],
                                          "candidates": [first, second]})
    return reversals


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


def build_report(root: Any, certifier: Path | None = None) -> dict[str, Any]:
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(root)
    models, aggregate_check = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    candidates = {"target_solver": target, "target_category_argmax": argmax,
                  "certified_transfer": transfer}
    report = evaluate_finite_opponent_set(manifest, target, candidates, models, ranges)
    report["opponent_model_policy_documents"] = models
    if certifier is None:
        report["native_certification"] = {"status": "NOT_EXECUTED", "profiles": {}}
    else:
        native = certify_finite_opponent_set(
            certifier,
            root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json",
            manifest, target, candidates, models, ranges,
            report["candidate_ev_by_model_chips"],
        )
        native["reproduction"] = {
            "command": "python3 research/strategy_generalization/opponent_robustness.py "
                       "--certify build-economic/tools/pe-plo4-certify "
                       "--output research/strategy_generalization/results/opponent-robustness-v1.json",
            "build_command": "cmake --preset release -B build-economic && "
                             "cmake --build build-economic --target pe-plo4-certify -j 8",
            "range0": ranges[0],
            "range1": ranges[1],
            "manifest_relative_path": "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-tree-manifest.json",
        }
        report["native_certification"] = native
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
    parser.add_argument("--certify", type=Path,
                        help="optional pe-plo4-certify executable for native cross-check")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    encoded = json.dumps(build_report(root, args.certify), indent=2, sort_keys=True,
                         allow_nan=False) + "\n"
    if args.output is None:
        print(encoded, end="")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
