"""Compare bounded PLO river abstractions at observed original-game quality."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import time

from research.abstraction_eval import plo_river_lift as river

TARGETS = (0.5, 0.1, 0.02)
CHECKPOINTS = (10, 100, 1000, 5000, 20000)
MODES = ("identity", "card", "action", "combined")


def original_gains(deals, original, profile, pure):
    """Enumerate legal original-game responses against the lifted profile."""
    value = river.replay(deals, original, profile)
    best = []
    for player in (0, 1):
        values = []
        for plan in pure[player]:
            candidate = list(profile)
            candidate[player] = plan
            values.append(river.replay(deals, original, candidate))
        best.append(max(values) if player == 0 else min(values))
    return value, [max(0., best[0] - value), max(0., value - best[1])]


def run(size, mode, checkpoints=CHECKPOINTS, targets=TARGETS):
    import numpy as np

    if mode not in MODES or not checkpoints or any(
            n <= 0 or (i and n <= checkpoints[i-1]) for i, n in enumerate(checkpoints)):
        raise ValueError("invalid mode or checkpoints")
    if not targets or any(not np.isfinite(t) or t <= 0 for t in targets):
        raise ValueError("invalid original-game targets")
    start = time.perf_counter()
    hands, weights = river.fixture(size)
    deals, ranks = river.deals(hands, weights)
    original = [list(range(len(seat))) for seat in hands]
    buckets = [list(b) for b in original]
    if mode in ("card", "combined"):
        for p in (0, 1):
            strongest = max(original[p], key=lambda i: ranks[p][i])
            buckets[p] = [int(i == strongest) for i in original[p]]
    restrict = mode in ("action", "combined")
    specification = {"hole_cards": size, "board": river.BOARD, "hands": hands,
                     "weights": weights, "ranks": ranks, "buckets": buckets, "abstraction": mode,
                     "abstraction_type": "lossless" if mode == "identity" else "lossy",
                     "evaluator": {
                         "omaha_rank_sha256": hashlib.sha256(
                             inspect.getsource(river.omaha_rank).encode()).hexdigest(),
                         "rank5_module_sha256": hashlib.sha256(
                             Path(inspect.getsourcefile(inspect.unwrap(river.rank5))).read_bytes()).hexdigest()},
                     "pot_bb": 10, "bet_bb": 10, "sunk_bb": 5, "rake": 0}
    fingerprint = hashlib.sha256(json.dumps(specification, sort_keys=True).encode()).hexdigest()
    pure = river.plans(buckets, restrict)
    original_pure = river.plans(original)
    matrix = np.asarray([[river.matrix_value(deals, buckets, a, b, restrict)
                          for b in pure[1]] for a in pure[0]], dtype=np.float64)
    preprocessing = time.perf_counter() - start
    regret = [np.zeros(n) for n in matrix.shape]
    average = [np.zeros(n) for n in matrix.shape]
    records = []
    iteration = 0
    solve_seconds = 0.
    for checkpoint in checkpoints:
        start = time.perf_counter()
        while iteration < checkpoint:
            strategies = []
            for r in regret:
                positive = np.maximum(r, 0.)
                total = positive.sum()
                strategies.append(positive / total if total else np.full(len(r), 1. / len(r)))
            x, y = strategies
            row, col = matrix @ y, x @ matrix
            value = float(x @ row)
            regret[0] += row - value
            regret[1] += value - col
            average[0] += x
            average[1] += y
            iteration += 1
        solve_seconds += time.perf_counter() - start
        start = time.perf_counter()
        mixed = [a / iteration for a in average]
        converted = [river.behavior(mixed[p], pure[p], p, buckets, restrict) for p in (0, 1)]
        lifted = [{(node, hand): converted[p][0][(node, buckets[p][hand])]
                   for node in river.NODES[p] for hand in original[p]} for p in (0, 1)]
        value, gains = original_gains(deals, original, lifted, original_pure)
        matrix_value = float(mixed[0] @ matrix @ mixed[1])
        if abs(value - matrix_value) > 1e-8:
            raise ArithmeticError("lifted value differs from matrix value")
        gap = max(0., float(np.max(matrix @ mixed[1]) - np.min(mixed[0] @ matrix)))
        records.append({"iteration": iteration, "abstract_nashconv_bb": gap,
                        "original_value_bb": value, "original_deviation_gains_bb": gains,
                        "original_nashconv_bb": sum(gains),
                        "zero_reach_abstract_rows_uniform": [len(c[1]) for c in converted],
                        "missing_original_rows": 0, "solve_seconds": solve_seconds,
                        "evaluation_seconds": time.perf_counter() - start})
    hits = [{"target_original_nashconv_bb": t,
             "first_observed": next((r for r in records if r["original_nashconv_bb"] <= t), None)}
            for t in targets]
    return {"hole_cards": size, "abstraction": mode, "specification": specification,
            "fixture_sha256": fingerprint, "legal_pairs": len(deals),
            "bucket_counts": [len(set(b)) for b in buckets],
            "abstract_pure_plan_counts": list(map(len, pure)),
            "matrix_bytes": matrix.nbytes, "regret_and_average_bytes": sum(
                a.nbytes for a in regret + average),
            "preprocessing_seconds": preprocessing, "checkpoints": records,
            "targets": hits}


def original_game_hash(specification):
    """Hash the original game independently of the candidate's abstraction."""
    original = {key: value for key, value in specification.items()
                if key not in ("buckets", "abstraction", "abstraction_type")}
    return hashlib.sha256(json.dumps(original, sort_keys=True).encode()).hexdigest()


