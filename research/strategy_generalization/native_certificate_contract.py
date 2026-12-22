"""Shared fail-closed validation for native PLO4 tree certificates."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any


class CertificateContractError(ValueError):
    """Native certificate is malformed, stale, or internally inconsistent."""


def _finite(value: Any, label: str, *, nonnegative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CertificateContractError(f"{label} must be a finite number")
    number = float(value)
    if not math.isfinite(number) or (nonnegative and number < 0):
        raise CertificateContractError(f"{label} must be finite" + (" and nonnegative" if nonnegative else ""))
    return number


def validate_native_plo4_certificate(
    certificate: Any,
    *,
    expected_tree_hash: str,
    expected_strategy_hash: str,
    expected_range_hashes: Sequence[str],
    expected_board: Sequence[str],
    expected_root_ev_chips: Sequence[float | None],
    comparison_tolerance_chips: float,
) -> dict[str, Any]:
    """Validate identity, success state, numerical evidence, and exactness scope."""
    if not isinstance(certificate, Mapping):
        raise CertificateContractError("certificate must be an object")
    if certificate.get("schema") != "pe-plo4-tree-certification/v1":
        raise CertificateContractError("unsupported native certificate schema")
    if certificate.get("verdict") != "certified" or certificate.get("converged") is not True:
        raise CertificateContractError("native certificate is not certified and converged")
    if certificate.get("tree_hash") != expected_tree_hash:
        raise CertificateContractError("native certificate tree hash differs")
    if certificate.get("strategy_hash") != expected_strategy_hash:
        raise CertificateContractError("native certificate strategy hash differs")
    if certificate.get("range_hashes") != list(expected_range_hashes):
        raise CertificateContractError("native certificate ordered range hashes differ")
    actual_board = certificate.get("board")
    if (not isinstance(actual_board, str) or len(actual_board) != 10
            or len({actual_board[index:index + 2] for index in range(0, 10, 2)}) != 5
            or sorted(actual_board[index:index + 2] for index in range(0, 10, 2)) != sorted(expected_board)):
        raise CertificateContractError("native certificate board differs")

    tolerance = _finite(comparison_tolerance_chips, "comparison tolerance", nonnegative=True)
    policy_value = certificate.get("policy_value")
    actual = policy_value.get("chips") if isinstance(policy_value, Mapping) else None
    if not isinstance(actual, list) or len(actual) != 2 or len(expected_root_ev_chips) != 2:
        raise CertificateContractError("policy_value.chips must contain two seat values")
    root = [_finite(value, "policy_value.chips[]") for value in actual]
    for seat, expected in enumerate(expected_root_ev_chips):
        if expected is not None and abs(root[seat] - _finite(expected, "expected root EV[]")) > tolerance:
            raise CertificateContractError(f"native seat {seat} root EV differs from independent ledger")

    nashconv_obj = certificate.get("nashconv")
    exploitability_obj = certificate.get("exploitability")
    if not isinstance(nashconv_obj, Mapping) or not isinstance(exploitability_obj, Mapping):
        raise CertificateContractError("NashConv and exploitability evidence are required")
    nashconv = _finite(nashconv_obj.get("chips"), "nashconv.chips", nonnegative=True)
    exploitability = _finite(exploitability_obj.get("chips"), "exploitability.chips", nonnegative=True)
    if abs(exploitability - nashconv / 2.0) > max(tolerance, 1e-7 * (1.0 + nashconv)):
        raise CertificateContractError("exploitability does not equal half NashConv")

    gaps = certificate.get("best_response_gap")
    if gaps is not None:
        chips = gaps.get("chips") if isinstance(gaps, Mapping) else None
        if not isinstance(chips, list) or len(chips) != 2:
            raise CertificateContractError("best_response_gap.chips must contain two seat values")
        gap_values = [_finite(value, "best_response_gap.chips[]", nonnegative=True) for value in chips]
        if abs(sum(gap_values) - nashconv) > max(tolerance, 1e-7 * (1.0 + nashconv)):
            raise CertificateContractError("NashConv differs from the sum of best-response gaps")

    scope = certificate.get("exactness_scope")
    if (not isinstance(scope, Mapping)
            or scope.get("br_mode") != "exact_best_response"
            or scope.get("all_legal_deviations") is not True):
        raise CertificateContractError("certificate exactness scope is not exhaustive")
    return {"policy_value_chips": root, "nashconv_chips": nashconv,
            "exploitability_chips": exploitability}
