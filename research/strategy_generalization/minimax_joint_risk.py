"""Evaluate frozen policy draws under explicit finite opponent-model priors."""
import argparse
import hashlib
import json
from fractions import Fraction
from pathlib import Path

from minimax_draw_risk import report as verify_draw_report, tail_mean


def distribution_risk(atoms, threshold, tail_mass):
    threshold = Fraction(threshold)
    if threshold < 0:
        raise ValueError("threshold must be nonnegative")
    atoms = [(Fraction(value), Fraction(weight)) for value, weight in atoms]
    tail = tail_mean(atoms, tail_mass)
    mean = sum(value * weight for value, weight in atoms)
    return {"mean": mean, "variance": sum(w * (v - mean) ** 2 for v, w in atoms),
            "tail_mean": tail, "exceedance": sum(w for v, w in atoms if v > threshold)}


def joint_risk(matrix, policy_weights, prior, threshold, tail_mass):
    if not matrix or not next(iter(matrix.values())):
        raise ValueError("empty matrix")
    models = set(next(iter(matrix.values())))
    if any(set(row) != models for row in matrix.values()) or set(prior) != models:
        raise ValueError("incomplete matrix or model prior")
    if set(policy_weights) - set(matrix):
        raise ValueError("unknown policy")
    p = {m: Fraction(prior[m]) for m in models}
    q = {c: Fraction(policy_weights.get(c, 0)) for c in matrix}
    if min(p.values()) < 0 or min(q.values()) < 0 or sum(p.values()) != 1 or sum(q.values()) != 1:
        raise ValueError("invalid probability distribution")
    best = {m: max(Fraction(row[m]) for row in matrix.values()) for m in models}
    conditional = {}
    atoms = []
    for model in sorted(models):
        model_atoms = [(best[model] - Fraction(matrix[c][model]), q[c]) for c in sorted(q) if q[c]]
        conditional[model] = distribution_risk(model_atoms, threshold, tail_mass)
        atoms.extend((value, weight * p[model]) for value, weight in model_atoms if p[model])
    joint = distribution_risk(atoms, threshold, tail_mass)
    within = sum(p[m] * conditional[m]["variance"] for m in models)
    between = sum(p[m] * (conditional[m]["mean"] - joint["mean"]) ** 2 for m in models)
    if joint["variance"] != within + between:
        raise ValueError("variance decomposition failed")
    return {"prior": {m: str(p[m]) for m in sorted(models)},
            "joint": {k: str(v) for k, v in joint.items()},
            "within_model_draw_variance": str(within), "between_model_mean_variance": str(between)}


def build_report(source_raw, selection_raw, threshold, tail_mass):
    selection = json.loads(selection_raw)
    # Verify source identity and the frozen minimax and nominal certificates first.
    verified = verify_draw_report(source_raw, selection, threshold, tail_mass)
    source = json.loads(source_raw)
    weights = verified["weights"]
    training = source["training_ev"]
    models = sorted(next(iter(training.values())))
    best = {m: max(Fraction(row[m]) for row in training.values()) for m in models}
    pure_regrets = {c: max(best[m] - Fraction(row[m]) for m in models)
                    for c, row in training.items()}
    pure = sorted(c for c, regret in pure_regrets.items() if regret == min(pure_regrets.values()))
    splits = {}
    for name in ("training", "heldout"):
        matrix = source[f"{name}_ev"]
        models = sorted(next(iter(matrix.values())))
        uniform = {m: Fraction(1, len(models)) for m in models}
        priors = {"uniform": uniform}
        for selected in models:
            priors[f"point:{selected}"] = {m: Fraction(m == selected) for m in models}
        scenarios = {label: joint_risk(matrix, weights, prior, threshold, tail_mass)
                     for label, prior in sorted(priors.items())}
        point_means = [Fraction(scenarios[f"point:{m}"]["joint"]["mean"]) for m in models]
        point_exceed = [Fraction(scenarios[f"point:{m}"]["joint"]["exceedance"]) for m in models]
        point_tails = [Fraction(scenarios[f"point:{m}"]["joint"]["tail_mean"]) for m in models]
        baselines = {}
        for candidate in pure:
            baseline = {label: joint_risk(matrix, {candidate: 1}, prior, threshold, tail_mass)
                        for label, prior in sorted(priors.items())}
            baselines[candidate] = {
                "scenarios": baseline,
                "mixture_minus_pure_uniform": {
                    metric: str(Fraction(scenarios["uniform"]["joint"][metric]) -
                                Fraction(baseline["uniform"]["joint"][metric]))
                    for metric in ("mean", "tail_mean", "exceedance")}}
        upper_tail = max(max(Fraction(row[m]) for row in matrix.values()) - Fraction(matrix[c][m])
                         for c in matrix if Fraction(weights.get(c, 0)) > 0 for m in models)
        splits[name] = {"scenarios": scenarios,
                        "all_priors_mean_range": [str(min(point_means)), str(max(point_means))],
                        "all_priors_exceedance_range": [str(min(point_exceed)), str(max(point_exceed))],
                        "max_point_prior_tail_mean": str(max(point_tails)),
                        "tail_mean_upper_bound_all_priors": str(upper_tail),
                        "uniform_exceedance": scenarios["uniform"]["joint"]["exceedance"],
                        "pure_baselines": baselines}
    degradation = {
        metric: str(Fraction(splits["heldout"]["scenarios"]["uniform"]["joint"][metric]) -
                    Fraction(splits["training"]["scenarios"]["uniform"]["joint"][metric]))
        for metric in ("mean", "tail_mean", "exceedance")}
    return {"schema": "pe-minimax-joint-risk/v2",
            "source_sha256": hashlib.sha256(source_raw).hexdigest(),
            "selection_sha256": hashlib.sha256(selection_raw).hexdigest(),
            "threshold_chips": str(Fraction(threshold)), "tail_mass": str(Fraction(tail_mass)),
            "best_training_pure_candidates": pure,
            "training_pure_worst_regrets": {c: str(v) for c, v in sorted(pure_regrets.items())},
            "heldout_minus_training_uniform": degradation,
            "weights": weights, "splits": splits,
            "scope": "Independent policy and finite-model draws under declared hypothetical priors. "
                     "Tail means are computed for each scenario. Mean and exceedance ranges cover "
                     "all priors on the declared models. No population prior is estimated."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--selection", type=Path, required=True)
    parser.add_argument("--threshold", default="1")
    parser.add_argument("--tail-mass", default="1/5")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_report(args.source.read_bytes(), args.selection.read_bytes(), args.threshold, args.tail_mass)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
