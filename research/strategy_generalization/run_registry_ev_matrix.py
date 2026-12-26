"""Rebuild immutable registry v1/v2 policies and certify their root-EV matrix."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess  # nosec B404: a validated local certifier is needed for native EV certificates.
from pathlib import Path
from typing import Any

from behavioral_policy_identity import seat_policy_identity
from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    exhaustive_pair_policy_values,
)
from native_certificate_contract import (
    CertificateContractError,
    validate_native_plo4_certificate,
)
from opponent_model_registry import resolve_registry_ref
from opponent_robustness import (
    _aggregate_preserving_policy,
    build_finite_model_set,
    load_fixture,
)
from solver_profiles import SolverProfileError

ROOT = Path(__file__).resolve().parents[2]
SOURCE_PATH = ROOT / (
    "research/strategy_generalization/results/"
    "opponent-robustness-v1-historical-c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json"
)
REGISTRY_BOUND_SOURCE_PATH = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
REGISTRY_PATH = ROOT / "research/strategy_generalization/results/opponent-model-registry-v1.json"
TREE_PATH = (
    ROOT / "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
    "plo4-solver-two-raise-1-tree-manifest.json"
)
CERTIFICATE_TOLERANCE_CHIPS = 1e-10


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _report_path(path: Path) -> str:
    """Use checkout-relative paths in-repo and explicit absolute paths outside it."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        return str(resolved)


def _certifier_input_arg(path: Path, working_directory: Path) -> str:
    """Pass relative native inputs so cert JSON does not capture checkout roots."""
    return os.path.relpath(path.resolve(), start=working_directory.resolve())


def _load_policies() -> dict[str, Any]:
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(ROOT)
    source_bytes = SOURCE_PATH.read_bytes()
    source_report = json.loads(source_bytes)
    if hashlib.sha256(source_bytes).hexdigest() != (
        "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8"
    ):
        raise SolverProfileError("immutable historical #707 source matrix hash mismatch")
    registry_bound_source_sha256 = _sha256(REGISTRY_BOUND_SOURCE_PATH)
    registry_bytes = REGISTRY_PATH.read_bytes()
    registry = json.loads(registry_bytes)
    v1_models, _aggregate_metadata = build_finite_model_set(
        target, mixed, argmax, transfer, ranges
    )

    v1_model_records: dict[str, dict[str, Any]] = {}
    for model_id, profile in v1_models.items():
        if model_id == "same_aggregate_different_combo_seat0":
            revision = "v1"
        else:
            revision = "v1"
        ref = {"model_id": model_id, "revision": revision}
        record = resolve_registry_ref(registry, ref)
        if record["full_policy_artifact_hash"] != profile["strategy_hash"]:
            raise SolverProfileError(f"registry v1 policy hash mismatch for {model_id}")
        if record["behavioral_policy_hash"] != "sha256:" + seat_policy_identity(profile, 0):
            raise SolverProfileError(f"registry v1 behavior hash mismatch for {model_id}")
        v1_model_records[model_id] = record

    v2_refs = {
        "same_aggregate_different_combo_seat0": {
            "model_id": "same_aggregate_different_combo_seat0", "revision": "v2"
        },
        "same_aggregate_different_combo_seat1": {
            "model_id": "same_aggregate_different_combo_seat1", "revision": "v2"
        },
    }
    v2_models: dict[str, dict[str, Any]] = {}
    v2_records: dict[str, dict[str, Any]] = {}
    for model_id, ref in v2_refs.items():
        record = resolve_registry_ref(registry, ref)
        seat = int(record["opponent_seat"])
        params = record["parameters"]
        profile, _metadata = _aggregate_preserving_policy(
            target,
            seat,
            ranges,
            node_id=int(params["node_id"]),
            first_combo=int(params["combo_indices"][0]),
            second_combo=int(params["combo_indices"][1]),
            delta=float(record["effective_perturbation"]),
        )
        if profile["strategy_hash"] != record["full_policy_artifact_hash"]:
            raise SolverProfileError(f"registry v2 policy hash mismatch for {model_id}")
        if record["behavioral_policy_hash"] != "sha256:" + seat_policy_identity(profile, seat):
            raise SolverProfileError(f"registry v2 behavior hash mismatch for {model_id}")
        v2_models[model_id] = profile
        v2_records[model_id] = record

    candidates_v1 = {
        "target_solver": target,
        "target_category_argmax": argmax,
        "certified_transfer": transfer,
    }
    candidates_v2 = dict(candidates_v1)
    candidates_v2["same_aggregate_different_combo_seat1"] = v2_models[
        "same_aggregate_different_combo_seat1"
    ]
    candidate_sources = {
        "target_solver": "research/strategy_generalization/results/fixed-opponent-plo4-v1/plo4-solver-two-raise-1-source-profile.json",
        "target_category_argmax": "research/strategy_generalization/results/fixed-opponent-plo4-v1/target-fit-made-category-argmax-profile.json",
        "certified_transfer": "research/strategy_generalization/results/fixed-opponent-plo4-v1/v4-profile0-to-v3-profile1-certified_transfer-profile.json",
        "same_aggregate_different_combo_seat1": "registry-constructed from same_aggregate_different_combo_seat1@v2 parameters",
    }
    candidate_metadata = {
        key: {
            "candidate_source": key,
            "source_artifact_or_procedure": candidate_sources[key],
            "policy_hash": profile["strategy_hash"],
            "full_policy_artifact_hash": profile["strategy_hash"],
            "behavioral_policy_hash": "sha256:" + seat_policy_identity(profile, 1),
            "seat": 1,
            "registry_ref": (
                v2_refs["same_aggregate_different_combo_seat1"]
                if key == "same_aggregate_different_combo_seat1" else None
            ),
            "registry_status": (
                "REGISTERED_SEAT1_V2" if key == "same_aggregate_different_combo_seat1"
                else "HISTORICAL_CANDIDATE_PROFILE_NOT_REGISTERED_AS_SEAT1_MODEL"
            ),
            "registry_record_hash": (
                v2_records["same_aggregate_different_combo_seat1"]["record_hash"]
                if key == "same_aggregate_different_combo_seat1" else None
            ),
        }
        for key, profile in candidates_v2.items()
    }
    return {
        "manifest": manifest,
        "target": target,
        "ranges": ranges,
        "registry": registry,
        "source_report": source_report,
        "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "registry_bound_source_sha256": registry_bound_source_sha256,
        "registry_sha256": hashlib.sha256(registry_bytes).hexdigest(),
        "tree_manifest_sha256": _sha256(TREE_PATH),
        "v1_candidates": candidates_v1,
        "v2_candidates": candidates_v2,
        "v1_models": v1_models,
        "v2_models": v2_models,
        "v1_model_records": v1_model_records,
        "v2_records": v2_records,
        "candidate_metadata": candidate_metadata,
    }


