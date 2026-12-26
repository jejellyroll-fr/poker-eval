"""Regression checks for the shared native-certificate contract (#555)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from native_certificate_contract import (
    CertificateContractError,
    validate_native_plo4_certificate,
)
from opponent_robustness import SolverProfileError, verify_native_certificate_documents

ARTIFACT = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
CERT_DIR = ROOT / "research/strategy_generalization/results/opponent-robustness-v1/native-certificates"


def _mutated_copy(tmp_path: Path, mutate) -> Path:
    cert_dir = tmp_path / "certificates"
    shutil.copytree(CERT_DIR, cert_dir)
    certificate_path = cert_dir / "certified_transfer__vs__target_solver_seat0.json"
    certificate = json.loads(certificate_path.read_text(encoding="utf-8"))
    mutate(certificate)
    certificate_path.write_text(json.dumps(certificate), encoding="utf-8")
    return cert_dir


def test_native_certificate_set_passes_contract():
    result = verify_native_certificate_documents(ARTIFACT, CERT_DIR)
    assert result["status"] == "VERIFIED"
    assert result["profile_count"] == 24


def test_nonfinite_policy_value_is_rejected_with_valid_hashes(tmp_path):
    cert_dir = _mutated_copy(tmp_path, lambda cert: cert["policy_value"]["chips"].__setitem__(1, float("nan")))
    with pytest.raises(SolverProfileError, match="finite"):
        verify_native_certificate_documents(ARTIFACT, cert_dir)


def test_rejected_verdict_is_not_accepted(tmp_path):
    cert_dir = _mutated_copy(tmp_path, lambda cert: cert.__setitem__("verdict", "rejected"))
    with pytest.raises(SolverProfileError, match="certified"):
        verify_native_certificate_documents(ARTIFACT, cert_dir)


def test_altered_nashconv_is_rejected_even_when_policy_hashes_match(tmp_path):
    def mutate(certificate):
        certificate["nashconv"]["chips"] += 1.0

    cert_dir = _mutated_copy(tmp_path, mutate)
    with pytest.raises(SolverProfileError, match="half NashConv"):
        verify_native_certificate_documents(ARTIFACT, cert_dir)


def _contract_fixture() -> tuple[dict, dict]:
    artifact = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    certificate = json.loads(
        (CERT_DIR / "certified_transfer__vs__target_solver_seat0.json")
        .read_text(encoding="utf-8")
    )
    expected = {
        "expected_tree_hash": artifact["target_context"]["tree_hash"],
        "expected_strategy_hash": certificate["strategy_hash"],
        "expected_range_hashes": artifact["target_context"]["range_hashes"],
        "expected_board": artifact["target_context"]["board"],
        "expected_root_ev_chips": [None, None],
        "comparison_tolerance_chips": artifact["native_certification"][
            "comparison_tolerance_chips"
        ],
    }
    return certificate, expected


def test_missing_native_br_gap_is_rejected_even_if_legacy_alias_is_present():
    certificate, expected = _contract_fixture()
    certificate.pop("br_gap")
    certificate["best_response_gap"] = {"chips": [0.0, 0.0]}

    with pytest.raises(CertificateContractError, match="missing br_gap"):
        validate_native_plo4_certificate(certificate, **expected)


def test_zero_nashconv_with_positive_br_gaps_is_rejected():
    certificate, expected = _contract_fixture()
    certificate["nashconv"]["chips"] = 0.0
    certificate["exploitability"]["chips"] = 0.0

    with pytest.raises(CertificateContractError, match="sum of best-response gaps"):
        validate_native_plo4_certificate(certificate, **expected)


def test_br_gap_sum_must_match_nashconv():
    certificate, expected = _contract_fixture()
    certificate["br_gap"]["chips"] = [0.0, 0.0]

    with pytest.raises(CertificateContractError, match="sum of best-response gaps"):
        validate_native_plo4_certificate(certificate, **expected)


@pytest.mark.parametrize("value", [-1.0, float("nan"), float("inf"), True, 10**400])
def test_invalid_br_gap_numbers_are_rejected(value):
    certificate, expected = _contract_fixture()
    certificate["br_gap"]["chips"][0] = value

    with pytest.raises(CertificateContractError):
        validate_native_plo4_certificate(certificate, **expected)


@pytest.mark.parametrize("values", [[1.0], [1.0, 2.0, 3.0]])
def test_br_gap_requires_exactly_two_seat_values(values):
    certificate, expected = _contract_fixture()
    certificate["br_gap"]["chips"] = values

    with pytest.raises(CertificateContractError, match="two seat values"):
        validate_native_plo4_certificate(certificate, **expected)


def test_br_value_must_match_policy_value_and_each_gap():
    certificate, expected = _contract_fixture()
    certificate["br_gap"]["chips"].reverse()

    with pytest.raises(CertificateContractError, match="best-response value"):
        validate_native_plo4_certificate(certificate, **expected)


@pytest.mark.parametrize(
    ("field", "replacement", "message"),
    [
        ("tree_hash", "sha256:wrong", "tree hash differs"),
        ("strategy_hash", "sha256:wrong", "strategy hash differs"),
        ("range_hashes", ["sha256:wrong", "sha256:wrong"], "ordered range hashes differ"),
        ("verdict", "rejected", "not certified and converged"),
        ("mode", "approximate", "exact Nash guarantee"),
        ("guarantee", "heuristic", "exact Nash guarantee"),
    ],
)
def test_identity_and_verdict_mutations_are_rejected(field, replacement, message):
    certificate, expected = _contract_fixture()
    certificate[field] = replacement

    with pytest.raises(CertificateContractError, match=message):
        validate_native_plo4_certificate(certificate, **expected)


@pytest.mark.parametrize("expected_roots", [[], [None], [None, None, None]])
def test_expected_root_vector_requires_two_seat_values(expected_roots):
    certificate, expected = _contract_fixture()
    expected["expected_root_ev_chips"] = expected_roots

    with pytest.raises(CertificateContractError, match="two seat values"):
        validate_native_plo4_certificate(certificate, **expected)


def test_expected_ordered_ranges_require_two_seat_hashes():
    certificate, expected = _contract_fixture()
    expected["expected_range_hashes"] = [certificate["range_hashes"][0]]

    with pytest.raises(CertificateContractError, match="ordered range hashes"):
        validate_native_plo4_certificate(certificate, **expected)


def test_swapped_ordered_range_hashes_are_rejected():
    certificate, expected = _contract_fixture()
    certificate["range_hashes"].reverse()

    with pytest.raises(CertificateContractError, match="ordered range hashes"):
        validate_native_plo4_certificate(certificate, **expected)


def test_changed_board_identity_is_rejected():
    certificate, expected = _contract_fixture()
    certificate["board"] = "2c3c4c5c6c"

    with pytest.raises(CertificateContractError, match="board differs"):
        validate_native_plo4_certificate(certificate, **expected)


def _mutated_artifact(tmp_path: Path, mutate) -> Path:
    artifact = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    mutate(artifact)
    path = tmp_path / "artifact.json"
    path.write_text(json.dumps(artifact), encoding="utf-8")
    return path


def test_empty_ledger_is_not_reported_as_verified(tmp_path):
    def mutate(artifact):
        artifact["native_certification"]["profiles"] = {}
        artifact["native_certification"]["combined_profile_count"] = 0

    with pytest.raises(SolverProfileError, match="every candidate and model"):
        verify_native_certificate_documents(_mutated_artifact(tmp_path, mutate), CERT_DIR)


def test_truncated_ledger_with_matching_count_is_rejected(tmp_path):
    def mutate(artifact):
        ledger = artifact["native_certification"]
        ledger["profiles"].pop(next(iter(ledger["profiles"])))
        ledger["combined_profile_count"] = len(ledger["profiles"])

    with pytest.raises(SolverProfileError, match="every candidate and model"):
        verify_native_certificate_documents(_mutated_artifact(tmp_path, mutate), CERT_DIR)


def test_published_ev_matrix_must_match_the_certified_ledger(tmp_path):
    def mutate(artifact):
        artifact["candidate_ev_by_model_chips"]["certified_transfer"]["target_solver_seat0"] += 1000.0

    with pytest.raises(SolverProfileError, match="published EV matrix"):
        verify_native_certificate_documents(_mutated_artifact(tmp_path, mutate), CERT_DIR)


def test_artifact_cannot_loosen_its_own_comparison_tolerance(tmp_path):
    def mutate(artifact):
        ledger = artifact["native_certification"]
        ledger["comparison_tolerance_chips"] = 1e9
        profile = "certified_transfer__vs__target_solver_seat0"
        ledger["profiles"][profile]["python_hero_root_ev_chips"] += 1000.0
        artifact["candidate_ev_by_model_chips"]["certified_transfer"]["target_solver_seat0"] += 1000.0

    with pytest.raises(SolverProfileError, match="comparison tolerance"):
        verify_native_certificate_documents(_mutated_artifact(tmp_path, mutate), CERT_DIR)
