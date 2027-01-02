"""Checked arithmetic for descriptive probability-weighted reports."""

from fractions import Fraction
from math import fsum, isfinite


def _as_float(value):
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError("report arithmetic overflow") from error
    if not isfinite(result) or (value and result == 0):
        raise ValueError("report arithmetic overflow or underflow")
    return result


def checked_product(*values):
    """Reject positive exposure lost to floating-point underflow."""
    result = Fraction(1)
    for value in values:
        result *= Fraction(value)
    return _as_float(result)


def finite_sum(values):
    try:
        result = fsum(values)
    except OverflowError as error:
        raise ValueError("report arithmetic overflow") from error
    if not isfinite(result):
        raise ValueError("report arithmetic overflow")
    return result


def weighted_mean(pairs):
    """Round only the final ratio, preserving tiny products and signed cancellation."""
    mass = Fraction(0)
    total = Fraction(0)
    for weight, value in pairs:
        weight = Fraction(weight)
        mass += weight
        total += weight * Fraction(value)
    return None if not mass else _as_float(total / mass)
