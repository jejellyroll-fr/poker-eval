"""Independently verify finite-prior joint tail certificates with rational arithmetic."""
import argparse
import hashlib
import json
from fractions import Fraction as F
from pathlib import Path


def rational(value):
    if isinstance(value, bool):
        raise ValueError("boolean is not a rational value")
    try:
        return F(value)
    except (ValueError, TypeError, ZeroDivisionError, OverflowError) as error:
        raise ValueError("finite rational value required") from error


def verify(matrix, weights, tail_mass, certificate):
    """Check an attaining prior and a threshold-mixture upper bound.

    No optimization or tail-risk implementation is called. For every prior,
    its upper-tail mean is at most the convex combination of threshold bounds.
    """
    if (not isinstance(matrix, dict) or not matrix or not isinstance(weights, dict) or
            not isinstance(certificate, dict) or any(not isinstance(row, dict) for row in matrix.values())
            or not next(iter(matrix.values()))):
        raise ValueError("empty matrix")
    models = set(next(iter(matrix.values())))
    if any(set(row) != models for row in matrix.values()) or set(weights) - set(matrix):
        raise ValueError("incomplete matrix or unknown policy")
    values = {c: {m: rational(row[m]) for m in models} for c, row in matrix.items()}
    q = {c: rational(weights.get(c, 0)) for c in matrix}
    alpha = rational(tail_mass)
    if min(q.values()) < 0 or sum(q.values()) != 1 or not 0 < alpha <= 1:
        raise ValueError("invalid policy distribution or tail mass")
    if (set(certificate) != {"tail_mean", "attaining_prior", "threshold_dual"} or
            not isinstance(certificate["attaining_prior"], dict) or
            not isinstance(certificate["threshold_dual"], dict)):
        raise ValueError("invalid certificate fields")
    prior = {m: rational(p) for m, p in certificate["attaining_prior"].items()}
    if set(prior) != models or min(prior.values()) < 0 or sum(prior.values()) != 1:
        raise ValueError("invalid attaining prior")
    thresholds = {}
    for t, probability in certificate["threshold_dual"].items():
        t, probability = rational(t), rational(probability)
        if t in thresholds or probability < 0:
            raise ValueError("invalid threshold distribution")
        thresholds[t] = probability
    if not thresholds or sum(thresholds.values()) != 1:
        raise ValueError("invalid threshold distribution")
    regret = {m: {c: max(row[m] for row in values.values()) - values[c][m]
                  for c in values} for m in models}
    atoms = [(regret[m][c], prior[m] * q[c]) for m in models for c in values if prior[m] * q[c]]
    # Evaluate the worst alpha mass directly, splitting the boundary atom.
    remaining, total = alpha, F(0)
    for value, mass in sorted(atoms, reverse=True):
        take = min(remaining, mass)
        total += take * value
        remaining -= take
        if not remaining:
            break
    lower = total / alpha
    upper = max(sum(p * (t + sum(q[c] * max(regret[m][c] - t, 0) for c in values) / alpha)
                    for t, p in thresholds.items()) for m in models)
    claimed = rational(certificate["tail_mean"])
    if lower != claimed or upper != claimed:
        raise ValueError("tail certificate has a nonzero primal/dual gap")
    return {"verified": True, "lower_bound": str(lower), "upper_bound": str(upper)}


def audit_report(source_raw, selection_raw, report_raw):
    from minimax_draw_risk import report as verify_selection

    report = json.loads(report_raw)
    if (report.get("schema") != "pe-minimax-joint-risk/v3" or
            report.get("source_sha256") != hashlib.sha256(source_raw).hexdigest() or
            report.get("selection_sha256") != hashlib.sha256(selection_raw).hexdigest()):
        raise ValueError("report source identity mismatch")
    alpha = report["tail_mass"]
    selection = verify_selection(source_raw, json.loads(selection_raw), report["threshold_chips"], alpha)
    weights = selection["weights"]
    if weights != report["weights"] or set(report["splits"]) != {"training", "heldout"}:
        raise ValueError("report selection or split mismatch")
    source = json.loads(source_raw)
    return {split: verify(source[f"{split}_ev"], weights, alpha,
                          report["splits"][split]["worst_prior_tail_certificate"])
            for split in ("training", "heldout")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "selection", "report"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    try:
        result = audit_report(args.source.read_bytes(), args.selection.read_bytes(), args.report.read_bytes())
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"tail certificate: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
