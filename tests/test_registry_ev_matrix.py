import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from behavioral_policy_identity import seat_policy_identity
from fixed_opponent_profile_eval import exhaustive_pair_policy_values
from run_registry_ev_matrix import (
    _certifier_input_arg,
    _load_policies,
    _report_path,
    _run_certifier,
    _validate_exact_certificate,
    build_registry_ev_matrices,
)
from solver_profiles import SolverProfileError, canonical_profile_hash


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
    # These immutable v1/v2 artifacts were produced by the pre-contract generator.
    generator_hash = "3ecd99eddc0fe33364a42ef75ae29d1c9bcf51017828e659f89099a4995f609b"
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


def test_native_certificate_requires_bound_consistent_exact_evidence():
    base = ROOT / "research/strategy_generalization/results/registry-ev-matrix-v1"
    report = json.loads((base / "matrix-report.json").read_text())
    row = next(iter(next(iter(report["candidate_by_opponent"].values())).values()))
    certificate = json.loads((ROOT / row["native_fixed_policy_certificate"]["certificate_path"]).read_text())
    profile = json.loads((ROOT / row["combined_profile_path"]).read_text())
    expected = {"tree_hash": profile["tree_hash"], "strategy_hash": profile["strategy_hash"],
                "range_hashes": profile["range_hashes"], "board": profile["board"],
                "python_values": tuple(row["independent_python_root_ev_chips_by_seat"])}
    assert _validate_exact_certificate(certificate, "pair", **expected) == row["native_root_ev_chips_by_seat"]
    mutations = [
        ("board", "2c3c4c5c6c"),
        ("range_hashes", list(reversed(profile["range_hashes"]))),
        ("strategy_hash", "sha256:wrong"),
        ("policy_value", {"chips": [float("nan"), 0.0]}),
        ("nashconv", {"chips": 0.0}),
        ("br_value", {"chips": [0.0, 0.0]}),
    ]
    for field, value in mutations:
        corrupted = deepcopy(certificate)
        corrupted[field] = value
        with pytest.raises(SolverProfileError, match="exactness evidence"):
            _validate_exact_certificate(corrupted, f"mutated-{field}", **expected)
    corrupted = deepcopy(certificate)
    corrupted["exactness_scope"]["zero_reach_rows_required"] = False
    with pytest.raises(SolverProfileError, match="incomplete scope"):
        _validate_exact_certificate(corrupted, "mutated-scope", **expected)


@pytest.mark.parametrize("generation", ["registry-ev-matrix-validated-20261226",
                                        "registry-ev-matrix-validated-20261226-r2"])
