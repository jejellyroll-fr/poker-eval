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
from safety_semantic_holdout import fit as source_fit, score as source_score, run as rebuild_source


def oracle_for(matrix):
    if not isinstance(matrix, dict) or not matrix:
        raise ValueError("nonempty candidate matrix required")
    models = sorted(next(iter(matrix.values())))
    if not models:
        raise ValueError("nonempty model set required")
    _, models, ev, _, _, _, _ = prepare(
        matrix, {m: Fraction(1, len(models)) for m in models}, [])
    return {m: max(row[m] for row in ev.values()) for m in models}


def fit(matrix, oracle=None, check_independent=False, prior=None):
    local_oracle = oracle_for(matrix)
    oracle = {m: Fraction(v) for m, v in (oracle if oracle is not None else local_oracle).items()}
    if set(oracle) != set(local_oracle) or any(
            Fraction(oracle[m]) < local_oracle[m] for m in local_oracle):
        raise ValueError("oracle must cover and bound all candidate values")
    if check_independent and oracle != local_oracle:
        raise ValueError("independent oracle check requires the full candidate oracle")
    models = sorted(oracle)
    prior = prior if prior is not None else {m: Fraction(1, len(models)) for m in models}
    solution = minimax_with_oracle(matrix, oracle, prior)
    risk = Fraction(solution["max_regret_chips"])
    # Check the primal risk bound and nominal tie-break with a separate LP.
    if check_independent:
        independent = independent_minimax_regret(matrix, exact_certificate=True)
        if (Fraction(independent["exact_certificate"]["regret_chips"]) != risk
                or Fraction(independent["exact_certificate"]["gap_chips"]) != 0):
            raise ValueError("independent minimax oracle disagrees")
        solution["independent_dual"] = independent
    floor = [{"type": "min_ev", "model": m, "value": oracle[m] - risk} for m in models]
    witness = solve(matrix, prior, floor)
    # Bind the certificate to the actual selected mixture, including tied optima.
    candidates, _, ev, _, floors, nominal, _ = prepare(matrix, prior, floor)
    q = {c: Fraction(solution["weights"].get(c, 0)) for c in candidates}
    values = {m: sum(q[c] * ev[c][m] for c in candidates) for m in models}
    witness.update({
        "weights": {c: str(v) for c, v in q.items()},
        "nominal_ev_chips": str(sum(q[c] * nominal[c] for c in candidates)),
        "ev_by_model_chips": {m: str(v) for m, v in values.items()},
        "regret_by_model_chips": {m: str(local_oracle[m] - values[m]) for m in models},
        "constraint_slack_chips": {m: str(values[m] - v) for m, v in floors.items()},
        "active_constraint_models": [m for m, v in floors.items() if values[m] == v],
    })
    verify_certificate(matrix, prior, floor, witness)
    solution["feasibility_witness"] = witness
    solution["oracle_by_model_chips"] = {m: str(v) for m, v in oracle.items()}
    solution["regret_by_full_oracle"] = {m: str(oracle[m] - values[m]) for m in models}
    return solution


