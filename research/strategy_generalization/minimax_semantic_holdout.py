"""Compare concealed and observable policy selection on frozen PLO4 matrices."""

import argparse
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path

from hybrid_complexity_frontier import minimax_with_oracle
from minimax_regret_independent_oracle import independent_minimax_regret
from safety_constrained_selection import prepare, solve, verify_certificate
from safety_semantic_holdout import run as rebuild_source


def oracle_for(matrix):
    if not isinstance(matrix, dict) or not matrix:
        raise ValueError("nonempty candidate matrix required")
    models = sorted(next(iter(matrix.values())))
    if not models:
        raise ValueError("nonempty model set required")
    _, models, ev, _, _, _, _ = prepare(
        matrix, {m: Fraction(1, len(models)) for m in models}, [])
    return {m: max(row[m] for row in ev.values()) for m in models}


def fit(matrix, oracle=None, check_independent=False):
    local_oracle = oracle_for(matrix)
    oracle = oracle if oracle is not None else local_oracle
    if set(oracle) != set(local_oracle) or any(
            Fraction(oracle[m]) < local_oracle[m] for m in local_oracle):
        raise ValueError("oracle must cover and bound all candidate values")
    if check_independent and oracle != local_oracle:
        raise ValueError("independent oracle check requires the full candidate oracle")
    models = sorted(oracle)
    prior = {m: Fraction(1, len(models)) for m in models}
    solution = minimax_with_oracle(matrix, oracle, prior)
    risk = Fraction(solution["max_regret_chips"])
    # Check the primal risk bound and nominal tie-break with a separate LP.
    if check_independent:
        independent = independent_minimax_regret(matrix)
        if (not math.isclose(independent["worst_case_expected_regret"], float(risk),
                             rel_tol=1e-12, abs_tol=1e-9)
                or independent["strong_duality_gap"] != 0):
            raise ValueError("independent minimax oracle disagrees")
        solution["independent_dual"] = independent
    floor = [{"type": "min_ev", "model": m, "value": oracle[m] - risk} for m in models]
    witness = solve(matrix, prior, floor)
    verify_certificate(matrix, prior, floor, witness)
    solution["feasibility_witness"] = witness
    return solution


def assess(matrix, weights):
    oracle = oracle_for(matrix)
    q = {c: Fraction(weights.get(c, 0)) for c in matrix}
    if set(weights) - set(matrix) or min(q.values()) < 0 or sum(q.values()) != 1:
        raise ValueError("invalid policy mixture")
    regrets = {c: {m: oracle[m] - Fraction(matrix[c][m]) for m in oracle} for c in matrix}
    concealed = {m: sum(q[c] * regrets[c][m] for c in q) for m in oracle}
    observed = sum(q[c] * max(regrets[c].values()) for c in q)
    best_pure = min(matrix, key=lambda c: (max(regrets[c].values()), c))
    return {
        "regret_by_model": {m: str(v) for m, v in concealed.items()},
        "concealed_worst_regret": str(max(concealed.values())),
        "observed_worst_regret": str(observed),
        "best_pure_worst_regret": str(max(regrets[best_pure].values())),
        "best_pure": best_pure,
        "concealed_mixing_gain": str(max(regrets[best_pure].values()) - max(concealed.values())),
        "observed_mixing_penalty": str(observed - max(concealed.values())),
    }


def analyze(source):
    training = source["training_ev"]
    heldout = source["heldout_ev"]
    full_oracle = oracle_for(training)
    solution = fit(training, full_oracle, check_independent=True)
    weights = solution["weights"]
    candidate_sensitivity = {}
    for removed in sorted(training):
        subset = {c: row for c, row in training.items() if c != removed}
        candidate_sensitivity[removed] = fit(subset, full_oracle)
    model_folds = {}
    for removed in sorted(full_oracle):
        subset = {c: {m: v for m, v in row.items() if m != removed}
                  for c, row in training.items()}
        fold = fit(subset)
        held = {c: {removed: row[removed]} for c, row in training.items()}
        model_folds[removed] = {"training": fold, "omitted_score": assess(held, fold["weights"])}
    pure = assess(training, weights)["best_pure"]
    return {
        "schema": "pe-minimax-semantic-holdout/v1", "issue": 720,
        "source_training_matrix_sha256": source["training_matrix_sha256"],
        "training_tree": source["training_tree"], "heldout_tree": source["heldout_tree"],
        "training_policy_hashes": source["training_policy_hashes"],
        "heldout_policy_hashes": {c: row["policy_hash"] for c, row in source["heldout_policies"].items()},
        "semantics": "concealed model choice before policy draw; observed model choice after policy draw",
        "training_solution": solution,
        "training_score": assess(training, weights),
        "heldout_score": assess(heldout, weights),
        "coverage": {"training_candidates": len(training), "training_models": len(full_oracle),
                     "heldout_models": len(next(iter(heldout.values()))), "heldout_contexts": 1},
        "training_pure_minimax": pure,
        "heldout_pure_score": assess(heldout, {pure: "1"}),
        "candidate_omission_fixed_full_oracle": candidate_sensitivity,
        "model_omission": model_folds,
        "limitations": [
            "The semantic candidates and contexts were developed retrospectively.",
            "Held-out opponents and donor lineage differ from the training family.",
            "Observed selection allows choosing a model after seeing the policy draw.",
            "Regret is relative to the declared finite candidate set, not unrestricted best response.",
            "Training EVs are Python evaluations; held-out native certificates are bound in the source report.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    path = root / "research/strategy_generalization/results/safety-semantic-holdout-v1/report.json"
    raw = path.read_bytes()
    source = json.loads(raw)
    if source != rebuild_source(root):
        raise ValueError("source report does not reproduce from its bound inputs")
    report = analyze(source)
    report["source_report_sha256"] = hashlib.sha256(raw).hexdigest()
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
