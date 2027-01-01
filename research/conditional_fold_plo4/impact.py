"""Replay explicit conditional-fold witnesses through the #558 native evaluator."""
import argparse
from dataclasses import replace
from fractions import Fraction as F
from hashlib import sha256
import json
from math import isclose
from pathlib import Path
import tempfile

from .oracle import ACTIONS, BOARDS, fixture, evaluate
from .profile_comparison import compare, serial
from research.node_lock_wave1.plo4 import FLOP
from research.population_calibration.plo4_observation_mapping import digest
from research.population_calibration.root_impact_campaign import run_campaign


def impact(evaluator):
    comparison = compare()
    rows = fixture()
    baseline = comparison["fixed_policy"]
    candidate = comparison["pooled_max"]["policy"]
    shifted = tuple(replace(r, weight=r.weight * (F(1, 4) if r.key[0] == BOARDS[0] else F(1)))
                    for r in rows)
    models = (("nominal", rows), ("shifted", shifted))
    totals = {name: {"baseline": 0., "candidate": 0.} for name, _ in models}
    with tempfile.TemporaryDirectory(prefix="conditional-fold-impact-") as directory:
        root = Path(directory)
        for index, row in enumerate(rows):
            context = {"flop": FLOP, "board": row.key[0], "hand_index": row.key[1],
                       "pot_bb": 10, "stack_behind_bb": 100, "rake": 0,
                       "history": "check/check, check/check, check/bet_pot"}
            def policy(values):
                return dict(zip(ACTIONS, map(float, values)))
            reaches = {name: float(group[index].weight / sum(r.weight for r in group))
                       for name, group in models}
            sources = []
            evidence = {"decision_context": context,
                        "population_observations": {"kind": "synthetic prescribed target",
                                                    "target": "4/5", "observed_counts": None},
                        "baseline_policy": policy(baseline[row.key]),
                        "candidate_policy": policy(candidate[row.key]),
                        "range_reach": reaches, "conditional_ev": policy(row.values)}
            for role, value in evidence.items():
                path = root / f"{index}-{role}.json"
                path.write_text(json.dumps(value, sort_keys=True))
                sources.append({"id": role, "role": role, "path": path.name,
                                "sha256": "sha256:" + sha256(path.read_bytes()).hexdigest()})
            scenarios = [{"model_sha256": digest({"name": name, "reach": reaches[name]}),
                          "model_split": "in_domain" if name == "nominal" else "misspecified",
                          "weight": 1., "action_ev": policy(row.values),
                          "baseline_root_reach": reaches[name], "candidate_root_reach": reaches[name],
                          "opportunity_mass": 1., "source_ids": list(evidence)}
                         for name, _ in models]
            for (name, group), scenario in zip(models, scenarios):
                campaign = {"schema": "pe-population-root-impact-campaign/v1",
                            "campaign_id": f"conditional-fold-row-{index}-{name}",
                            "context_sha256": digest(context), "legal_actions_sha256": digest(ACTIONS),
                            "uncertainty_multiplier": 1., "actions": ACTIONS,
                            "baseline_policy": policy(baseline[row.key]),
                            "candidate_policy": policy(candidate[row.key]),
                            "sources": sources, "scenarios": [scenario]}
                path = root / f"{index}-{name}.json"
                path.write_text(json.dumps(campaign))
                report = run_campaign(path, evaluator)
                reach = group[index].weight / sum(r.weight for r in group)
                for label, probabilities in (("baseline", baseline[row.key]),
                                             ("candidate", candidate[row.key])):
                    native = report[label]["nominal_root_ev"]
                    expected = reach * sum(p * q for p, q in zip(probabilities, row.values))
                    if not isclose(native, float(expected), rel_tol=0., abs_tol=1e-9):
                        raise ArithmeticError("#558 and exact witness replay disagree")
                    totals[name][label] += native
                if not isclose(report["nominal_delta_root_ev"],
                               report["candidate"]["nominal_root_ev"] -
                               report["baseline"]["nominal_root_ev"], rel_tol=0., abs_tol=1e-9):
                    raise ArithmeticError("#558 paired delta mismatch")
    for name, group in models:
        expected = (evaluate(group, baseline)[0], evaluate(group, candidate)[0])
        result = totals[name]
        if any(abs(result[key] - float(value)) > 1e-9
               for key, value in zip(("baseline", "candidate"), expected)):
            raise ArithmeticError("#558 and exact witness replay disagree")
        result["paired_delta_bb"] = result["candidate"] - result["baseline"]
        result["candidate_fold_rate"] = str(evaluate(group, candidate)[1])
    return {"schema": "conditional-fold-plo4-impact/v1",
            "fixture_sha256": comparison["fixture_sha256"], "models": totals,
            "scope": "finite synthetic reach shifts; fixed opponent; no equilibrium claim"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluator", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(impact(args.evaluator), indent=2))
