import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from run_registry_ev_matrix import (
    _certifier_input_arg,
    _load_policies,
    _report_path,
    _run_certifier,
    _validate_exact_certificate,
)
from solver_profiles import SolverProfileError


def test_v1_v2_registry_policies_reconstruct_to_registered_hashes():
    data = _load_policies()
    assert len(data["v1_models"]) == 8
    assert len(data["v2_models"]) == 2
    assert len(data["v1_candidates"]) == 3
    assert len(data["v2_candidates"]) == 4
    assert data["v2_models"]["same_aggregate_different_combo_seat0"]["strategy_hash"] == (
        "sha256:fe9d4cadd952629f964fae332e09c66ca6886e3b61fa6dfe80b02f4e123a333a"
    )
    assert data["v2_models"]["same_aggregate_different_combo_seat1"]["strategy_hash"] == (
        "sha256:b66616313e6a06dcff105ceae2ec784e2e2be212d8e9283b117fdcd7928bc652"
    )


def test_checked_in_registry_matrices_have_complete_native_and_python_evidence():
    generator_hash = hashlib.sha256((ROOT / "research/strategy_generalization/run_registry_ev_matrix.py").read_bytes()).hexdigest()
    for version, expected_pairs in (("v1", 24), ("v2", 36)):
        output = ROOT / f"research/strategy_generalization/results/registry-ev-matrix-{version}"
        report_path = output / "matrix-report.json"
        manifest_path = output / "dependency-manifest.json"
        report = json.loads(report_path.read_text())
        manifest = json.loads(manifest_path.read_text())
        assert report["scope"]["pair_count"] == expected_pairs
        assert manifest["profile_count"] == expected_pairs
        assert manifest["report_sha256"] == hashlib.sha256(report_path.read_bytes()).hexdigest()
        assert manifest["dependencies"]["matrix_generator_sha256"] == generator_hash
        assert report["dependencies"]["matrix_generator_sha256"] == generator_hash
        assert manifest["ev_matrix"]["values_include_native_and_independent_python"] is True
        assert manifest["source_lineage"]["historical_source_sha256"] == (
            "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8"
        )
        assert manifest["independent_reconstruction"]["all_pairs_within_tolerance"] is True
        assert report["independent_reconstruction"]["all_pairs_within_tolerance"] is True
        assert len(report["candidate_by_opponent"]) == report["scope"]["candidate_count"]
        pair_count = 0
        for opponent_rows in report["candidate_by_opponent"].values():
            for record in opponent_rows.values():
                pair_count += 1
                native_ev = record["native_root_ev_chips_by_seat"]
                python_ev = record["independent_python_root_ev_chips_by_seat"]
                assert len(native_ev) == len(python_ev) == 2
                assert all(isinstance(value, (int, float)) for value in native_ev + python_ev)
                assert record["native_fixed_policy_certificate"]["verdict"] == "certified"
                assert record["native_fixed_policy_certificate"]["converged"] is True
                assert record["native_fixed_policy_certificate"]["exactness_scope"][
                    "all_legal_deviations"
                ] is True
                cert_path = ROOT / record["native_fixed_policy_certificate"]["certificate_path"]
                profile_path = ROOT / record["combined_profile_path"]
                assert hashlib.sha256(cert_path.read_bytes()).hexdigest() == record[
                    "native_fixed_policy_certificate"
                ]["certificate_sha256"]
                assert hashlib.sha256(profile_path.read_bytes()).hexdigest() == record[
                    "combined_profile_sha256"
                ]
        assert pair_count == expected_pairs


def test_prior_generator_evidence_is_preserved_as_a_separate_generation():
    prior_hash = "ed9b4829672ee0fbcd51024077048dbaf264fba21468634d687da1d7e62c8d0d"
    for version in ("v1", "v2"):
        path = ROOT / (
            "research/strategy_generalization/results/"
            f"registry-ev-matrix-{version}-prior-generator-20261222/dependency-manifest.json"
        )
        manifest = json.loads(path.read_text())
        assert manifest["dependencies"]["matrix_generator_sha256"] == prior_hash


