"""Evaluate frozen policy draws under explicit finite opponent-model priors."""
import argparse
import hashlib
import itertools
import json
import math
from fractions import Fraction
from pathlib import Path

from minimax_draw_risk import report as verify_draw_report, tail_mean
from minimax_regret_independent_oracle import _solve_square
from minimax_tail_certificate import verify as verify_tail_certificate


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


def worst_prior_tail(matrix, policy_weights, tail_mass):
    """Certify the maximum joint upper-tail mean over all finite model priors.

    Upper-tail mean is the minimum over support thresholds of an affine
    function of the prior. Solve the resulting finite zero-sum game exactly.
    A threshold mixture gives an upper bound and a model prior a lower bound.
    """
    models = sorted(next(iter(matrix.values()))) if matrix else []
    if not models or any(set(row) != set(models) for row in matrix.values()):
        raise ValueError("incomplete matrix")
    if set(policy_weights) - set(matrix):
        raise ValueError("unknown policy")
    weights = {c: Fraction(policy_weights.get(c, 0)) for c in matrix}
    alpha = Fraction(tail_mass)
    if min(weights.values()) < 0 or sum(weights.values()) != 1 or not 0 < alpha <= 1:
        raise ValueError("invalid probabilities or tail mass")
    atoms = {m: [(max(Fraction(row[m]) for row in matrix.values()) - Fraction(matrix[c][m]), w)
                 for c, w in weights.items() if w] for m in models}
    thresholds = sorted({value for row in atoms.values() for value, _ in row})
    if math.comb(len(models) + len(thresholds), len(models)) > 100_000:
        raise ValueError("tail certificate game exceeds the exact enumeration limit")
    payoff = [[t + sum(w * max(value - t, 0) for value, w in atoms[m]) / alpha
               for t in thresholds] for m in models]
    # Enumerate square supports until primal and dual feasible strategies agree.
    # This bounded research oracle is intended for small declared model sets.
    for size in range(1, min(len(models), len(thresholds)) + 1):
        for rows in itertools.combinations(range(len(models)), size):
            for columns in itertools.combinations(range(len(thresholds)), size):
                prior = _solve_square(
                    [[Fraction(1)] * size + [Fraction(0)]] +
                    [[payoff[r][c] for r in rows] + [Fraction(-1)] for c in columns],
                    [Fraction(1)] + [Fraction(0)] * size)
                dual = _solve_square(
                    [[Fraction(1)] * size + [Fraction(0)]] +
                    [[payoff[r][c] for c in columns] + [Fraction(-1)] for r in rows],
                    [Fraction(1)] + [Fraction(0)] * size)
                if prior is None or dual is None or min(prior[:-1] + dual[:-1]) < 0:
                    continue
                value = prior[-1]
                if value != dual[-1]:
                    continue
                if any(sum(prior[i] * payoff[r][c] for i, r in enumerate(rows)) < value
                       for c in range(len(thresholds))):
                    continue
                if any(sum(dual[i] * payoff[r][c] for i, c in enumerate(columns)) > value
                       for r in range(len(models))):
                    continue
                model_prior = {m: Fraction(0) for m in models}
                model_prior.update({models[r]: prior[i] for i, r in enumerate(rows)})
                achieved = joint_risk(matrix, weights, model_prior, 0, alpha)["joint"]["tail_mean"]
                if Fraction(achieved) != value:
                    raise ValueError("tail certificate does not match joint distribution")
                certificate = {"tail_mean": str(value),
                               "attaining_prior": {m: str(model_prior[m]) for m in models},
                               "threshold_dual": {str(thresholds[c]): str(dual[i])
                                                  for i, c in enumerate(columns) if dual[i]}}
                verify_tail_certificate(matrix, weights, alpha, certificate)
                return certificate
    raise ValueError("no exact tail-risk certificate found")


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
                        "worst_prior_tail_certificate": worst_prior_tail(matrix, weights, tail_mass),
                        "uniform_exceedance": scenarios["uniform"]["joint"]["exceedance"],
                        "pure_baselines": baselines}
    degradation = {
        metric: str(Fraction(splits["heldout"]["scenarios"]["uniform"]["joint"][metric]) -
                    Fraction(splits["training"]["scenarios"]["uniform"]["joint"][metric]))
        for metric in ("mean", "tail_mean", "exceedance")}
    return {"schema": "pe-minimax-joint-risk/v3",
            "source_sha256": hashlib.sha256(source_raw).hexdigest(),
            "selection_sha256": hashlib.sha256(selection_raw).hexdigest(),
            "threshold_chips": str(Fraction(threshold)), "tail_mass": str(Fraction(tail_mass)),
            "best_training_pure_candidates": pure,
            "training_pure_worst_regrets": {c: str(v) for c, v in sorted(pure_regrets.items())},
            "heldout_minus_training_uniform": degradation,
            "weights": weights, "splits": splits,
            "scope": "Independent policy and finite-model draws under declared hypothetical priors. "
                     "Tail means are computed for each scenario. Mean and exceedance ranges cover "
                     "all priors on the declared models. The worst-prior tail certificate gives "
                     "an exact bound and attaining prior. No population prior is estimated."}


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