def test_validated_generation_binds_every_seat_and_matches_historical_oracle(generation):
    data = _load_policies()
    root = ROOT / "research/strategy_generalization/results" / generation
    if generation.endswith("-r2"):
        generator_hash = hashlib.sha256((ROOT / "research/strategy_generalization/run_registry_ev_matrix.py").read_bytes()).hexdigest()
        contract_hash = hashlib.sha256((ROOT / "research/strategy_generalization/native_certificate_contract.py").read_bytes()).hexdigest()
    else:
        # Preserve the producer identities of the first validation generation.
        generator_hash = "5272a44451285dfeef12aa0457c6b6ea7de8b766d22610c27efa430c3989961c"
        contract_hash = "e191ef2e774be883cfcd03e37b57acc5db007f6648c40255cc2035025cc92468"
    opponents = dict(data["v1_models"])
    opponents["same_aggregate_different_combo_seat0@v2"] = data["v2_models"]["same_aggregate_different_combo_seat0"]
    max_delta = 0.0
    for version, count in (("v1", 24), ("v2", 36)):
        base = root / f"registry-ev-matrix-{version}"
        report_path = base / "matrix-report.json"
        report = json.loads(report_path.read_text())
        manifest = json.loads((base / "dependency-manifest.json").read_text())
        candidate_meta = {entry["candidate_source"]: entry for entry in report["candidate_set"]}
        opponent_meta = {entry["record_hash"]: entry for entry in report["opponent_set"]}
        old = json.loads((ROOT / f"research/strategy_generalization/results/registry-ev-matrix-{version}/matrix-report.json").read_text())
        assert report["dependencies"]["matrix_generator_sha256"] == generator_hash
        assert report["dependencies"]["native_certificate_contract_sha256"] == contract_hash
        assert manifest["dependencies"]["matrix_generator_sha256"] == generator_hash
        assert manifest["report_sha256"] == hashlib.sha256(report_path.read_bytes()).hexdigest()
        pairs = 0
        for candidate, rows in report["candidate_by_opponent"].items():
            for opponent, row in rows.items():
                pairs += 1
                profile_path = ROOT / row["combined_profile_path"]
                cert_info = row["native_fixed_policy_certificate"]
                cert_path = ROOT / cert_info["certificate_path"]
                assert hashlib.sha256(profile_path.read_bytes()).hexdigest() == row["combined_profile_sha256"]
                assert hashlib.sha256(cert_path.read_bytes()).hexdigest() == cert_info["certificate_sha256"]
                profile = json.loads(profile_path.read_text())
                certificate = json.loads(cert_path.read_text())
                assert canonical_profile_hash(profile) == profile["strategy_hash"] == row["combined_policy_hash"]
                assert row["candidate"] == candidate_meta[candidate]
                model_id, separator, revision = opponent.partition("@")
                assert row["opponent"]["model_id"] == model_id
                assert row["opponent"]["revision"] == (revision if separator else "v1")
                assert row["opponent"]["registry_ref"] == {
                    "model_id": model_id, "revision": revision if separator else "v1",
                }
                assert row["opponent"]["record_hash"] in opponent_meta
                assert row["opponent"]["model_id"] == opponent_meta[row["opponent"]["record_hash"]]["model_id"]
                assert row["opponent"]["revision"] == opponent_meta[row["opponent"]["record_hash"]]["revision"]
                assert seat_policy_identity(profile, 1) == seat_policy_identity(data[f"{version}_candidates"][candidate], 1)
                assert seat_policy_identity(profile, 0) == seat_policy_identity(opponents[opponent], 0)
                oracle = exhaustive_pair_policy_values(data["manifest"], profile, data["ranges"])
                native = _validate_exact_certificate(
                    certificate, f"{candidate}__vs__{opponent}",
                    tree_hash=profile["tree_hash"], strategy_hash=profile["strategy_hash"],
                    range_hashes=profile["range_hashes"], board=profile["board"], python_values=oracle,
                )
                assert list(oracle) == row["independent_python_root_ev_chips_by_seat"]
                assert native == row["native_root_ev_chips_by_seat"]
                old_row = old["candidate_by_opponent"][candidate][opponent]
                assert native == old_row["native_root_ev_chips_by_seat"]
                assert list(oracle) == old_row["independent_python_root_ev_chips_by_seat"]
                max_delta = max(max_delta, *(abs(a - b) for a, b in zip(native, oracle)))
        assert pairs == count
    assert max_delta <= 1e-10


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


def test_matrix_generation_refuses_to_replace_existing_evidence(tmp_path):
    with pytest.raises(SolverProfileError, match="historical"):
        build_registry_ev_matrices(tmp_path / "unused", ROOT / "research/strategy_generalization/results")
    (tmp_path / "registry-ev-matrix-v1").mkdir()
    with pytest.raises(SolverProfileError, match="already exists"):
        build_registry_ev_matrices(tmp_path / "unused", tmp_path)


def test_downstream_safety_report_uses_portable_matrix_identity(tmp_path, monkeypatch):
    import safety_constrained_economics as safety

    checkout = tmp_path / "checkout"
    matrix = checkout / "inputs" / "matrix.json"
    matrix.parent.mkdir(parents=True)
    matrix.write_text(json.dumps({
        "schema": "test-matrix",
        "candidate_ev_by_model_chips": {"candidate": {"model": 1.0}},
    }))
    monkeypatch.setattr(safety, "__file__", str(
        checkout / "research/strategy_generalization/safety_constrained_economics.py"
    ))
    result = safety.analyze(matrix, {"model": 1.0}, "candidate", {})
    assert result["source_matrix"]["path"] == "inputs/matrix.json"
    assert result["source_matrix"]["path_scope"] == "repository_relative"
    assert result["source_matrix"]["sha256"] == hashlib.sha256(matrix.read_bytes()).hexdigest()