def test_v1_matrix_matches_preserved_historical_hero_root_evs():
    historical_path = ROOT / (
        "research/strategy_generalization/results/"
        "opponent-robustness-v1-historical-c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json"
    )
    assert hashlib.sha256(historical_path.read_bytes()).hexdigest() == (
        "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8"
    )
    report = json.loads((
        ROOT / "research/strategy_generalization/results/registry-ev-matrix-v1/matrix-report.json"
    ).read_text())
    for candidate_rows in report["candidate_by_opponent"].values():
        for record in candidate_rows.values():
            assert record["historical_v1_status"] == "MATCHED_PRESERVED_V1_MATRIX"
            assert record["historical_v1_delta_chips"] <= 1e-10


def test_v2_matrix_contains_only_role_compatible_registered_revisions():
    report = json.loads((
        ROOT / "research/strategy_generalization/results/registry-ev-matrix-v2/matrix-report.json"
    ).read_text())
    candidates = {entry["candidate_source"]: entry for entry in report["candidate_set"]}
    opponents = {(entry["model_id"], entry["revision"]): entry for entry in report["opponent_set"]}
    seat1 = candidates["same_aggregate_different_combo_seat1"]
    seat0 = opponents[("same_aggregate_different_combo_seat0", "v2")]
    assert seat1["registry_ref"] == {
        "model_id": "same_aggregate_different_combo_seat1", "revision": "v2"
    }
    assert seat1["seat"] == 1
    assert seat0["registry_ref"] == {
        "model_id": "same_aggregate_different_combo_seat0", "revision": "v2"
    }
    assert seat0["seat"] == 0
    assert len(report["candidate_set"]) == 4
    assert len(report["opponent_set"]) == 9


def test_native_certifier_rejects_executables_outside_build_roots(tmp_path):
    untrusted = tmp_path / "pe-plo4-certify"
    untrusted.write_text("#!/bin/sh\nexit 0\n")
    untrusted.chmod(0o755)
    with pytest.raises(SolverProfileError, match="repository build directory"):
        _run_certifier(untrusted, Path("profile.json"), ("range0", "range1"), "test")


def test_native_certificate_requires_exhaustive_exactness_scope():
    certificate = {
        "schema": "pe-plo4-tree-certification/v1", "mode": "exact", "guarantee": "nash",
        "exactness_scope": {"kind": "exact_exhaustive_declared_tree_and_legal_deals",
                            "br_mode": "exact_best_response", "all_legal_deviations": True,
                            "zero_reach_rows_required": True},
        "verdict": "certified", "converged": True, "policy_value": {"chips": [1.0, 2.0]},
    }
    assert _validate_exact_certificate(certificate, "pair") == [1.0, 2.0]
    certificate["exactness_scope"]["all_legal_deviations"] = False
    with pytest.raises(SolverProfileError, match="exactness evidence"):
        _validate_exact_certificate(certificate, "mutated-pair")


def test_report_paths_are_relative_in_checkout_and_explicit_outside(tmp_path):
    in_checkout = _report_path(ROOT / "build-economic" / "registry-ev-matrix-v1")
    outside = _report_path(tmp_path / "registry-ev-matrix-v1")
    assert in_checkout == "build-economic/registry-ev-matrix-v1"
    assert Path(outside).is_absolute()


def test_native_certificate_input_arguments_do_not_capture_checkout_roots(tmp_path):
    checkout_a = tmp_path / "checkout-a"
    checkout_b = tmp_path / "checkout-b"
    tree_a = checkout_a / "research" / "tree.json"
    tree_b = checkout_b / "research" / "tree.json"
    profile_a = checkout_a / "results" / "pair.json"
    profile_b = checkout_b / "results" / "pair.json"
    cwd_a = checkout_a / "build-economic" / "tools"
    cwd_b = checkout_b / "build-economic" / "tools"
    assert _certifier_input_arg(tree_a, cwd_a) == _certifier_input_arg(tree_b, cwd_b)
    assert _certifier_input_arg(profile_a, cwd_a) == _certifier_input_arg(profile_b, cwd_b)