def _run_certifier(
    certifier: Path,
    profile_path: Path,
    ranges: tuple[str, str],
    label: str,
) -> dict[str, Any]:
    executable = certifier.resolve(strict=True)
    allowed_roots = ((ROOT / "build").resolve(), (ROOT / "build-economic").resolve())
    if (executable.name != "pe-plo4-certify" or
            not any(executable.is_relative_to(path) for path in allowed_roots) or
            not executable.is_file() or not os.access(executable, os.X_OK)):
        raise SolverProfileError("certifier must be the built pe-plo4-certify under the repository build directory")
    completed = subprocess.run(  # nosec B603: static argv; executable is validated under the build root.
        [
        "./pe-plo4-certify",
        "--tree-manifest", _certifier_input_arg(TREE_PATH, executable.parent),
        "--frozen-strategy", _certifier_input_arg(profile_path, executable.parent),
        "--range0", ranges[0],
        "--range1", ranges[1],
        "--max-iterations", "64",
        ],
        cwd=executable.parent,
        capture_output=True, text=True,
        check=False, shell=False,
    )
    if completed.returncode != 0:
        raise SolverProfileError(f"native certificate failed for {label}: {completed.stderr.strip()}")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise SolverProfileError(f"native certificate JSON invalid for {label}") from error


def _validate_exact_certificate(
    certificate: dict[str, Any],
    pair_id: str,
    *,
    tree_hash: str,
    strategy_hash: str,
    range_hashes: list[str],
    board: list[str],
    python_values: tuple[float, float],
) -> list[float]:
    """Validate the certificate against this exact composition and oracle."""
    try:
        evidence = validate_native_plo4_certificate(
            certificate,
            expected_tree_hash=tree_hash,
            expected_strategy_hash=strategy_hash,
            expected_range_hashes=range_hashes,
            expected_board=board,
            expected_root_ev_chips=python_values,
            comparison_tolerance_chips=CERTIFICATE_TOLERANCE_CHIPS,
        )
    except CertificateContractError as error:
        raise SolverProfileError(f"native exactness evidence failed for {pair_id}: {error}") from error
    scope = certificate["exactness_scope"]
    if (scope.get("kind") != "exact_exhaustive_declared_tree_and_legal_deals"
            or scope.get("zero_reach_rows_required") is not True):
        raise SolverProfileError(f"native exactness evidence failed for {pair_id}: incomplete scope")
    return evidence["policy_value_chips"]


