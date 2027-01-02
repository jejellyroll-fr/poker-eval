"""Audit the value of a native normalized policy against fixed action values.

Projection arithmetic is exact rational arithmetic. The bound covers native
normalization error, not errors in the supplied action values or solver EV.
"""
import argparse
from fractions import Fraction
import json
import math
from pathlib import Path

from .cpu_numeric_budget import (CASES, audit_report, f32, observed_number,
                                 reduction_interval)
from .numerical_budget import F32, Interval, within_tolerance


def policy_value(left, values, kernel):
    """Use the probe's regret inputs as weights and its second vector as values."""
    if not left or len(left) != len(values) or not all(math.isfinite(x) for x in (*left, *values)):
        raise ValueError("invalid policy value inputs")
    weights = [max(Fraction(0), Fraction.from_float(f32(x))) for x in left]
    values = list(map(Fraction.from_float, values))
    mass = sum(weights, Fraction(0))
    policy = list(map(observed_number, kernel["policy"]))
    if type(kernel["normalized"]) is not bool or kernel["normalized"] != (mass > 0):
        raise ValueError("invalid normalization status")
    if len(policy) != (len(weights) if mass else 0) or any(p < 0 for p in policy):
        raise ValueError("invalid policy")
    if any(x > 0 and w == 0 for x, w in zip(left, weights, strict=True)):
        return {"status": "input_support_lost"}
    if not mass:
        return {"status": "zero_mass_refused"}
    if any(w == 0 and p != 0 for w, p in zip(weights, policy, strict=True)):
        raise ValueError("policy assigns mass to zero positive support")
    denominator = reduction_interval(weights, F32, 4 * len(weights) + 64).clip_nonnegative()
    if denominator.low <= 0:
        return {"status": "unverified_thin_mass"}
    probabilities = [Interval.point(w).divide_positive(denominator).rounded(F32) for w in weights]
    if any(not bound.contains(p) for bound, p in zip(probabilities, policy, strict=True)):
        raise ValueError("policy outside normalization bound")
    reference = sum((w * v for w, v in zip(weights, values, strict=True)), Fraction(0)) / mass
    observed = sum((p * v for p, v in zip(policy, values, strict=True)), Fraction(0))
    bound = Interval.point(0)
    for probability, value in zip(probabilities, values, strict=True):
        bound = bound.add(probability.multiply(Interval.point(value)))
    return {"status": "bounded", "reference": str(reference), "observed": str(observed),
            "absolute_error": str(abs(observed - reference)),
            "bound": [str(bound.low), str(bound.high)],
            "observed_budget_pass": within_tolerance(Interval.point(observed), reference,
                                                       absolute="1e-6", relative="1e-5"),
            "budget_pass": within_tolerance(bound, reference, absolute="1e-6", relative="1e-5")}


def report_values(report):
    audit_report(report)
    cases = {}
    for case, (left, values) in CASES.items():
        evidence = report["cases"][case]
        if evidence["status"] != "evaluated":
            cases[case] = {"status": evidence["status"]}
            continue
        cases[case] = {row["kernel"]: policy_value(left, values, row)
                       for row in evidence["raw_observation"]["kernels"]}
    return {"schema": "pac-policy-value-budget/v1", "binary_sha256": report["binary_sha256"],
            "precision_path": report["precision_path"], "cases": cases,
            "scope": "exact projection of normalized policy onto supplied action values"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="v3 CPU numeric probe report")
    args = parser.parse_args()
    try:
        print(json.dumps(report_values(json.loads(args.report.read_text(encoding="utf-8"))), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"policy value budget: {error}\n")


if __name__ == "__main__":
    main()
