#!/usr/bin/env python3
"""Compare fresh native and neural solves on identical bounded PLO4 budgets."""

import argparse
import hashlib
import json
import math
import subprocess  # nosec B404
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def memory_from_report(kind, report):
    if kind == "native":
        return {"worker": report["peak_worker_rss_native"],
                "native_child": report["peak_child_rss_native"], "unit": report["peak_rss_unit"]}
    return {"worker": report["peak_rss_native"], "unit": report["peak_rss_unit"]}


def solver_seconds(kind, point):
    if kind == "native":
        return point["native_process_seconds"] + point["independent_verification_seconds"]
    return point["solve_seconds"] + point["policy_export_seconds"] + point["certification_seconds"]


def validate_resources(kind, report, point, wall):
    """Reject impossible measurements even when summary and report agree."""
    memory = memory_from_report(kind, report)
    if memory["unit"] not in ("bytes", "KiB") or any(
            type(value) is not int or value <= 0 for key, value in memory.items() if key != "unit"):
        raise ValueError("invalid memory measurement")
    fields = (("native_process_seconds", "independent_verification_seconds") if kind == "native"
              else ("solve_seconds", "policy_export_seconds", "certification_seconds"))
    times = [point[field] for field in fields]
    if (type(wall) not in (int, float) or not math.isfinite(wall) or wall <= 0
            or any(type(t) not in (int, float) or not math.isfinite(t) or t < 0 for t in times)
            or sum(times) > wall + 1e-6):
        raise ValueError("invalid timing measurement")
    return memory


def checked_point(directory, fixture_hash, iteration):
    report = json.loads((directory / "report.json").read_text())
    if report["fixture_sha256"] != fixture_hash or len(report["checkpoints"]) != 1:
        raise ValueError("unexpected fixture or checkpoint count")
    point = report["checkpoints"][0]
    if point["iteration"] != iteration:
        raise ValueError("unexpected checkpoint iteration")
    policy = (directory / f"policy-{iteration}.json").read_bytes()
    if hashlib.sha256(policy).hexdigest() != point["policy_sha256"]:
        raise ValueError("policy hash differs")
    check = point["independent_check"]
    lp, spiel = check["sequence_form_exploitability"], check["openspiel_exploitability"]
    quality = point["pot_normalized_exploitability"]
    if (not all(math.isfinite(x) for x in (lp, spiel, quality)) or abs(lp - spiel) > 1e-6
            or abs(quality - lp / 2) > 1e-9):
        raise ValueError("inconsistent independent certificate")
    return report, point


def run(args):
    fixture = args.fixture.resolve()
    binary = args.binary.resolve()
    fixture_hash = hashlib.sha256(fixture.read_bytes()).hexdigest()
    binary_hash = hashlib.sha256(binary.read_bytes()).hexdigest()
    args.output.mkdir(parents=True, exist_ok=False)
    runs = {"native": [], "neural": []}
    native_build = None
    for iteration in sorted(args.checkpoints):
        for kind in runs:
            output = (args.output / f"{kind}-{iteration}").resolve()
            if kind == "native":
                command = [sys.executable, str(HERE / "native_plo4_comparison.py"),
                           "--fixture", str(fixture), "--binary", str(binary),
                           "--output", str(output), "--checkpoints", str(iteration)]
            else:
                command = [sys.executable, str(HERE / "time_to_target_plo4.py"), "--worker",
                           "--fixture", str(fixture), "--output", str(output),
                           "--variant", args.variant, "--baseline", args.baseline,
                           "--seed", str(args.seed), "--iterations", str(iteration),
                           "--traversals", str(args.traversals), "--checkpoints", str(iteration),
                           "--targets", *map(str, args.targets)]
            started = time.perf_counter()
            subprocess.run(command, check=True)  # nosec B603  # nosemgrep
            wall = time.perf_counter() - started
            report, point = checked_point(output, fixture_hash, iteration)
            if kind == "native" and report["binary_sha256"] != binary_hash:
                raise ValueError("native binary identity differs")
            if kind == "native":
                if runs["native"] and report["build_identity"] != native_build:
                    raise ValueError("native build identity differs between checkpoints")
                native_build = report["build_identity"]
            memory = validate_resources(kind, report, point, wall)
            runs[kind].append({"iteration": iteration, "process_wall_seconds": wall,
                               "solver_verification_seconds": solver_seconds(kind, point),
                               "pot_normalized_exploitability": point["pot_normalized_exploitability"],
                               "memory": memory,
                               "policy_sha256": point["policy_sha256"],
                               "report_sha256": hashlib.sha256((output / "report.json").read_bytes()).hexdigest()})
    targets = {}
    for kind, points in runs.items():
        targets[kind] = {}
        for target in args.targets:
            hit = next((p for p in points if p["pot_normalized_exploitability"] <= target), None)
            targets[kind][str(target)] = {
                "status": "reached" if hit else "censored",
                "first_observed_budget": hit["iteration"] if hit else None,
                "process_wall_seconds": hit["process_wall_seconds"] if hit else None}
            targets[kind][str(target)]["solver_verification_seconds"] = (
                hit["solver_verification_seconds"] if hit else None)
    summary = {"schema": "native-neural-plo4-comparison/v2", "fixture_sha256": fixture_hash,
               "native_binary_sha256": binary_hash, "native_algorithm": "default vanilla CFR",
               "native_build_identity": native_build,
               "neural_variant": args.variant, "neural_baseline": args.baseline, "seed": args.seed,
               "traversals_per_player_per_iteration": args.traversals,
               "runs": runs, "targets": targets,
               "timing_scope": "Fresh process per budget, including imports, solve, export and certification. "
                               "Solver verification seconds exclude imports and setup outside the native process. "
                               "Native process includes internal certification. Budgets are independent runs.",
               "scope": "Bounded synthetic river only, not the native #284 spot corpus."}
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--targets", type=float, nargs="+", default=[0.15, 0.10, 0.05, 0.001])
    parser.add_argument("--variant", choices=("discounted", "predictive"), default="discounted")
    parser.add_argument("--baseline", choices=("learned", "zero"), default="learned")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--traversals", type=int, default=40)
    args = parser.parse_args()
    if (any(i < 1 or i > 10000 for i in args.checkpoints)
            or len(set(args.checkpoints)) != len(args.checkpoints)
            or any(not math.isfinite(t) or t <= 0 for t in args.targets)
            or len(set(args.targets)) != len(args.targets) or args.seed < 0 or args.traversals < 1):
        parser.error("invalid budgets, targets or seed")
    run(args)


if __name__ == "__main__":
    main()
