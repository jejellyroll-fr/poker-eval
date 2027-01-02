"""Audit the arithmetic of frozen safety selection and held-out scores."""

import argparse
import hashlib
import json
from fractions import Fraction
from pathlib import Path

from safety_constrained_selection import solve, verify_certificate


def score_independently(matrix, solution, nominal, cap):
    if solution["status"] == "infeasible":
        return None
    if solution["status"] != "optimal":
        raise ValueError("unsupported solution status")
    weights = {c: Fraction(w) for c, w in solution["weights"].items()}
    if set(weights) != set(matrix) or min(weights.values()) < 0 or sum(weights.values()) != 1:
        raise ValueError("invalid frozen mixture")
    result = {}
    for model in sorted(next(iter(matrix.values()))):
        values = {c: Fraction(matrix[c][model]) for c in matrix}
        value = sum(weights[c] * values[c] for c in matrix)
        regret = max(values.values()) - value
        result[model] = {"ev_chips": str(value), "regret_chips": str(regret),
                         "cap_exceeded": regret > cap if cap is not None else None,
                         "delta_vs_training_nominal_pure_chips": str(value - values[nominal]),
                         "downside_vs_reference_chips": str(max(Fraction(0), values["r0"] - value))}
    return result


def audit(report):
    if (report["schema"] != "pe-safety-semantic-holdout/v1"
            or report["semantics"] != "sample_complete_policy_once_before_hand_then_keep_fixed"
            or report["prior"] != "uniform_training_model_ids"
            or report["training_tree"] == report["heldout_tree"]):
        raise ValueError("invalid report identity or split")
    training, held = report["training_ev"], report["heldout_ev"]
    raw = json.dumps(training, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if hashlib.sha256(raw).hexdigest() != report["training_matrix_sha256"]:
        raise ValueError("training matrix digest mismatch")
    candidates = set(training)
    if not candidates or "r0" not in candidates or any(set(report[key]) != candidates for key in (
            "heldout_ev", "rules", "training_policy_hashes", "heldout_policies")):
        raise ValueError("candidate identity mismatch")
    for matrix in (training, held):
        models = set(next(iter(matrix.values())))
        if not models or any(set(row) != models for row in matrix.values()):
            raise ValueError("incomplete matrix")
        for row in matrix.values():
            for value in row.values():
                Fraction(value)  # Reject nonfinite or invalid values.
    models = sorted(next(iter(training.values())))
    prior = {m: Fraction(1, len(models)) for m in models}
    nominal = min(training, key=lambda c: (-sum(prior[m] * Fraction(training[c][m]) for m in models), c))
    if nominal != report["training_nominal_pure"]:
        raise ValueError("nominal selection mismatch")
    constraints = report["training_constraints"]
    if set(constraints) != set(report["training_solutions"]) or set(constraints) != set(report["heldout_scores"]):
        raise ValueError("constraint scenario mismatch")
    for name, encoded in constraints.items():
        limits = [{**item, "value": Fraction(item["value"])} for item in encoded]
        solution = report["training_solutions"][name]
        if solution["status"] == "optimal":
            verify_certificate(training, prior, limits, solution)
        elif solution["status"] != "infeasible" or solve(training, prior, limits)["status"] != "infeasible":
            raise ValueError("invalid infeasibility claim")
        caps = [item["value"] for item in limits if item["type"] == "max_regret"]
        cap = min(caps) if caps else None
        if score_independently(held, solution, nominal, cap) != report["heldout_scores"][name]:
            raise ValueError("held-out constrained score mismatch")
    if set(report["training_baselines"]) != set(report["heldout_baseline_scores"]):
        raise ValueError("baseline identity mismatch")
    for name, solution in report["training_baselines"].items():
        if score_independently(held, solution, nominal, None) != report["heldout_baseline_scores"][name]:
            raise ValueError("held-out baseline score mismatch")
    return {"constrained_scenarios": len(constraints), "baselines": len(report["training_baselines"]),
            "scope": "Exact arithmetic and training certificates only; source EV and native evidence are not re-evaluated."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(json.loads(args.report.read_text())), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
