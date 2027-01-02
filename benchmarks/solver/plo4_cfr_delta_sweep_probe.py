#!/usr/bin/env python3
"""Compare exact and Delta-Sweep terminal values inside real CFR solves.

Each run invokes the PLO4 river solver with the same preset, seed, ranges and
iteration budget. The delta run updates from opponent reaches supplied by the
solver traversal; it is experimental and never a certificate.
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


SCHEMA = "pe-plo4-cfr-delta-sweep-probe/v1"
DEFAULT_PRESETS = ("cfr+", "dcfr", "hs-pcfr+-30")
DEFAULT_COMBOS = (64, 512)


def parse_items(text: str, *, integer: bool) -> list[Any]:
    values = []
    try:
        for item in text.split(","):
            value = int(item.strip()) if integer else item.strip()
            if not value or value in values:
                raise ValueError
            values.append(value)
    except ValueError as error:
        kind = "positive integers" if integer else "unique preset names"
        raise argparse.ArgumentTypeError(f"expected comma-separated {kind}") from error
    if integer and any(value <= 0 for value in values):
        raise argparse.ArgumentTypeError("combo counts must be positive")
    return values


def run_one(
    solver: Path, preset: str, combos: int, iterations: int, delta: bool,
    independent: bool = False, pairwise: bool = False,
) -> dict[str, Any]:
    if pairwise and (not independent or combos > 128):
        raise ValueError("pairwise audit requires independent BR and at most 128 combos")
    command = [
        str(solver),
        "--preset", preset,
        "--combos", str(combos),
        "--max-iterations", str(iterations),
        "--probe-metrics",
        "--solve-delta-sweep" if delta else "--solve",
    ]
    if independent:
        command.append("--independent-br")
    if pairwise:
        command.append("--include-frozen-policy")
    started = time.perf_counter()
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - started
    if completed.returncode != 0:
        raise RuntimeError(
            f"{solver.name} ({preset}) exited {completed.returncode}: "
            f"{completed.stderr.strip() or 'no diagnostic'}"
        )
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError("pe-plo4-certify emitted invalid JSON") from error
    if report.get("algorithm_preset") != preset:
        raise RuntimeError("solver report does not match the requested preset")
    if report.get("combos_per_range") != combos:
        raise RuntimeError("solver report does not match the requested ranges")
    if report.get("delta_sweep_used") is not delta:
        raise RuntimeError("solver report does not match the requested terminal path")
    result = {"elapsed_seconds": elapsed, "report": report}
    if pairwise:
        if __package__:
            from .audit_delta_frozen_policy import audit
        else:
            from audit_delta_frozen_policy import audit
        started = time.perf_counter()
        evidence = audit(report)
        result["pairwise_seconds"] = time.perf_counter() - started
        if not evidence["passed"]:
            raise ValueError("independent pairwise audit disagrees with native BR")
        result["pairwise_audit"] = evidence
        result["elapsed_seconds"] += result["pairwise_seconds"]
    return result


def summarize(values: list[float]) -> dict[str, float]:
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def run_campaign(
    solver: Path, presets: list[str], combos: list[int], repeats: int,
    iterations: int,
) -> dict[str, Any]:
    cases = []
    for preset in presets:
        for count in combos:
            # Warm both paths before timing and alternate order to limit first-run bias.
            run_one(solver, preset, count, 1, False)
            run_one(solver, preset, count, 1, True)
            exact_runs = []
            delta_runs = []
            for repeat in range(repeats):
                order = (False, True) if repeat % 2 == 0 else (True, False)
                pair = {
                    delta: run_one(solver, preset, count, iterations, delta)
                    for delta in order
                }
                exact_runs.append(pair[False])
                delta_runs.append(pair[True])
            exact_reports = [entry["report"] for entry in exact_runs]
            delta_reports = [entry["report"] for entry in delta_runs]
            if any(
                item.get("iterations") != iterations
                for item in [*exact_reports, *delta_reports]
            ):
                raise RuntimeError("a solver run stopped before the requested iteration budget")
            exact_times = [entry["elapsed_seconds"] for entry in exact_runs]
            delta_times = [entry["elapsed_seconds"] for entry in delta_runs]
            exact_quality = [float(item["exploitability_mbb_per_game"])
                             for item in exact_reports]
            delta_quality = [float(item["exploitability_mbb_per_game"])
                             for item in delta_reports]
            cases.append({
                "algorithm_preset": preset,
                "combos_per_range": count,
                "repeats": repeats,
                "exact": {
                    "wall_seconds": summarize(exact_times),
                    "peak_rss_bytes": [item.get("peak_rss_bytes") for item in exact_reports],
                    "exploitability_mbb_per_game": summarize(exact_quality),
                    "runs": exact_runs,
                },
                "delta_sweep": {
                    "wall_seconds": summarize(delta_times),
                    "peak_rss_bytes": [item.get("peak_rss_bytes") for item in delta_reports],
                    "exploitability_mbb_per_game": summarize(delta_quality),
                    "quality_delta_mbb_per_game": (
                        statistics.median(delta_quality) -
                        statistics.median(exact_quality)
                    ),
                    "operators": [item.get("delta_sweep") for item in delta_reports],
                    "runs": delta_runs,
                },
                "median_speedup": statistics.median(exact_times) /
                    statistics.median(delta_times),
            })
    return {
        "schema": SCHEMA,
        "issue": 354,
        "reach_trace_scope": (
            "Actual opponent reaches supplied to the fixed-river PLO4 terminal "
            "callback during CFR+, DCFR and HS-PCFR+(30) solves."
        ),
        "certification": (
            "The exact-sweep run is the reference. Delta-Sweep solve outputs "
            "are experimental and do not claim a residual or Nash certificate."
        ),
        "iteration_budget": iterations,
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
    parser.add_argument("--presets", default=",".join(DEFAULT_PRESETS))
    parser.add_argument("--combos", default=",".join(map(str, DEFAULT_COMBOS)))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--max-iterations", type=int, default=16)
    parser.add_argument("--output", required=True)
    options = parser.parse_args(argv)
    try:
        presets = parse_items(options.presets, integer=False)
        combos = parse_items(options.combos, integer=True)
    except argparse.ArgumentTypeError as error:
        parser.error(str(error))
    if options.repeats <= 0 or options.max_iterations <= 0:
        parser.error("--repeats and --max-iterations must be positive")
    solver = Path(options.solver)
    if not solver.is_file():
        print(f"missing solver: {solver}", file=sys.stderr)
        return 2
    try:
        report = run_campaign(
            solver, presets, combos, options.repeats, options.max_iterations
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
            f"{case['algorithm_preset']:>14}  "
            f"{case['combos_per_range']:>5} combos  "
            f"speedup {case['median_speedup']:.3f}x  "
            f"quality delta "
            f"{case['delta_sweep']['quality_delta_mbb_per_game']:.6g} mbb/game"
        )
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
