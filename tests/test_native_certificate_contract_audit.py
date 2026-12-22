"""Regression checks for the shared native-certificate contract (#555)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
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
