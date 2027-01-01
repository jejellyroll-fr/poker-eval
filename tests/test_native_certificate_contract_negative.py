"""Boundary and tamper cases of the shared native-certificate contract (#555)."""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from native_certificate_contract import (
    CertificateContractError,
    validate_native_plo4_certificate,
)

BOARD = ["As", "Kd", "Qh", "Jc", "2s"]
CERTIFICATE = {
    "schema": "pe-plo4-tree-certification/v1",
    "verdict": "certified",
    "converged": True,
    "mode": "exact",
    "guarantee": "nash",
    "tree_hash": "tree",
    "strategy_hash": "strategy",
    "range_hashes": ["r0", "r1"],
    "board": "".join(BOARD),
    "policy_value": {"chips": [1.0, -1.0]},
    "nashconv": {"chips": 0.5},
    "exploitability": {"chips": 0.25},
    "br_gap": {"chips": [0.3, 0.2]},
    "br_value": {"chips": [1.3, -0.8]},
    "exactness_scope": {"br_mode": "exact_best_response", "all_legal_deviations": True},
}
EXPECTED = {
    "expected_tree_hash": "tree",
    "expected_strategy_hash": "strategy",
    "expected_range_hashes": ["r0", "r1"],
    "expected_board": BOARD,
    "expected_root_ev_chips": [1.0, -1.0],
    "comparison_tolerance_chips": 1e-9,
}


def _run(changes=None, expected=None):
    certificate = copy.deepcopy(CERTIFICATE)
    certificate.update(changes or {})
    return validate_native_plo4_certificate(certificate, **{**EXPECTED, **(expected or {})})


def test_reference_certificate_is_accepted():
    assert _run()["nashconv_chips"] == 0.5


@pytest.mark.parametrize("changes,message", [
    ({"schema": "pe-plo4-tree-certification/v2"}, "unsupported native certificate schema"),
    ({"converged": 1}, "not certified and converged"),
    ({"mode": "sampled"}, "exact Nash guarantee"),
    ({"guarantee": "cce"}, "exact Nash guarantee"),
    ({"tree_hash": "other"}, "tree hash differs"),
    ({"strategy_hash": "other"}, "strategy hash differs"),
    ({"range_hashes": ["r1", "r0"]}, "range hashes differ"),
    ({"board": "AsKdQhJc3s"}, "board differs"),
    ({"board": "AsKdQhJcJc"}, "board differs"),
    ({"policy_value": None}, "policy_value.chips"),
    ({"policy_value": {"chips": [1.0]}}, "policy_value.chips"),
    ({"policy_value": {"chips": [True, -1.0]}}, "finite number"),
    ({"policy_value": {"chips": [1.0, -1.01]}}, "seat 1 root EV differs"),
    ({"nashconv": None}, "NashConv and exploitability evidence are required"),
    ({"exploitability": 0.25}, "NashConv and exploitability evidence are required"),
    ({"nashconv": {"chips": -0.5}}, "nonnegative"),
    ({"exploitability": {"chips": 0.2501}}, "half NashConv"),
    ({"br_gap": None}, "missing br_gap"),
    ({"br_gap": {"chips": [0.5]}}, "br_gap.chips"),
    ({"br_gap": {"chips": [1e308, 1e308]}}, "must be finite"),
    ({"br_gap": {"chips": [0.3, 0.21]}}, "sum of best-response gaps"),
    ({"br_value": {"chips": [1.3]}}, "br_value.chips"),
    ({"br_value": {"chips": [1.31, -0.8]}}, "seat 0 best-response value"),
    ({"exactness_scope": None}, "not exhaustive"),
    ({"exactness_scope": {"br_mode": "exact_best_response",
                          "all_legal_deviations": False}}, "not exhaustive"),
    ({"exactness_scope": {"br_mode": "sampled",
                          "all_legal_deviations": True}}, "not exhaustive"),
])
def test_altered_certificate_is_rejected_for_its_own_reason(changes, message):
    with pytest.raises(CertificateContractError, match=re.escape(message)):
        _run(changes)


@pytest.mark.parametrize("certificate", [None, [], "certified"])
def test_non_object_certificate_is_rejected(certificate):
    with pytest.raises(CertificateContractError, match="must be an object"):
        validate_native_plo4_certificate(certificate, **EXPECTED)


@pytest.mark.parametrize("expected,message", [
    ({"expected_board": BOARD[:4]}, "expected board must contain five cards"),
    ({"expected_range_hashes": "r0"}, "range hashes differ"),
    ({"expected_root_ev_chips": [1.0]}, "policy_value.chips"),
    ({"comparison_tolerance_chips": float("inf")}, "finite"),
    ({"comparison_tolerance_chips": -1.0}, "nonnegative"),
])
def test_unusable_expectations_are_rejected(expected, message):
    with pytest.raises(CertificateContractError, match=re.escape(message)):
        _run(expected=expected)


def test_root_ev_at_exactly_the_tolerance_is_accepted():
    step = 2.0 ** -30  # exactly representable next to 1.0 and below any sane cap
    _run(expected={"expected_root_ev_chips": [1.0 + step, -1.0],
                   "comparison_tolerance_chips": step})


@pytest.mark.parametrize("changes", [
    {"mode": "sampled"},
    {"guarantee": "heuristic"},
    {"policy_value": {"chips": [float("nan"), -1.0]}},
    {"br_value": {"chips": [1.4, -0.8]}},
    {"br_gap": {"chips": [0.2, 0.3]}},
])
def test_solver_profile_reader_rejects_inconsistent_exact_evidence(changes):
    from solver_profiles import SolverProfileError, validate_certificate

    certificate = copy.deepcopy(CERTIFICATE)
    certificate.update(changes)
    with pytest.raises(SolverProfileError):
        validate_certificate(
            certificate, expected_tree_hash="tree", expected_strategy_hash="strategy",
            expected_range_hashes=["r0", "r1"], board="".join(BOARD), label="test",
        )


@pytest.mark.parametrize("expected", [
    {"expected_tree_hash": None},
    {"expected_strategy_hash": ""},
    {"expected_range_hashes": ["r0", ""]},
    {"expected_board": ["As", "Kd", "Qh", "Jc", "Jc"]},
    {"expected_board": ["As", "Kd", "Qh", "Jc", "XX"]},
])
def test_invalid_expected_identity_is_rejected(expected):
    with pytest.raises(CertificateContractError):
        _run(expected=expected)


@pytest.mark.parametrize("changes", [
    {"nashconv": {"chips": 0.5, "mbb_per_game": float("inf")}},
    {"exploitability": {"chips": 0.25, "percent_of_reference_pot": True}},
    {"br_gap": {"chips": [0.3, 0.2], "mbb_per_game": [float("nan"), 1]}},
])
def test_solver_profile_reader_rejects_nonfinite_derived_units(changes):
    from solver_profiles import SolverProfileError, validate_certificate

    certificate = copy.deepcopy(CERTIFICATE)
    certificate.update(changes)
    with pytest.raises(SolverProfileError):
        validate_certificate(
            certificate, expected_tree_hash="tree", expected_strategy_hash="strategy",
            expected_range_hashes=["r0", "r1"], board="".join(BOARD), label="test",
        )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_direct_certificate_rejects_all_nonfinite_root_values(value):
    with pytest.raises(CertificateContractError, match="finite"):
        _run({"policy_value": {"chips": [value, -1.0]}})
