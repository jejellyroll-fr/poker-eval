"""Measure finite policy-draw regret tails for a frozen minimax mixture."""

import argparse
import hashlib
import json
from fractions import Fraction
from pathlib import Path

from minimax_regret_independent_oracle import independent_minimax_regret
from safety_constrained_selection import verify_certificate


def verify_selection(source, selection):
    training = source["training_ev"]
    raw = json.dumps(training, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if hashlib.sha256(raw).hexdigest() != source["training_matrix_sha256"]:
        raise ValueError("training matrix digest mismatch")
    models = sorted(next(iter(training.values())))
    prior = {m: Fraction(1, len(models)) for m in models}
    best = {m: max(Fraction(row[m]) for row in training.values()) for m in models}
    solution = selection["training_solution"]
    weights = {c: Fraction(w) for c, w in solution["weights"].items()}
    if set(weights) - set(training) or min(weights.values()) < 0 or sum(weights.values()) != 1:
        raise ValueError("invalid frozen mixture")
    risk = max(best[m] - sum(w * Fraction(training[c][m]) for c, w in weights.items()) for m in models)
    if risk != Fraction(solution["max_regret_chips"]):
        raise ValueError("frozen minimax risk mismatch")
    certificate = independent_minimax_regret(training, exact_certificate=True)["exact_certificate"]
    dual = {m: Fraction(w) for m, w in certificate["dual_model_weights"].items()}
    if set(dual) != set(models) or min(dual.values()) < 0 or sum(dual.values()) != 1:
        raise ValueError("invalid minimax dual")
    bound = sum(dual[m] * best[m] for m in models) - max(
        sum(dual[m] * Fraction(row[m]) for m in models) for row in training.values())
    if risk != bound:
        raise ValueError("frozen mixture is not minimax")
    floors = [{"type": "min_ev", "model": m, "value": best[m] - risk} for m in models]
    witness = solution["feasibility_witness"]
    verify_certificate(training, prior, floors, witness)
    nominal = sum(prior[m] * sum(w * Fraction(training[c][m]) for c, w in weights.items()) for m in models)
    if nominal != Fraction(witness["nominal_ev_chips"]) or nominal != Fraction(solution["nominal_ev_chips"]):
        raise ValueError("frozen minimax nominal tie-break mismatch")


def tail_mean(distribution, tail_mass):
    """Mean of the worst tail_mass probability, splitting boundary atoms."""
    tail_mass = Fraction(tail_mass)
    if not 0 < tail_mass <= 1:
        raise ValueError("tail mass must be in (0, 1]")
    atoms = [(Fraction(value), Fraction(weight)) for value, weight in distribution]
    if not atoms or any(weight < 0 for _, weight in atoms) or sum(w for _, w in atoms) != 1:
        raise ValueError("invalid distribution")
    remaining, total = tail_mass, Fraction(0)
    for value, weight in sorted(atoms, reverse=True):
        take = min(remaining, weight)
        total += take * value
        remaining -= take
        if not remaining:
            break
    return total / tail_mass


def assess(matrix, weights, threshold, tail_mass):
    threshold, tail_mass = Fraction(threshold), Fraction(tail_mass)
    if threshold < 0 or not 0 < tail_mass <= 1 or not matrix:
        raise ValueError("invalid risk parameters")
    if set(weights) - set(matrix):
        raise ValueError("unknown policy in frozen mixture")
    q = {c: Fraction(weights.get(c, 0)) for c in matrix}
    if min(q.values()) < 0 or sum(q.values()) != 1:
        raise ValueError("invalid frozen mixture")
    models = sorted(next(iter(matrix.values())))
    if not models or any(set(row) != set(models) for row in matrix.values()):
        raise ValueError("incomplete matrix")
    rows = {}
    for model in models:
        best = max(Fraction(matrix[c][model]) for c in matrix)
        atoms = [(best - Fraction(matrix[c][model]), q[c]) for c in matrix if q[c] > 0]
        mean = sum(value * weight for value, weight in atoms)
        rows[model] = {"mean_regret": str(mean), "tail_mean_regret": str(tail_mean(atoms, tail_mass)),
                       "worst_realized_regret": str(max(value for value, _ in atoms)),
                       "probability_above_threshold": str(sum(w for v, w in atoms if v > threshold)),
                       "variance": str(sum(w * (v - mean) ** 2 for v, w in atoms))}
    return {"models": rows, "worst_model_mean_regret": str(max(Fraction(r["mean_regret"]) for r in rows.values())),
            "worst_model_tail_mean_regret": str(max(Fraction(r["tail_mean_regret"]) for r in rows.values())),
            "observed_draw_mean_regret": str(sum(q[c] * max(
                max(Fraction(matrix[k][m]) for k in matrix) - Fraction(matrix[c][m]) for m in models) for c in q))}


def report(source_raw, selection, threshold, tail_mass):
    source = json.loads(source_raw)
    if (selection["schema"] != "pe-minimax-semantic-holdout/v1"
            or selection["source_report_sha256"] != hashlib.sha256(source_raw).hexdigest()
            or selection["source_training_matrix_sha256"] != source["training_matrix_sha256"]
            or selection["training_policy_hashes"] != source["training_policy_hashes"]
            or selection["heldout_policy_hashes"] != {c: r["policy_hash"] for c, r in source["heldout_policies"].items()}
            or selection["training_tree"] != source["training_tree"]
            or selection["heldout_tree"] != source["heldout_tree"]):
        raise ValueError("selection source identity mismatch")
    verify_selection(source, selection)
    weights = selection["training_solution"]["weights"]
    return {"schema": "pe-minimax-draw-risk/v1", "source_report_sha256": hashlib.sha256(source_raw).hexdigest(),
            "threshold_chips": str(Fraction(threshold)), "tail_mass": str(Fraction(tail_mass)),
            "weights": weights, "training": assess(source["training_ev"], weights, threshold, tail_mass),
            "heldout": assess(source["heldout_ev"], weights, threshold, tail_mass),
            "scope": "Exact distribution over complete-policy draws within each declared model. "
                     "Variance is draw variance in chips squared, not population uncertainty."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--selection", type=Path, required=True)
    parser.add_argument("--threshold", default="1", help="strict exceedance threshold in chips")
    parser.add_argument("--tail-mass", default="1/5", help="worst-tail probability mass")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = report(args.source.read_bytes(), json.loads(args.selection.read_text()), args.threshold, args.tail_mass)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
