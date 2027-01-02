#!/usr/bin/env python3
"""Evaluate frozen safety selections on omitted opponent behavior groups."""

import argparse
import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cross_validate_minimax_regret import behavior_folds
from expanded_minimax_analysis import load_matrix
from minimax_json import decode_json_object, publish_new_json
from safety_constrained_selection import prepare, solve, verify_certificate


def evaluate(matrix, records, caps=(Fraction(3, 5), Fraction(1, 10))):
    if not matrix or not all(isinstance(row, dict) for row in matrix.values()):
        raise ValueError("invalid matrix")
    models = sorted(next(iter(matrix.values())))
    groups = behavior_folds(records, models)
    # Validate the full input before fitting any fold.
    uniform = {m: Fraction(1, len(models)) for m in models}
    candidates, _, ev, _, _, _, _ = prepare(matrix, uniform, [])
    if not caps or any(not isinstance(cap, Fraction) or cap < 0 for cap in caps):
        raise ValueError("nonnegative rational caps required")
    if len(set(caps)) != len(caps):
        raise ValueError("duplicate caps")
    folds = []
    for behavior, heldout in groups.items():
        training = [m for m in models if m not in heldout]
        train = {c: {m: ev[c][m] for m in training} for c in candidates}
        # Equal mass per behavior, divided among its registry aliases.
        prior = {m: Fraction(1, (len(groups) - 1) * len(ids))
                 for ids in groups.values() if ids[0] in training for m in ids}
        nominal = {c: sum(prior[m] * train[c][m] for m in training) for c in candidates}
        pure = min(candidates, key=lambda c: (-nominal[c], c))
        for cap in caps:
            constraints = [{"type": "max_regret", "value": cap}]
            solution = solve(train, prior, constraints)
            fold = {"heldout_behavior_hash": behavior, "heldout_models": heldout,
                    "training_models": training, "regret_cap_chips": str(cap),
                    "training_status": solution["status"], "training_nominal_pure": pure}
            if solution["status"] == "optimal":
                verify_certificate(train, prior, constraints, solution)
                weights = {c: Fraction(w) for c, w in solution["weights"].items()}
                scores = {}
                for m in heldout:
                    value = sum(weights[c] * ev[c][m] for c in candidates)
                    regret = max(ev[c][m] for c in candidates) - value
                    scores[m] = {"ev_chips": str(value), "regret_chips": str(regret),
                                 "cap_exceeded": regret > cap,
                                 "delta_vs_training_nominal_pure_chips": str(value - ev[pure][m])}
                fold.update({"frozen_weights": solution["weights"],
                             "training_certificate": solution["dual"],
                             "training_nominal_ev_chips": solution["nominal_ev_chips"],
                             "heldout_scores": scores})
            else:
                fold["heldout_scores"] = None
            folds.append(fold)
    summary = {}
    for cap in caps:
        selected = [f for f in folds if f["regret_cap_chips"] == str(cap)]
        scored = [f for f in selected if f["heldout_scores"] is not None]
        regrets = [Fraction(s["regret_chips"]) for f in scored for s in f["heldout_scores"].values()]
        def behavior_mean(field):
            if not scored:
                return None
            return str(sum(sum(Fraction(s[field]) for s in f["heldout_scores"].values()) /
                           len(f["heldout_scores"]) for f in scored) / len(scored))
        summary[str(cap)] = {"folds": len(selected), "infeasible_training_folds": len(selected) - len(scored),
                             "scored_behavior_groups": len(scored),
                             "heldout_cap_violating_groups": sum(any(s["cap_exceeded"] for s in f["heldout_scores"].values()) for f in scored),
                             "mean_scored_heldout_ev_by_behavior_chips": behavior_mean("ev_chips"),
                             "mean_scored_delta_vs_pure_by_behavior_chips": behavior_mean("delta_vs_training_nominal_pure_chips"),
                             "max_scored_heldout_regret_chips": str(max(regrets)) if regrets else None}
    return {"schema": "pe-safety-behavior-holdout/v1", "evaluation_kind": "retrospective_leave_behavior_group_out",
            "mixture_semantics": "sample_complete_policy_once_before_hand_then_keep_fixed",
            "prior": "equal_training_behavior_groups_then_equal_registry_aliases",
            "folds": folds, "summary": summary,
            "limitations": ["Candidates and opponent family were selected retrospectively in one context.",
                            "Held-out behaviors are not independent boards or population samples.",
                            "Training feasibility does not guarantee held-out regret limits.",
                            "Caps are illustrative and fixed before each fold; no production guarantee."]}


def build_report(path):
    matrix, provenance = load_matrix(path)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != provenance["sha256"]:
        raise ValueError("matrix changed during validation")
    source = decode_json_object(raw)
    if source.get("registry_revision") != "v2":
        raise ValueError("versioned opponent registry required")
    report = evaluate(matrix, source["opponent_registry_records"])
    report["source_matrix_sha256"] = provenance["sha256"]
    report["source_provenance"] = provenance
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.matrix)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        publish_new_json(args.output, report)
    except (OSError, ValueError) as error:
        parser.error(f"cannot publish report to a fresh path: {error}")


if __name__ == "__main__":
    main()
