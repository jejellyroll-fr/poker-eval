"""Synthetic held-out scoring and paired #558 impact for explicit policies.

The observation adapter never supplies a policy. Hand policies and conditional
economics below are separate synthetic inputs. Each hand is evaluated by #558
before summing within a model, preserving correlation across hands.
"""
import argparse
from pathlib import Path
import json
import math
import tempfile

from .plo4_observation_mapping import (
    DEFAULT_PRODUCER, DEFAULT_TARGETS, SYNTHETIC_PRODUCER_DIGEST,
    digest, map_observations,
)
from .root_impact_campaign import run_campaign


def fixture():
    # Two private assignments per board, with equal conditional weight.
    # All policies and EVs are independently declared synthetic inputs.
    hands = [
        {"id": f"board-{board}-hand-{hand}", "board": board,
         "baseline": {"fold": .5, "call": .5, "raise_pot": 0.},
         "candidate": ({"fold": 1., "call": 0., "raise_pot": 0.} if hand == 0 else
                       {"fold": 0., "call": 1., "raise_pot": 0.}),
         "ev": {"fold": -5., "call": (3. if hand == 0 else -9.),
                "raise_pot": -10.}}
        for board in range(2) for hand in range(2)]
    models = [
        {"id": "nominal", "split": "in_domain", "weight": .8,
         "fold_predictions": [.8, .8], "baseline_reach": [.1, .1, .4, .4],
         "candidate_reach": [.1, .1, .4, .4]},
        {"id": "shifted", "split": "misspecified", "weight": .2,
         "fold_predictions": [.4, .9], "baseline_reach": [.2, .2, .3, .3],
         "candidate_reach": [.3, .2, .25, .25]},
    ]
    return {"schema": "pe-plo4-observation-impact-fixture/v1", "hands": hands,
            "models": models, "calibration_window": ["2026-01-01", "2026-01-08"],
            "evaluation_window": ["2026-01-08", "2026-01-15"],
            "held_out_counts": [[42, 100], [352, 400]],
            "reference_mix": [.2, .8], "evaluation_mix": [.4, .6],
            "drift_limit": .15}


def score(predictions, counts):
    if len(predictions) != len(counts) or not counts:
        raise ValueError("invalid score dimensions")
    total = sum(n for _, n in counts)
    if total <= 0 or any(type(k) is not int or type(n) is not int or
                         not 0 <= k <= n or not 0 < p < 1
                         for p, (k, n) in zip(predictions, counts)):
        raise ValueError("invalid or zero scoring exposure")
    return {"brier": sum(k * (1-p)**2 + (n-k) * p**2
                         for p, (k, n) in zip(predictions, counts)) / total,
            "log_loss": -sum(k * math.log(p) + (n-k) * math.log1p(-p)
                             for p, (k, n) in zip(predictions, counts)) / total}


def evaluate(evaluator):
    spec = fixture()
    producer = json.loads(DEFAULT_PRODUCER.read_text())
    targets = json.loads(DEFAULT_TARGETS.read_text())
    mapping = map_observations(producer, targets, SYNTHETIC_PRODUCER_DIGEST)
    rows = mapping["rows"]
    if not all(row["eligible"] for row in rows) or len(rows) != 2:
        raise ValueError("two eligible synthetic observations required")
    if spec["calibration_window"][1] > spec["evaluation_window"][0]:
        raise ValueError("overlapping calibration and evaluation windows")
    drift = sum(abs(a-b) for a, b in zip(spec["reference_mix"], spec["evaluation_mix"])) / 2
    results = {m["id"]: {"baseline": 0., "candidate": 0.} for m in spec["models"]}
    actions = ["fold", "call", "raise_pot"]
    with tempfile.TemporaryDirectory(prefix="plo4-observation-impact-") as directory:
        root = Path(directory)
        for hand in spec["hands"]:
            index = spec["hands"].index(hand)
            row = rows[hand["board"]]
            evidence = {
                "decision_context": row["context"], "population_observations": row,
                "baseline_policy": hand["baseline"], "candidate_policy": hand["candidate"],
                "range_reach": [{"model": m["id"], "baseline": m["baseline_reach"][index],
                                 "candidate": m["candidate_reach"][index]} for m in spec["models"]],
                "conditional_ev": hand["ev"],
            }
            sources = []
            for role, value in evidence.items():
                path = root / (hand["id"] + "-" + role + ".json")
                path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False))
                sources.append({"id": role, "role": role, "path": path.name,
                                "sha256": digest(value)})
            scenarios = []
            for model in spec["models"]:
                scenarios.append({"model_sha256": digest(model), "model_split": model["split"],
                                  "weight": model["weight"], "action_ev": hand["ev"],
                                  "baseline_root_reach": model["baseline_reach"][index],
                                  "candidate_root_reach": model["candidate_reach"][index],
                                  "opportunity_mass": 1., "source_ids": list(evidence)})
            campaign = {"schema": "pe-population-root-impact-campaign/v1",
                        "campaign_id": hand["id"], "context_sha256": digest(row["context"]),
                        "legal_actions_sha256": digest(actions), "uncertainty_multiplier": 1.,
                        "actions": actions, "baseline_policy": hand["baseline"],
                        "candidate_policy": hand["candidate"], "sources": sources,
                        "scenarios": scenarios}
            path = root / (hand["id"] + ".json")
            path.write_text(json.dumps(campaign))
            report = run_campaign(path, evaluator)
            for model, result in zip(spec["models"], report["scenarios"]):
                results[model["id"]]["baseline"] += result["baseline_root_ev"]
                results[model["id"]]["candidate"] += result["candidate_root_ev"]
    for model in spec["models"]:
        result = results[model["id"]]
        result["paired_delta"] = result["candidate"] - result["baseline"]
        result["held_out_score"] = score(model["fold_predictions"], spec["held_out_counts"])
    nominal = sum(m["weight"] * results[m["id"]]["paired_delta"]
                  for m in spec["models"]) / sum(m["weight"] for m in spec["models"])
    return {"schema": "pe-plo4-observation-impact/v1", "fixture_sha256": digest(spec),
            "producer_sha256": SYNTHETIC_PRODUCER_DIGEST, "models": results,
            "nominal_paired_delta_bb": nominal,
            "worst_paired_delta_bb": min(r["paired_delta"] for r in results.values()),
            "mix_total_variation": drift, "abstain": drift > spec["drift_limit"],
            "scope": "synthetic finite models only; no policy inferred from observations"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluator", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.evaluator), indent=2, sort_keys=True))