def _evaluate_version(
    *,
    version: str,
    candidates: dict[str, dict[str, Any]],
    opponents: dict[str, dict[str, Any]],
    candidate_meta: dict[str, dict[str, Any]],
    opponent_records: dict[str, dict[str, Any]],
    data: dict[str, Any],
    certifier: Path,
    output_root: Path,
) -> dict[str, Any]:
    ranges = data["ranges"]
    manifest = data["manifest"]
    out_dir = output_root / f"registry-ev-matrix-{version}"
    profile_dir = out_dir / "combined-profiles"
    certificate_dir = out_dir / "native-certificates"
    profile_dir.mkdir(parents=True, exist_ok=True)
    certificate_dir.mkdir(parents=True, exist_ok=True)
    rows: dict[str, Any] = {}
    max_abs_delta = 0.0
    for candidate_id, candidate in sorted(candidates.items()):
        rows[candidate_id] = {}
        for opponent_id, opponent in sorted(opponents.items()):
            # Candidate policies always occupy seat 1; opponent revisions bind seat 0.
            hero = compose_one_seat_policy(data["target"], candidate, 1)
            joint = compose_one_seat_policy(hero, opponent, 0)
            pair_id = f"{candidate_id}__vs__{opponent_id}"
            profile_path = profile_dir / f"{pair_id}.json"
            profile_path.write_text(
                json.dumps(joint, indent=2, sort_keys=True, allow_nan=False) + "\n",
                encoding="utf-8",
            )
            py_values = exhaustive_pair_policy_values(manifest, joint, ranges)
            certificate = _run_certifier(certifier, profile_path, ranges, pair_id)
            native_values = _validate_exact_certificate(
                certificate, pair_id, tree_hash=joint["tree_hash"],
                strategy_hash=joint["strategy_hash"], range_hashes=joint["range_hashes"],
                board=joint["board"], python_values=py_values,
            )
            cert_path = certificate_dir / f"{pair_id}.json"
            cert_bytes = (json.dumps(certificate, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
            cert_path.write_bytes(cert_bytes)
            seat_deltas = [abs(float(native_values[seat]) - float(py_values[seat])) for seat in (0, 1)]
            max_abs_delta = max(max_abs_delta, *seat_deltas)
            if max(seat_deltas) > CERTIFICATE_TOLERANCE_CHIPS:
                raise SolverProfileError(f"independent Python/native EV mismatch for {pair_id}: {seat_deltas}")
            historical_values = data["source_report"].get(
                "candidate_ev_by_model_chips", {}
            ).get(candidate_id, {})
            historical_hero_ev = historical_values.get(opponent_id)
            historical_delta = None
            historical_status = "NOT_APPLICABLE_NEW_POLICY_REVISION"
            if historical_hero_ev is not None:
                historical_delta = abs(float(historical_hero_ev) - float(py_values[1]))
                if historical_delta > CERTIFICATE_TOLERANCE_CHIPS:
                    raise SolverProfileError(
                        f"new root EV differs from preserved v1 matrix for {pair_id}: {historical_delta}"
                    )
                historical_status = "MATCHED_PRESERVED_V1_MATRIX"

            opponent_record = opponent_records[opponent_id]
            candidate_identity = candidate_meta[candidate_id]
            rows[candidate_id][opponent_id] = {
                "candidate": candidate_identity,
                "opponent": {
                    "model_id": opponent_record["model_id"],
                    "revision": opponent_record["revision"],
                    "seat": opponent_record["opponent_seat"],
                    "registry_ref": {"model_id": opponent_record["model_id"],
                                     "revision": opponent_record["revision"]},
                    "full_policy_artifact_hash": opponent_record["full_policy_artifact_hash"],
                    "behavioral_policy_hash": opponent_record["behavioral_policy_hash"],
                    "record_hash": opponent_record["record_hash"],
                },
                "tree_hash": certificate["tree_hash"],
                "ordered_range_hashes": certificate["range_hashes"],
                "combined_policy_hash": joint["strategy_hash"],
                "native_root_ev_chips_by_seat": native_values,
                "independent_python_root_ev_chips_by_seat": py_values,
                "max_abs_python_native_delta_chips": max(seat_deltas),
                "historical_v1_candidate_ev_chips": historical_hero_ev,
                "historical_v1_delta_chips": historical_delta,
                "historical_v1_status": historical_status,
                "native_fixed_policy_certificate": {
                    "verdict": certificate["verdict"],
                    "converged": certificate["converged"],
                    "exactness_scope": certificate.get("exactness_scope"),
                "certificate_path": _report_path(cert_path),
                    "certificate_sha256": hashlib.sha256(cert_bytes).hexdigest(),
                },
                "combined_profile_path": _report_path(profile_path),
                "combined_profile_sha256": _sha256(profile_path),
            }
    output = {
        "schema": "pe-555-registry-native-root-ev-matrix/v1",
        "matrix_revision": version,
        "scope": {
            "candidate_seat": 1,
            "opponent_seat": 0,
            "candidate_count": len(candidates),
            "opponent_count": len(opponents),
            "pair_count": len(candidates) * len(opponents),
            "root_ev_units": "chips per hand under declared weighted legal private-hand pair distribution",
            "exactness": "exact fixed-policy root EV and exact best-response certificate on declared tree/ranges",
            "source_solver_convergence_claim": False,
            "native_certificate_convergence_semantics": "best-response measurement convergence only; not training-policy convergence",
            "origin_policy_convergence_claim": "not made; this matrix evaluates frozen policies and does not infer convergence of their historical training runs",
        },
        "dependencies": {
            "source_robustness_artifact": str(SOURCE_PATH.relative_to(ROOT)),
            "source_robustness_sha256": data["source_sha256"],
            "registry_bound_consumer_artifact": str(REGISTRY_BOUND_SOURCE_PATH.relative_to(ROOT)),
            "registry_bound_consumer_sha256": data["registry_bound_source_sha256"],
            "registry_artifact": "research/strategy_generalization/results/opponent-model-registry-v1.json",
            "registry_sha256": data["registry_sha256"],
            "tree_manifest": str(TREE_PATH.relative_to(ROOT)),
            "tree_manifest_sha256": data["tree_manifest_sha256"],
            "tree_hash": data["target"]["tree_hash"],
            "ordered_range_hashes": data["target"]["range_hashes"],
            "reproduction_ranges": {"range0": ranges[0], "range1": ranges[1]},
            "native_certifier_sha256": _sha256(certifier),
            "matrix_generator_sha256": _sha256(Path(__file__)),
            "native_certificate_contract_sha256": _sha256(
                Path(__file__).with_name("native_certificate_contract.py")
            ),
            "python_native_comparison_tolerance_chips": CERTIFICATE_TOLERANCE_CHIPS,
            "output_root": _report_path(output_root),
            "output_root_is_external": not output_root.resolve().is_relative_to(ROOT),
        },
        "independent_reconstruction": {
            "method": "Python exhaustive_pair_policy_values independently enumerates compatible hand pairs, tree actions, and policy probabilities; compares both seats to native exact fixed-policy certificate root values.",
            "max_abs_delta_chips": max_abs_delta,
            "all_pairs_within_tolerance": True,
        },
        "candidate_set": [candidate_meta[key] for key in sorted(candidates)],
        "opponent_set": [
            {
                "model_id": record["model_id"],
                "revision": record["revision"],
                "seat": record["opponent_seat"],
                "registry_ref": {"model_id": record["model_id"],
                                 "revision": record["revision"]},
                "full_policy_artifact_hash": record["full_policy_artifact_hash"],
                "behavioral_policy_hash": record["behavioral_policy_hash"],
                "record_hash": record["record_hash"],
            }
            for _model_id, record in sorted(opponent_records.items())
        ],
        "candidate_by_opponent": rows,
    }
    out_path = out_dir / "matrix-report.json"
    out_path.write_text(json.dumps(output, indent=2, sort_keys=True, allow_nan=False) + "\n",
                        encoding="utf-8")
    manifest_out = {
        "schema": "pe-555-registry-ev-matrix-dependency-manifest/v1",
        "matrix_revision": version,
        "report": _report_path(out_path),
        "output_root": _report_path(output_root),
        "output_root_is_external": not output_root.resolve().is_relative_to(ROOT),
        "report_sha256": _sha256(out_path),
        "dependencies": output["dependencies"],
        "source_lineage": {
            "historical_source_artifact": str(SOURCE_PATH.relative_to(ROOT)),
            "historical_source_sha256": data["source_sha256"],
            "historical_source_origin_commit": "6659e71d (pre-registry #707 report)",
            "registry_bound_consumer_artifact": str(REGISTRY_BOUND_SOURCE_PATH.relative_to(ROOT)),
            "registry_bound_consumer_sha256": data["registry_bound_source_sha256"],
            "registry_artifact": str(REGISTRY_PATH.relative_to(ROOT)),
            "registry_sha256": data["registry_sha256"],
            "candidate_origin_solver_convergence": "not inferred from policy files; separate training lineage is not part of this matrix evidence",
        },
        "independent_reconstruction": output["independent_reconstruction"],
        "ev_matrix": {
            "report_path": _report_path(out_path),
            "report_sha256": _sha256(out_path),
            "candidate_count": len(candidates),
            "opponent_count": len(opponents),
            "pair_count": len(candidates) * len(opponents),
            "root_ev_seats": [0, 1],
            "root_ev_units": output["scope"]["root_ev_units"],
            "values_include_native_and_independent_python": True,
        },
        "candidate_revisions": [candidate_meta[key] for key in sorted(candidate_meta)
                                if key in candidates],
        "opponent_revisions": [
            {"model_id": record["model_id"], "revision": record["revision"],
             "opponent_seat": record["opponent_seat"],
             "full_policy_artifact_hash": record["full_policy_artifact_hash"],
             "behavioral_policy_hash": record["behavioral_policy_hash"],
             "record_hash": record["record_hash"]}
            for model_id, record in sorted(opponent_records.items())
        ],
        "profile_count": len(candidates) * len(opponents),
        "status": "EXACT_FIXED_POLICY_MATRIX_PYTHON_NATIVE_AGREEMENT",
    }
    manifest_path = out_dir / "dependency-manifest.json"
    manifest_path.write_text(json.dumps(manifest_out, indent=2, sort_keys=True, allow_nan=False) + "\n",
                             encoding="utf-8")
    return {"report": output, "manifest": manifest_out}


def build_registry_ev_matrices(certifier: Path, output_root: Path) -> dict[str, Any]:
    if output_root.resolve() == (ROOT / "research/strategy_generalization/results").resolve():
        raise SolverProfileError("refusing to overwrite the historical registry matrix generation")
    if any((output_root / f"registry-ev-matrix-{version}").exists() for version in ("v1", "v2")):
        raise SolverProfileError("output generation already exists; choose a fresh output root")
    data = _load_policies()
    v1_candidates = data["v1_candidates"]
    v1_opponents = data["v1_models"]
    v1_records = data["v1_model_records"]
    v2_opponents = dict(v1_opponents)
    v2_opponents["same_aggregate_different_combo_seat0@v2"] = data["v2_models"][
        "same_aggregate_different_combo_seat0"
    ]
    v2_records = dict(v1_records)
    v2_records["same_aggregate_different_combo_seat0@v2"] = data["v2_records"][
        "same_aggregate_different_combo_seat0"
    ]
    candidate_meta = dict(data["candidate_metadata"])
    v1_candidate_meta = {key: candidate_meta[key] for key in v1_candidates}
    v2_candidate_meta = {key: candidate_meta[key] for key in data["v2_candidates"]}
    v1_result = _evaluate_version(
        version="v1", candidates=v1_candidates, opponents=v1_opponents,
        candidate_meta=v1_candidate_meta, opponent_records=v1_records,
        data=data, certifier=certifier, output_root=output_root,
    )
    v2_result = _evaluate_version(
        version="v2", candidates=data["v2_candidates"], opponents=v2_opponents,
        candidate_meta=v2_candidate_meta, opponent_records=v2_records,
        data=data, certifier=certifier, output_root=output_root,
    )
    return {"v1": v1_result, "v2": v2_result}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--certifier", type=Path, required=True)
    parser.add_argument("--output-root", type=Path,
                        default=ROOT / "research/strategy_generalization/results/registry-ev-matrix-validated-20261226-r2")
    args = parser.parse_args(argv)
    build_registry_ev_matrices(args.certifier.resolve(), args.output_root.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
