#!/usr/bin/env python3
"""Compare exact PLO4 certification with the opt-in Delta-Sweep path.

This probe records fixed-strategy best-response reach iterations. It does not
claim CFR+ / DCFR / HS30 reach traces or certify Delta-Sweep exploitability.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


SCHEMA = "pe-plo4-delta-sweep-probe/v1"
DEFAULT_COMBOS = (512, 2000)
DEFAULT_REPEATS = 3


def parse_positive_ints(text: str) -> list[int]:
    try:
        values = [int(part.strip()) for part in text.split(",")]
    except ValueError as error:
        raise argparse.ArgumentTypeError("values must be integers") from error
    if not values or any(value <= 0 for value in values):
        raise argparse.ArgumentTypeError("values must be positive integers")
    if len(set(values)) != len(values):
        raise argparse.ArgumentTypeError("values must be unique")
    return values


def run_one(
    solver: Path,
    combos: int,
    max_iterations: int,
    strategy: str,
    weighted: bool,
    delta_sweep: bool,
) -> dict[str, Any]:
    command = [
        str(solver),
        "--combos", str(combos),
        "--max-iterations", str(max_iterations),
        "--strategy", strategy,
        "--probe-metrics",
    ]
    if weighted:
        command.append("--weighted")
    if delta_sweep:
        command.append("--delta-sweep")
    started = time.perf_counter()
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - started
    if completed.returncode != 0:
        raise RuntimeError(
            f"{solver.name} exited {completed.returncode}: "
            f"{completed.stderr.strip() or 'no diagnostic'}"
        )
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("pe-plo4-certify emitted invalid JSON") from error
    if report.get("combos", {}).get("declared") != [combos, combos]:
        raise RuntimeError("solver report does not match the requested ranges")
    if delta_sweep and (
        report.get("delta_sweep_used") is not True or
        report.get("verdict") != "not_certified"
    ):
        raise RuntimeError("delta report must be explicitly non-certified")
    if not delta_sweep and report.get("delta_sweep_used") is not False:
        raise RuntimeError("reference report unexpectedly used Delta-Sweep")
    return {"elapsed_seconds": elapsed, "report": report}


def summarize(values: list[float]) -> dict[str, float]:
    return {
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
    }


def run_campaign(
    solver: Path,
    combos: list[int],
    repeats: int,
    max_iterations: int,
    strategy: str,
    weighted: bool,
) -> dict[str, Any]:
    cases = []
    for count in combos:
        # Warm both paths before timing and alternate order so first-run loader
        # and machine warm-up costs do not consistently favour one method.
        run_one(solver, count, 1, strategy, weighted, False)
        run_one(solver, count, 1, strategy, weighted, True)
        reference_runs = []
        delta_runs = []
        for repeat in range(repeats):
            pair = (
                (False, True) if repeat % 2 == 0 else (True, False)
            )
            results = {
                mode: run_one(
                    solver, count, max_iterations, strategy, weighted, mode
                )
                for mode in pair
            }
            reference_runs.append(results[False])
            delta_runs.append(results[True])
        reference = [entry["report"] for entry in reference_runs]
        delta = [entry["report"] for entry in delta_runs]
        if any(
            entry.get("board") != reference[0].get("board") or
            entry.get("input") != reference[0].get("input")
            for entry in [*reference[1:], *delta]
        ):
            raise RuntimeError("paired runs do not describe the same game")
        ref_times = [entry["elapsed_seconds"] for entry in reference_runs]
        delta_times = [entry["elapsed_seconds"] for entry in delta_runs]
        exact_quality = [
            float(entry["exploitability"]["mbb_per_game"])
            for entry in reference
        ]
        delta_quality = [
            float(entry["exploitability"]["mbb_per_game"])
            for entry in delta
        ]
        cases.append({
            "combos_per_range": count,
            "repeats": repeats,
            "reference": {
                "wall_seconds": summarize(ref_times),
                "peak_rss_bytes": [entry.get("peak_rss_bytes") for entry in reference],
                "exploitability_mbb_per_game": summarize(exact_quality),
                "converged": [entry.get("converged") for entry in reference],
                "runs": reference,
            },
            "delta_sweep": {
                "wall_seconds": summarize(delta_times),
                "peak_rss_bytes": [entry.get("peak_rss_bytes") for entry in delta],
                "exploitability_mbb_per_game": summarize(delta_quality),
                "quality_delta_mbb_per_game": (
                    statistics.median(delta_quality) -
                    statistics.median(exact_quality)
                ),
                "converged": [entry.get("converged") for entry in delta],
                "operators": [entry.get("delta_sweep") for entry in delta],
                "runs": delta,
            },
            "median_speedup": statistics.median(ref_times) /
                statistics.median(delta_times),
        })
    return {
        "schema": SCHEMA,
        "issue": 354,
        "reach_trace_scope": (
            "Fixed-strategy PLO4 best-response iterations from the river "
            "certification adapter; not CFR+ / DCFR / HS30 solver traces."
        ),
        "certification": (
            "Reference uses the exact wide sweep. Delta-Sweep reports are "
            "always not_certified; quality deltas are observational."
        ),
        "game": {
            "board": "Ks9d4c2hTs",
            "pot": 63.0,
            "invested": 31.5,
            "stack": 40.0,
            "bet_size": 40.0,
            "big_blind": 2.0,
            "strategy": strategy,
            "weighted": weighted,
            "max_br_iterations": max_iterations,
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", default="build/local/tools/pe-plo4-certify")
    parser.add_argument(
        "--combos", type=parse_positive_ints,
        default=list(DEFAULT_COMBOS),
        help="comma-separated range sizes (default: 512,2000)",
    )
    parser.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    parser.add_argument("--max-iterations", type=int, default=64)
    parser.add_argument("--strategy", choices=("uniform", "mixed"), default="mixed")
    parser.add_argument("--weighted", action="store_true")
    parser.add_argument("--output", required=True)
    options = parser.parse_args(argv)
    if options.repeats <= 0 or options.max_iterations <= 0:
        parser.error("--repeats and --max-iterations must be positive")
    solver = Path(options.solver)
    if not solver.is_file():
        print(f"missing solver: {solver}", file=sys.stderr)
        return 2
    try:
        report = run_campaign(
            solver, options.combos, options.repeats, options.max_iterations,
            options.strategy, options.weighted,
        )
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 1
    output = Path(options.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                      encoding="utf-8")
    for case in report["cases"]:
        print(
            f"{case['combos_per_range']:>6} combos  "
            f"exact {case['reference']['wall_seconds']['median']:.3f}s  "
            f"delta {case['delta_sweep']['wall_seconds']['median']:.3f}s  "
            f"speedup {case['median_speedup']:.3f}x  "
            f"quality delta "
            f"{case['delta_sweep']['quality_delta_mbb_per_game']:.6g} mbb/game"
        )
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