def assess(matrix, weights):
    oracle = oracle_for(matrix)
    q = {c: Fraction(weights.get(c, 0)) for c in matrix}
    if set(weights) - set(matrix) or min(q.values()) < 0 or sum(q.values()) != 1:
        raise ValueError("invalid policy mixture")
    regrets = {c: {m: oracle[m] - Fraction(matrix[c][m]) for m in oracle} for c in matrix}
    concealed = {m: sum(q[c] * regrets[c][m] for c in q) for m in oracle}
    values = {m: oracle[m] - concealed[m] for m in oracle}
    relative = {m: values[m] - Fraction(matrix["r0"][m]) for m in oracle} if "r0" in matrix else {}
    observed = sum(q[c] * max(regrets[c].values()) for c in q)
    best_pure = min(matrix, key=lambda c: (max(regrets[c].values()), c))
    return {
        "regret_by_model": {m: str(v) for m, v in concealed.items()},
        "regret_range_chips": [str(min(concealed.values())), str(max(concealed.values()))],
        "ev_delta_vs_r0_chips": {m: str(v) for m, v in relative.items()},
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
    prior_sensitivity = {}
    models = sorted(full_oracle)
    for model in models:
        prior = {m: Fraction(int(m == model)) for m in models}
        alternative = fit(training, full_oracle, prior=prior)
        prior_sensitivity[model] = {"training": alternative,
                                    "heldout_score": assess(heldout, alternative["weights"])}
    heldout_score = assess(heldout, weights)
    pure_score = assess(heldout, {pure: "1"})
    return {
        "schema": "pe-minimax-semantic-holdout/v2", "issue": 720,
        "source_training_matrix_sha256": source["training_matrix_sha256"],
        "training_tree": source["training_tree"], "heldout_tree": source["heldout_tree"],
        "training_policy_hashes": source["training_policy_hashes"],
        "heldout_policy_hashes": {c: row["policy_hash"] for c, row in source["heldout_policies"].items()},
        "semantics": "concealed model choice before policy draw; observed model choice after policy draw",
        "training_solution": solution,
        "training_score": assess(training, weights),
        "heldout_score": heldout_score,
        "coverage": {"training_candidates": len(training), "training_models": len(full_oracle),
                     "heldout_models": len(next(iter(heldout.values()))), "heldout_contexts": 1},
        "training_pure_minimax": pure,
        "heldout_pure_score": pure_score,
        "heldout_mixing_penalty_vs_training_pure_chips": str(
            Fraction(heldout_score["concealed_worst_regret"]) - Fraction(pure_score["concealed_worst_regret"])),
        "heldout_mixing_penalty_vs_hindsight_pure_chips": str(
            Fraction(heldout_score["concealed_worst_regret"]) - Fraction(heldout_score["best_pure_worst_regret"])),
        "prior_point_mass_sensitivity": prior_sensitivity,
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


def validate_source(source, rebuilt):
    """Check frozen identities and derived results; allow tiny EV evaluation drift."""
    identities = ("schema", "issue", "semantics", "prior", "training_tree", "heldout_tree",
                  "training_policy_hashes", "heldout_policies", "rules", "training_constraints")
    if any(source[key] != rebuilt[key] for key in identities):
        raise ValueError("source identity differs from rebuilt inputs")
    for key in ("training_ev", "heldout_ev"):
        a, b = source[key], rebuilt[key]
        if set(a) != set(b) or any(set(a[c]) != set(b[c]) for c in a):
            raise ValueError("source matrix shape differs")
        for c in a:
            for m in a[c]:
                x, y = a[c][m], b[c][m]
                if (type(x) not in (int, float) or type(y) not in (int, float)
                        or not math.isfinite(x) or not math.isfinite(y)
                        or not math.isclose(x, y, rel_tol=1e-12, abs_tol=1e-8)):
                    raise ValueError("source EV differs from rebuilt inputs")
    digest = hashlib.sha256(json.dumps(source["training_ev"], sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    if digest != source["training_matrix_sha256"]:
        raise ValueError("frozen training matrix digest differs")
    solutions, pure, constraints = source_fit(source["training_ev"])
    if (solutions != source["training_solutions"] or pure != source["training_nominal_pure"]
            or {k: [{a: str(v) if isinstance(v, Fraction) else v for a, v in row.items()}
                    for row in rows] for k, rows in constraints.items()} != source["training_constraints"]):
        raise ValueError("frozen training solutions differ")
    oracle = oracle_for(source["training_ev"])
    models = sorted(oracle)
    prior = {m: Fraction(1, len(models)) for m in models}
    mixed = minimax_with_oracle(source["training_ev"], oracle, prior)["weights"]
    pure_minimax = min(source["training_ev"], key=lambda c: (
        max(oracle[m] - Fraction(source["training_ev"][c][m]) for m in models), c))
    expected_baselines = {
        "nominal_pure": {c: str(int(c == pure)) for c in source["training_ev"]},
        "pure_minimax": {c: str(int(c == pure_minimax)) for c in source["training_ev"]},
        "mixed_minimax": {c: mixed.get(c, "0") for c in source["training_ev"]}}
    if source["training_baselines"] != {k: {"status": "optimal", "weights": v}
                                         for k, v in expected_baselines.items()}:
        raise ValueError("frozen training baselines differ")
    caps = {"regret_0.6": Fraction(3, 5), "regret_0.1": Fraction(1, 10),
            "regret_1.5": Fraction(3, 2), "joint": Fraction(3, 5), "joint_1.5": Fraction(3, 2)}
    if ({k: source_score(source["heldout_ev"], v, pure, caps[k]) for k, v in solutions.items()}
            != source["heldout_scores"] or
            {k: source_score(source["heldout_ev"], v, pure, None)
             for k, v in source["training_baselines"].items()} != source["heldout_baseline_scores"]):
        raise ValueError("frozen heldout scores differ")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    path = root / "research/strategy_generalization/results/safety-semantic-holdout-v1/report.json"
    raw = path.read_bytes()
    source = json.loads(raw)
    validate_source(source, rebuild_source(root))
    report = analyze(source)
    report["source_report_sha256"] = hashlib.sha256(raw).hexdigest()
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