def matched_comparisons(runs):
    """Compare only checkpoints meeting the same original-game target."""
    references = {r["hole_cards"]: r for r in runs if r["abstraction"] == "identity"}
    comparisons = []
    for run_result in runs:
        reference = references.get(run_result["hole_cards"])
        if reference is None:
            continue
        if original_game_hash(reference["specification"]) != original_game_hash(run_result["specification"]):
            raise ValueError("cannot compare different original games")
        ref_targets = {t["target_original_nashconv_bb"]: t["first_observed"]
                       for t in reference["targets"]}
        for target in run_result["targets"]:
            threshold = target["target_original_nashconv_bb"]
            candidate, baseline = target["first_observed"], ref_targets.get(threshold)
            comparable = candidate is not None and baseline is not None
            comparisons.append({
                "hole_cards": run_result["hole_cards"], "abstraction": run_result["abstraction"],
                "target_original_nashconv_bb": threshold,
                "status": "matched" if comparable else "target_not_observed",
                "candidate_iteration": candidate["iteration"] if candidate else None,
                "reference_iteration": baseline["iteration"] if baseline else None,
                "solve_speedup": (baseline["solve_seconds"] / candidate["solve_seconds"]
                                  if comparable and candidate["solve_seconds"] > 0 else None),
                "preprocessing_plus_solve_speedup": (
                    (reference["preprocessing_seconds"] + baseline["solve_seconds"]) /
                    (run_result["preprocessing_seconds"] + candidate["solve_seconds"])
                    if comparable else None),
            })
    return comparisons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cards", type=int, choices=(4, 5, 6), nargs="+", default=(4, 5, 6))
    args = parser.parse_args()
    runs = [run(n, mode) for n in args.cards for mode in MODES]
    result = {"schema": "pe-plo-matched-original-quality/v1",
              "scope": "fixed weighted river, single pot bet, exhaustive original BR",
              "method": "simultaneous regret matching over abstract pure plans",
              "memory_scope": "NumPy matrix and persistent regret/average arrays only; excludes Python and peak RSS",
              "timing_scope": "wall seconds; solve excludes preprocessing and checkpoint evaluation",
              "checkpoint_semantics": "first observed checkpoint, not exact first crossing",
              "runs": runs, "matched_comparisons": matched_comparisons(runs)}
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
