"""Measure isolated process costs at matched original-game quality."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
# Process execution is limited to explicit argument lists without a shell.
# nosemgrep
import subprocess  # nosec B404
import sys
import time

from research.abstraction_eval import matched_original_quality as quality


def peak_rss_bytes():
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform == "darwin":
            return int(peak)
        if sys.platform.startswith("linux"):
            return int(peak * 1024)
    except (ImportError, OSError):
        pass
    return None


def worker(cards, mode):
    result = quality.run(cards, mode)
    return {"run": result, "process_peak_rss_bytes": peak_rss_bytes()}


def target_costs(run):
    checkpoints = run["checkpoints"]
    if not checkpoints or any(
            type(c["iteration"]) is not int or c["iteration"] <= 0 or
            (i and c["iteration"] <= checkpoints[i-1]["iteration"]) or
            any(type(c[k]) not in (int, float) or not math.isfinite(c[k]) or c[k] < 0
                for k in ("original_nashconv_bb", "solve_seconds", "evaluation_seconds")) or
            (i and c["solve_seconds"] < checkpoints[i-1]["solve_seconds"])
            for i, c in enumerate(checkpoints)):
        raise ValueError("invalid quality checkpoints")
    preprocessing = run["preprocessing_seconds"]
    if type(preprocessing) not in (int, float) or not math.isfinite(preprocessing) or preprocessing < 0:
        raise ValueError("invalid preprocessing time")
    declared = [t["target_original_nashconv_bb"] for t in run["targets"]]
    if len(set(declared)) != len(declared) or set(declared) != set(quality.TARGETS):
        raise ValueError("quality target coverage mismatch")
    costs = []
    for target in run["targets"]:
        hit = target["first_observed"]
        expected = next((c for c in checkpoints
                         if c["original_nashconv_bb"] <= target["target_original_nashconv_bb"]), None)
        if hit != expected:
            raise ValueError("first observed target differs from checkpoint evidence")
        row = {"target_original_nashconv_bb": target["target_original_nashconv_bb"],
               "status": "observed" if hit else "censored",
               "iteration": hit["iteration"] if hit else None}
        if hit:
            evaluation = sum(c["evaluation_seconds"] for c in run["checkpoints"]
                             if c["iteration"] <= hit["iteration"])
            row.update(solve_seconds=hit["solve_seconds"],
                       preprocessing_seconds=run["preprocessing_seconds"],
                       cumulative_evaluation_seconds=evaluation,
                       measured_phase_seconds=run["preprocessing_seconds"] +
                       hit["solve_seconds"] + evaluation)
        costs.append(row)
    return costs


def summarize(rows):
    groups = {}
    for row in rows:
        run = row["run"]
        key = f'{run["hole_cards"]}/{run["abstraction"]}'
        group = groups.setdefault(key, {"rss": [], "targets": {}})
        if row["process_peak_rss_bytes"] is not None:
            group["rss"].append(row["process_peak_rss_bytes"])
        for cost in row["target_costs"]:
            group["targets"].setdefault(str(cost["target_original_nashconv_bb"]), []).append(cost)
    result = {}
    for key, group in groups.items():
        rss = group["rss"]
        targets = {}
        for threshold, costs in group["targets"].items():
            observed = [c["measured_phase_seconds"] for c in costs if c["status"] == "observed"]
            targets[threshold] = {"observed": len(observed), "runs": len(costs),
                                  "phase_seconds_min_median_max": [
                                      min(observed), statistics.median(observed), max(observed)
                                  ] if observed else None}
        result[key] = {"peak_rss_bytes_min_median_max": [
            min(rss), statistics.median(rss), max(rss)] if rss else None, "targets": targets}
    return result


def phase_comparisons(rows, *, cards=None, repeats=None):
    references, seen = {}, set()

    def targets(row):
        result = {}
        for cost in row["target_costs"]:
            target = cost["target_original_nashconv_bb"]
            if not isinstance(target, (int, float)) or not math.isfinite(target) or target <= 0:
                raise ValueError("invalid quality target")
            if target in result:
                raise ValueError("duplicate quality target")
            if cost["status"] == "observed":
                seconds = cost.get("measured_phase_seconds")
                if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds <= 0:
                    raise ValueError("invalid observed phase time")
            elif cost["status"] != "censored":
                raise ValueError("invalid target status")
            result[target] = cost
        if not result:
            raise ValueError("missing quality targets")
        if result.keys() != set(quality.TARGETS):
            raise ValueError("target coverage mismatch")
        return result

    indexed = []
    for row in rows:
        run = row["run"]
        key = (row["repeat"], run["hole_cards"])
        identity = (*key, run["abstraction"])
        if identity in seen:
            raise ValueError("duplicate quality run")
        seen.add(identity)
        costs = targets(row)
        indexed.append((row, key, costs))
        if run["abstraction"] == "identity":
            references[key] = (row, costs)
    if not indexed:
        raise ValueError("missing quality runs")
    if (cards is None) != (repeats is None):
        raise ValueError("both requested cards and repeats are required")
    if cards is not None:
        expected = {(repeat, size, mode) for repeat in range(repeats)
                    for size in cards for mode in quality.MODES}
        if seen != expected:
            raise ValueError("requested quality campaign coverage mismatch")
    for key in {key for _, key, _ in indexed}:
        if {mode for repeat, cards, mode in seen if (repeat, cards) == key} != set(quality.MODES):
            raise ValueError("abstraction mode coverage mismatch")
    comparisons = []
    for row, key, costs in indexed:
        run = row["run"]
        reconstructed = {c["target_original_nashconv_bb"]: c for c in target_costs(run)}
        if costs != reconstructed:
            raise ValueError("target costs differ from checkpoint evidence")
        if key not in references:
            raise ValueError("missing identity reference")
        reference, baseline_costs = references[key]
        if row["original_game_sha256"] != reference["original_game_sha256"]:
            raise ValueError("cannot compare different original games")
        if costs.keys() != baseline_costs.keys():
            raise ValueError("target coverage mismatch")
        for target, candidate in costs.items():
            baseline = baseline_costs[target]
            matched = candidate["status"] == baseline["status"] == "observed"
            comparisons.append({
                "repeat": row["repeat"], "hole_cards": run["hole_cards"],
                "abstraction": run["abstraction"], "target_original_nashconv_bb": target,
                "status": "matched" if matched else "target_not_observed",
                "phase_speedup": (baseline["measured_phase_seconds"] /
                                  candidate["measured_phase_seconds"]) if matched and
                                  candidate["measured_phase_seconds"] > 0 else None,
            })
    return comparisons


def campaign(cards, repeats):
    if repeats < 1 or not cards or len(set(cards)) != len(cards) or any(c not in (4, 5, 6) for c in cards):
        raise ValueError("positive repeats and distinct supported card counts required")
    rows = []
    env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
           "MKL_NUM_THREADS": "1"}
    for repeat in range(repeats):
        for size in cards:
            for mode in quality.MODES:
                command = [sys.executable, "-m", "research.abstraction_eval.quality_resources",
                           "--worker", str(size), mode]
                start = time.perf_counter()
                # The executable and module are fixed; sizes and modes are validated.
                # nosemgrep
                completed = subprocess.run(command, env=env, capture_output=True, text=True, check=True, timeout=600)  # nosec B603  # nosemgrep
                wall = time.perf_counter() - start
                row = json.loads(completed.stdout)
                row.update(repeat=repeat, process_wall_seconds=wall,
                           target_costs=target_costs(row["run"]),
                           original_game_sha256=quality.original_game_hash(row["run"]["specification"]))
                rows.append(row)
    # Refuse comparisons if any original game changed across modes or repetitions.
    for size in cards:
        hashes = {r["original_game_sha256"] for r in rows if r["run"]["hole_cards"] == size}
        if len(hashes) != 1:
            raise ValueError("original game differs across runs")
    comparisons = [quality.matched_comparisons([r["run"] for r in rows if r["repeat"] == repeat])
                   for repeat in range(repeats)]
    source_files = (Path(__file__), Path(quality.__file__),
                    Path(quality.river.__file__))
    return {"schema": "pe-plo-quality-resources/v2", "platform": platform.platform(),
            "requested": {"cards": list(cards), "repeats": repeats, "modes": list(quality.MODES)},
            "machine": platform.machine(), "python": sys.version, "workers": 1,
            "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files},
            "scope": "finite synthetic PLO4/5/6 river; exact original-game responses",
            "timing_scope": "phase costs include preprocessing, solve and cumulative checkpoint "
                            "evaluation; full process wall also includes startup and serialization",
            "memory_scope": "worker process peak RSS over the full run, including Python and NumPy; "
                            "not a per-target or solver-only bound",
            "runs": rows, "summary": summarize(rows), "matched_comparisons": comparisons,
            "phase_comparisons": phase_comparisons(rows, cards=cards, repeats=repeats)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2, metavar=("CARDS", "MODE"), help=argparse.SUPPRESS)
    parser.add_argument("--cards", nargs="+", type=int, choices=(4, 5, 6), default=(4, 5, 6))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(int(args.worker[0]), args.worker[1]), allow_nan=False))
        return
    if not args.output:
        parser.error("--output is required")
    result = campaign(args.cards, args.repeats)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
