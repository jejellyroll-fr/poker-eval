"""Audit the frozen safety experiment and explore declared priors and EV floors."""

import argparse
import hashlib
import json
from fractions import Fraction
from pathlib import Path

from hybrid_complexity_frontier import minimax_with_oracle
from minimax_regret_independent_oracle import independent_minimax_regret
from safety_constrained_selection import frontier, prepare, solve, verify_certificate
from safety_semantic_holdout import run, validate_frozen_report, score


def baselines(matrix, prior):
    candidates, models, ev, _, _, nominal, _ = prepare(matrix, prior, [])
    oracle = {m: max(ev[c][m] for c in candidates) for m in models}
    pure = min(candidates, key=lambda c: (-nominal[c], c))
    pure_risk = min(candidates, key=lambda c: (max(oracle[m] - ev[c][m] for m in models), c))
    nominal_certificate = solve(matrix, prior, [])
    verify_certificate(matrix, prior, [], nominal_certificate)
    if Fraction(nominal_certificate["nominal_ev_chips"]) != nominal[pure]:
        raise ValueError("nominal baseline disagrees")
    mixed = minimax_with_oracle(matrix, oracle, prior)
    independent = independent_minimax_regret(matrix, exact_certificate=True)
    risk = Fraction(mixed["max_regret_chips"])
    if risk != Fraction(independent["exact_certificate"]["regret_chips"]):
        raise ValueError("independent minimax risk differs")
    q = {c: Fraction(mixed["weights"].get(c, 0)) for c in candidates}
    if min(q.values()) < 0 or sum(q.values()) != 1 or max(
            oracle[m] - sum(q[c] * ev[c][m] for c in candidates) for m in models) != risk:
        raise ValueError("mixed minimax primal differs")
    pure_risk_value = max(oracle[m] - ev[pure_risk][m] for m in models)
    return {"nominal_pure": {"status": nominal_certificate["status"], "candidate": pure,
                             "certificate": nominal_certificate},
            "pure_minimax": {"status": "optimal", "candidate": pure_risk,
                             "risk_chips": str(pure_risk_value), "certificate": "exhaustive_pure_enumeration"},
            "mixed_minimax": {"status": "optimal", "weights": mixed["weights"],
                              "risk_chips": str(risk), "independent": independent["exact_certificate"]}}


def analyze(source):
    matrix, held = source["training_ev"], source["heldout_ev"]
    models = sorted(next(iter(matrix.values())))
    uniform = {m: Fraction(1, len(models)) for m in models}
    adverse = ["overfold_stress_seat0", "underfold_stress_seat0"]
    # Illustrative floor, fixed relative to the unchanged policy on the named solver.
    floor = Fraction(matrix["r0"]["target_solver_seat0"]) - Fraction(1, 2)
    constraints = [{"type": "max_regret", "value": Fraction(3, 2)},
                   *[{"type": "max_downside", "model": m, "reference": "r0", "value": Fraction(1, 2)}
                     for m in adverse],
                   {"type": "min_ev", "model": "target_solver_seat0", "value": floor}]
    priors = {"uniform": uniform, **{m: {n: Fraction(int(n == m)) for n in models} for m in models}}
    sensitivity = {}
    for name, prior in priors.items():
        selection = solve(matrix, prior, constraints)
        if selection["status"] == "optimal":
            verify_certificate(matrix, prior, constraints, selection)
        sensitivity[name] = {"prior": {m: str(v) for m, v in prior.items()}, "selection": selection,
                           "heldout_score": score(held, selection, source["training_nominal_pure"], None)}
    return {"schema": "pe-safety-semantic-audit/v1", "issue": 721,
            "scope": "retrospective exploratory contexts; no production default",
            "floor_source": "r0 target_solver_seat0 EV minus illustrative 0.5 chips",
            "constraints": [{k: str(v) if isinstance(v, Fraction) else v for k, v in row.items()}
                            for row in constraints],
            "baselines": baselines(matrix, uniform), "prior_sensitivity": sensitivity,
            "frontier": frontier(matrix, uniform, "r0", adverse),
            "frontier_scope": "uniform prior; downside versus r0 on the two named stress models"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    path = root / "research/strategy_generalization/results/safety-semantic-holdout-v1/report.json"
    raw = path.read_bytes()
    source = json.loads(raw)
    validate_frozen_report(source, run(root))
    result = analyze(source)
    result["source_report_sha256"] = hashlib.sha256(raw).hexdigest()
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
