"""Shared fail-closed validation for native PLO4 tree certificates."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

# Callers usually read the comparison tolerance from the artifact under test, so
# the contract caps it: the committed ledgers declare 1e-10 chips.
MAX_COMPARISON_TOLERANCE_CHIPS = 1e-6


class CertificateContractError(ValueError):
    """Native certificate is malformed, stale, or internally inconsistent."""


def _finite(value: Any, label: str, *, nonnegative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CertificateContractError(f"{label} must be a finite number")
    try:
        number = float(value)
    except (OverflowError, ValueError) as error:
        raise CertificateContractError(f"{label} must be a finite number") from error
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
    if certificate.get("mode") != "exact" or certificate.get("guarantee") != "nash":
        raise CertificateContractError("native certificate does not provide an exact Nash guarantee")
    if not all(isinstance(value, str) and value.strip()
               for value in (expected_tree_hash, expected_strategy_hash)):
        raise CertificateContractError("expected tree and strategy hashes must be nonempty strings")
    if certificate.get("tree_hash") != expected_tree_hash:
        raise CertificateContractError("native certificate tree hash differs")
    if certificate.get("strategy_hash") != expected_strategy_hash:
        raise CertificateContractError("native certificate strategy hash differs")
    if (not isinstance(expected_range_hashes, Sequence)
            or isinstance(expected_range_hashes, (str, bytes))
            or len(expected_range_hashes) != 2
            or not all(isinstance(value, str) and value.strip() for value in expected_range_hashes)
            or certificate.get("range_hashes") != list(expected_range_hashes)):
        raise CertificateContractError("native certificate ordered range hashes differ")
    actual_board = certificate.get("board")
    if (not isinstance(expected_board, Sequence)
            or isinstance(expected_board, (str, bytes))
            or len(expected_board) != 5
            or not all(isinstance(card, str) and len(card) == 2
                       and card[0] in "23456789TJQKA" and card[1] in "cdhs"
                       for card in expected_board)
            or len(set(expected_board)) != 5):
        raise CertificateContractError("expected board must contain five cards")
    if (not isinstance(actual_board, str) or len(actual_board) != 10
            or len({actual_board[index:index + 2] for index in range(0, 10, 2)}) != 5
            or sorted(actual_board[index:index + 2] for index in range(0, 10, 2)) != sorted(expected_board)):
        raise CertificateContractError("native certificate board differs")

    tolerance = _finite(comparison_tolerance_chips, "comparison tolerance", nonnegative=True)
    if tolerance > MAX_COMPARISON_TOLERANCE_CHIPS:
        raise CertificateContractError(
            f"comparison tolerance exceeds {MAX_COMPARISON_TOLERANCE_CHIPS:g} chips"
        )
    policy_value = certificate.get("policy_value")
    actual = policy_value.get("chips") if isinstance(policy_value, Mapping) else None
    if (not isinstance(actual, list) or len(actual) != 2
            or not isinstance(expected_root_ev_chips, Sequence)
            or isinstance(expected_root_ev_chips, (str, bytes))
            or len(expected_root_ev_chips) != 2):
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

    gaps = certificate.get("br_gap")
    if not isinstance(gaps, Mapping):
        raise CertificateContractError("native certificate is missing br_gap")
    gap_chips = gaps.get("chips")
    if not isinstance(gap_chips, list) or len(gap_chips) != 2:
        raise CertificateContractError("br_gap.chips must contain two seat values")
    gap_values = [_finite(value, "br_gap.chips[]", nonnegative=True) for value in gap_chips]
    gap_sum = sum(gap_values)
    if not math.isfinite(gap_sum):
        raise CertificateContractError("sum of best-response gaps must be finite")
    relation_tolerance = max(tolerance, 1e-7 * (1.0 + nashconv))
    if abs(gap_sum - nashconv) > relation_tolerance:
        raise CertificateContractError("NashConv differs from the sum of best-response gaps")

    br_value = certificate.get("br_value")
    br_chips = br_value.get("chips") if isinstance(br_value, Mapping) else None
    if not isinstance(br_chips, list) or len(br_chips) != 2:
        raise CertificateContractError("br_value.chips must contain two seat values")
    br_values = [_finite(value, "br_value.chips[]") for value in br_chips]
    for seat, (best_response, policy, gap) in enumerate(zip(br_values, root, gap_values)):
        observed_gap = best_response - policy
        if (not math.isfinite(observed_gap)
                or observed_gap < -relation_tolerance
                or abs(observed_gap - gap) > relation_tolerance):
            raise CertificateContractError(
                f"seat {seat} best-response value does not agree with policy value and br_gap"
            )

    scope = certificate.get("exactness_scope")
    if (not isinstance(scope, Mapping)
            or scope.get("br_mode") != "exact_best_response"
            or scope.get("all_legal_deviations") is not True):
        raise CertificateContractError("certificate exactness scope is not exhaustive")
    return {"policy_value_chips": root, "br_value_chips": br_values,
            "br_gap_chips": gap_values, "nashconv_chips": nashconv,
            "exploitability_chips": exploitability}
