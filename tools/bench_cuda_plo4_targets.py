#!/usr/bin/env python3
"""Measure observed exploitability targets for matched PLO4 CPU/CUDA solves."""

import argparse
import hashlib
import json
import math
import subprocess  # nosec B404
import time
from pathlib import Path

# Limits of pe_plo4_certify on its default five-card board (47 choose 4).
MAX_COMBOS = math.comb(47, 4)
MAX_ITERATIONS = 100_000


def measure(binary, backend, combos, iterations, invoke=subprocess.run, timeout=300):
    command = [str(binary), "--solve", "--probe-metrics", "--preset", "cfr+", "--combos", str(combos),
               "--max-iterations", str(iterations), "--update-backend", backend]
    started = time.perf_counter()
    try:
        proc = invoke(command, capture_output=True, text=True, check=False, timeout=timeout)  # nosec B603  # nosemgrep
    except subprocess.TimeoutExpired:
        return {"status": "failed", "reason": "timeout", "timeout_seconds": timeout,
                "process_seconds": time.perf_counter() - started}
    except OSError as error:
        return {"status": "failed", "reason": "launch_error", "stderr": str(error),
                "process_seconds": time.perf_counter() - started}
    wall = time.perf_counter() - started
    if proc.returncode:
        return {"status": "failed", "reason": "solver_exit", "exit_code": proc.returncode, "stderr": proc.stderr.strip(),
                "process_seconds": wall}
    try:
        report = json.loads(proc.stdout)
        quality = report["exploitability_mbb_per_game"]
        if (report["update_backend"] != {"cpu": "cpu_ref", "cuda": "cuda"}[backend]
                or report["combos_per_range"] != combos or report["iterations"] != iterations
                or report["complete"] is not True or isinstance(quality, bool)
                or not math.isfinite(quality) or quality < 0):
            raise ValueError("solver returned an incomplete or mismatched workload")
    except (ValueError, KeyError, TypeError) as error:
        return {"status": "failed", "reason": "invalid_report", "stderr": str(error),
                "process_seconds": wall}
    return {"status": "measured", "process_seconds": wall, "report": report}


def summarize(runs, budgets, target, tolerance):
    summaries = []
    for run in runs:
        first = {}
        for backend in ("cpu", "cuda"):
            hit = next((p for p in run["points"] if p[backend]["status"] == "measured" and
                        p[backend]["report"]["exploitability_mbb_per_game"] <= target), None)
            failed = any(p[backend]["status"] != "measured" for p in run["points"])
            first[backend] = {"status": "reached" if hit else "failed" if failed else "censored",
                              "budget": hit["iterations"] if hit else None,
                              "process_seconds": hit[backend]["process_seconds"] if hit else None}
        summaries.append({"repeat": run["repeat"], "targets": first})
    parity = []
    for run in runs:
        for point in run["points"]:
            if all(point[b]["status"] == "measured" for b in ("cpu", "cuda")):
                difference = abs(point["cpu"]["report"]["exploitability_mbb_per_game"] -
                                 point["cuda"]["report"]["exploitability_mbb_per_game"])
                parity.append({"repeat": run["repeat"], "iterations": point["iterations"],
                               "absolute_difference_mbb": difference, "within_tolerance": difference <= tolerance})
    return {"budgets": budgets, "target_mbb": target, "parity_tolerance_mbb": tolerance,
            "first_observed_targets": summaries, "parity": parity}


def campaign(binary, combos, budgets, repeats, target, tolerance, timeout=300):
    identity = hashlib.sha256(binary.read_bytes()).hexdigest()
    runs = []
    for repeat in range(repeats):
        points = []
        for budget in budgets:
            # Alternate execution order to reduce systematic warm-up bias.
            order = ("cpu", "cuda") if repeat % 2 == 0 else ("cuda", "cpu")
            point = {"iterations": budget}
            for backend in order:
                point[backend] = measure(binary, backend, combos, budget, timeout=timeout)
            points.append(point)
        runs.append({"repeat": repeat, "points": points})
    if hashlib.sha256(binary.read_bytes()).hexdigest() != identity:
        raise ValueError("solver binary changed during the campaign")
    summary = summarize(runs, budgets, target, tolerance)
    complete = all(p[b]["status"] == "measured" for r in runs for p in r["points"] for b in ("cpu", "cuda"))
    parity = complete and all(p["within_tolerance"] for p in summary["parity"])
    return {"schema": "pe-plo4-cuda-target-comparison/v1", "binary_sha256": identity,
            "combos_per_range": combos, "preset": "cfr+", "timeout_seconds": timeout, "complete": complete,
            "parity_passed": parity, "runs": runs, "summary": summary,
            "timing_scope": "Fresh process per budget, including setup, parity probe and post-solve BR. "
                            "First observed target is a checkpoint measurement, not continuous elapsed time."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--combos", type=int, default=64)
    parser.add_argument("--budgets", type=int, nargs="+", default=[5, 10, 20, 40])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--target-mbb", type=float, required=True)
    parser.add_argument("--parity-tolerance-mbb", type=float, default=0.01)
    parser.add_argument("--timeout-seconds", type=float, default=300,
                        help="Maximum wall time per solver process")
    args = parser.parse_args()
    if not 1 <= args.combos <= MAX_COMBOS:
        parser.error(f"--combos must be between 1 and {MAX_COMBOS}")
    if any(not 1 <= b <= MAX_ITERATIONS for b in args.budgets):
        parser.error(f"--budgets must be between 1 and {MAX_ITERATIONS}")
    if (args.repeats < 1
            or len(set(args.budgets)) != len(args.budgets)
            or not math.isfinite(args.target_mbb) or args.target_mbb <= 0
            or not math.isfinite(args.parity_tolerance_mbb) or args.parity_tolerance_mbb < 0):
        parser.error("invalid workload, target or tolerance")
    if not math.isfinite(args.timeout_seconds) or args.timeout_seconds <= 0:
        parser.error("timeout must be finite and positive")
    report = campaign(args.binary.resolve(), args.combos, sorted(args.budgets), args.repeats,
                      args.target_mbb, args.parity_tolerance_mbb, args.timeout_seconds)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
    return 0 if report["parity_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
