#!/usr/bin/env python3
"""Retrospective leave-one-opponent-behavior-out evaluation of frozen mixtures."""

import argparse
import hashlib
import json
import math
import os
import tempfile
import re
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expanded_minimax_analysis import load_matrix
from minimax_json import decode_json_object
from minimax_regret_independent_oracle import independent_minimax_regret
from mixed_minimax_regret import solve_mixed_minimax_regret


def behavior_folds(records, models):
    """Keep all registry IDs with the same behavioral policy in one fold."""
    if set(records) != set(models):
        raise ValueError("registry coverage differs from model columns")
    groups = defaultdict(list)
    for model in sorted(models):
        digest = records[model].get("behavioral_policy_hash")
        if not isinstance(digest, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None:
            raise ValueError("invalid behavioral policy hash")
        groups[digest].append(model)
    if len(groups) < 2:
        raise ValueError("at least two distinct opponent behaviors are required")
    return dict(sorted(groups.items()))


def nondominated_rows(matrix):
    """Remove only training-set dominated or equivalent rows for the oracle."""
    names = sorted(matrix)
    models = sorted(matrix[names[0]])
    return {name: matrix[name] for name in names if not any(
        all(matrix[other][m] >= matrix[name][m] for m in models)
        and (any(matrix[other][m] > matrix[name][m] for m in models)
             or (other > name and all(matrix[other][m] == matrix[name][m] for m in models)))
        for other in names if other != name
    )}


def evaluate(matrix, records, fit=solve_mixed_minimax_regret):
    if not matrix or not all(isinstance(row, dict) for row in matrix.values()):
        raise ValueError("invalid candidate matrix")
    models = sorted(next(iter(matrix.values())))
    if not models or any(set(row) != set(models) for row in matrix.values()):
        raise ValueError("incomplete candidate matrix")
    if any(type(v) not in (int, float) or not math.isfinite(v)
           for row in matrix.values() for v in row.values()):
        raise ValueError("nonfinite candidate EV")
    groups = behavior_folds(records, models)
    folds = []
    for behavior, heldout in groups.items():
        training = [model for model in models if model not in heldout]
        train_matrix = {candidate: {model: row[model] for model in training}
                        for candidate, row in matrix.items()}
        solution = fit(train_matrix)
        weights = solution["candidate_weights"]
        if set(weights) != set(matrix) or any(
                type(w) not in (int, float) or not math.isfinite(w) or w < 0 for w in weights.values()):
            raise ValueError("invalid fitted weights")
        exact = {candidate: Fraction(weight) for candidate, weight in weights.items()}
        total = sum(exact.values())
        if total <= 0 or abs(float(total) - 1) > 1e-12:
            raise ValueError("fitted weights do not sum to one")
        exact = {candidate: weight / total for candidate, weight in exact.items()}
        reduced = nondominated_rows(train_matrix)
        oracle = independent_minimax_regret(reduced)
        train_regret = max(
            max(Fraction(row[m]) for row in train_matrix.values())
            - sum(exact[c] * Fraction(train_matrix[c][m]) for c in matrix)
            for m in training)
        oracle_value = oracle["worst_case_expected_regret"]
        if abs(float(train_regret) - oracle_value) > 1e-10 * max(1.0, abs(oracle_value)):
            raise ValueError("fitted mixture disagrees with independent training oracle")
        best_training_ev = {m: max(Fraction(row[m]) for row in train_matrix.values()) for m in training}
        pure = min(sorted(matrix), key=lambda c: max(
            best_training_ev[m] - Fraction(train_matrix[c][m]) for m in training))
        scores = {}
        for model in heldout:
            best = max(Fraction(row[model]) for row in matrix.values())
            ev = sum(exact[c] * Fraction(matrix[c][model]) for c in matrix)
            pure_ev = Fraction(matrix[pure][model])
            scores[model] = {"expected_ev_chips": float(ev), "regret_chips": float(best - ev),
                             "training_pure_ev_chips": float(pure_ev),
                             "delta_vs_training_pure_chips": float(ev - pure_ev)}
        folds.append({"heldout_behavior_hash": behavior, "heldout_models": heldout,
                      "training_models": training, "frozen_candidate_weights": weights,
                      "normalized_weight_fractions": {c: str(w) for c, w in exact.items()},
                      "training_pure_baseline": pure,
                      "training_worst_regret_chips": float(train_regret),
                      "independent_training_optimum_chips": oracle_value,
                      "oracle_candidates": sorted(reduced), "heldout_scores": scores,
                      "heldout_worst_regret_chips": max(s["regret_chips"] for s in scores.values())})
    return {"schema": "pe-minimax-model-holdout/v1",
            "evaluation_kind": "retrospective_leave_behavior_group_out",
            "mixture_semantics": "sample_complete_policy_once_before_hand_then_keep_fixed",
            "folds": folds,
            "mean_heldout_ev_by_behavior_chips": sum(
                sum(s["expected_ev_chips"] for s in f["heldout_scores"].values()) / len(f["heldout_scores"])
                for f in folds) / len(folds),
            "mean_delta_vs_training_pure_by_behavior_chips": sum(
                sum(s["delta_vs_training_pure_chips"] for s in f["heldout_scores"].values()) / len(f["heldout_scores"])
                for f in folds) / len(folds),
            "covered_model_ids": len(models), "covered_behavior_groups": len(folds),
            "worst_heldout_regret_chips": max(f["heldout_worst_regret_chips"] for f in folds),
            "limitations": [
                "Candidate policies and the model family were selected retrospectively.",
                "These folds hold out opponent behaviors, not boards or independent contexts.",
                "Fold training sets overlap; no population uncertainty or deployment guarantee is inferred.",
                "Regret is relative to the same declared candidate family in each held-out column.",
            ]}



def publish_new_report(output, report):
    """Publish without replacing the source matrix or any existing evidence."""
    fd, temporary = tempfile.mkstemp(prefix=".holdout-", dir=output.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    matrix, provenance = load_matrix(args.matrix)
    raw = args.matrix.read_bytes()
    if hashlib.sha256(raw).hexdigest() != provenance["sha256"]:
        raise ValueError("matrix changed during validation")
    source = decode_json_object(raw)
    if source.get("registry_revision") != "v2":
        parser.error("a versioned opponent registry matrix is required")
    result = evaluate(matrix, source["opponent_registry_records"])
    result["source_matrix_sha256"] = hashlib.sha256(raw).hexdigest()
    result["source_provenance"] = provenance
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        publish_new_report(args.output, result)
    except (OSError, ValueError) as error:
        parser.error(f"cannot publish report to a fresh path: {error}")


if __name__ == "__main__":
    main()
