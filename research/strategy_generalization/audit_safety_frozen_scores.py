"""Audit the arithmetic of frozen safety selection and held-out scores."""

import argparse
import hashlib
import json
from fractions import Fraction
from pathlib import Path

from minimax_regret_independent_oracle import independent_minimax_regret
from safety_constrained_selection import prepare, solve, verify_certificate


def frozen_constraints():
    def regret(value):
        return {"type": "max_regret", "value": value}
    downside = [{"type": "max_downside", "model": model, "reference": "r0", "value": "1/2"}
                for model in ("overfold_stress_seat0", "underfold_stress_seat0")]
    return {"regret_0.6": [regret("3/5")], "regret_0.1": [regret("1/10")],
            "regret_1.5": [regret("3/2")], "joint": [regret("3/5"), *downside],
            "joint_1.5": [regret("3/2"), *downside]}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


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


def audit_baselines(training, baselines, nominal, prior):
    if set(baselines) != {"nominal_pure", "pure_minimax", "mixed_minimax"}:
        raise ValueError("baseline identity mismatch")
    models = sorted(next(iter(training.values())))
    values = {c: {m: Fraction(training[c][m]) for m in models} for c in training}
    best = {m: max(values[c][m] for c in values) for m in models}
    pure_minimax = min(values, key=lambda c: (max(best[m] - values[c][m] for m in models), c))
    weights = {}
    for name, solution in baselines.items():
        if solution.get("status") != "optimal" or set(solution.get("weights", {})) != set(values):
            raise ValueError("invalid baseline weights")
        q = {c: Fraction(w) for c, w in solution["weights"].items()}
        if min(q.values()) < 0 or sum(q.values()) != 1:
            raise ValueError("invalid baseline weights")
        weights[name] = q
    for name, chosen in (("nominal_pure", nominal), ("pure_minimax", pure_minimax)):
        if any(weights[name][c] != int(c == chosen) for c in values):
            raise ValueError("pure baseline selection mismatch")
    certificate = independent_minimax_regret(training, exact_certificate=True)["exact_certificate"]
    dual = {m: Fraction(w) for m, w in certificate["dual_model_weights"].items()}
    if set(dual) != set(models) or min(dual.values()) < 0 or sum(dual.values()) != 1:
        raise ValueError("invalid independent minimax dual")
    lower_bound = sum(dual[m] * best[m] for m in models) - max(
        sum(dual[m] * values[c][m] for m in models) for c in values)
    q = weights["mixed_minimax"]
    risk = max(best[m] - sum(q[c] * values[c][m] for c in values) for m in models)
    if risk != lower_bound or risk != Fraction(certificate["regret_chips"]):
        raise ValueError("mixed baseline is not minimax")
    # The producer breaks minimax ties by nominal EV. Verify that objective too.
    optimum = solve(training, prior, [{"type": "max_regret", "value": risk}])
    nominal_value = sum(prior[m] * sum(q[c] * values[c][m] for c in values) for m in models)
    if optimum["status"] != "optimal" or nominal_value != Fraction(optimum["nominal_ev_chips"]):
        raise ValueError("mixed baseline nominal tie-break mismatch")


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
    if (constraints != frozen_constraints() or set(constraints) != set(report["training_solutions"])
            or set(constraints) != set(report["heldout_scores"])):
        raise ValueError("constraint scenario mismatch")
    for name, encoded in constraints.items():
        limits = [{**item, "value": Fraction(item["value"])} for item in encoded]
        solution = report["training_solutions"][name]
        if solution["status"] == "optimal":
            _, _, _, _, floors, _, _ = prepare(training, prior, limits)
            if (solution.get("schema") != "pe-safety-constrained-selection/v1" or
                    solution.get("semantics") != report["semantics"] or
                    solution.get("prior") != {m: str(v) for m, v in prior.items()} or
                    solution.get("ev_floors_chips") != {m: str(v) for m, v in floors.items()}):
                raise ValueError("certificate metadata mismatch")
            verify_certificate(training, prior, limits, solution)
        elif solution["status"] != "infeasible" or solve(training, prior, limits) != solution:
            raise ValueError("invalid infeasibility claim")
        caps = [item["value"] for item in limits if item["type"] == "max_regret"]
        cap = min(caps) if caps else None
        if score_independently(held, solution, nominal, cap) != report["heldout_scores"][name]:
            raise ValueError("held-out constrained score mismatch")
    if set(report["training_baselines"]) != set(report["heldout_baseline_scores"]):
        raise ValueError("baseline identity mismatch")
    audit_baselines(training, report["training_baselines"], nominal, prior)
    for name, solution in report["training_baselines"].items():
        if score_independently(held, solution, nominal, None) != report["heldout_baseline_scores"][name]:
            raise ValueError("held-out baseline score mismatch")
    return {"constrained_scenarios": len(constraints), "baselines": len(report["training_baselines"]),
            "scope": "Exact arithmetic and training certificates only; source EV and native evidence are not re-evaluated."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(json.loads(args.report.read_text(), object_pairs_hook=unique_object)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
