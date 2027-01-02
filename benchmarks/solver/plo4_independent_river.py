"""Run bounded river checkpoints and independently verify each frozen policy.

Only equal-stack, pot-bet, no-raise, no-rake games are supported. Each
checkpoint starts a fresh solve with the same explicit ranges and seed.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import statistics
import subprocess
import time

from tools.plo4_frozen_oracle import evaluate, parse_range
from .plo4_time_to_target import (BIG_BLIND, FIRST_TO_ACT, METHODS_BY_LABEL, POT_TARGETS_PCT,
                                  spot_by_id, validate_game, validate_quality)


def run(solver, spot, ranges, methods, seeds, checkpoints, output, source_revision=None):
    if (spot["street"] != "river" or spot["bet_size"] != spot["pot"] or
            not 0 < spot["pot"] < spot["stack"]):
        raise ValueError("requires a river with one non-all-in pot bet")
    if (not methods or len(set(methods)) != len(methods) or
            any(m not in ("cfr", "cfr_plus", "dcfr") for m in methods) or
            len(seeds) < 3 or len(set(seeds)) != len(seeds) or any(s < 0 for s in seeds) or
            not checkpoints or sorted(set(checkpoints)) != checkpoints or min(checkpoints) < 1):
        raise ValueError("invalid methods, seeds or checkpoints")
    board = tuple(spot["board"][i:i+2] for i in range(0, 10, 2))
    parsed = [parse_range(r, board) for r in ranges]
    if len(parsed) != 2 or not any(a[2] and b[2] and not a[0] & b[0]
                                   for a in parsed[0] for b in parsed[1]):
        raise ValueError("two ranges with compatible positive mass required")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    runs = []
    game_identity = None
    for method in methods:
        for seed in seeds:
            observations = []
            for iteration in checkpoints:
                stem = f"{method}-{seed}-{iteration}"
                tree_path, profile_path, run_path = (output / (stem + suffix)
                    for suffix in (".tree.json", ".profile.json", ".run.json"))
                config = METHODS_BY_LABEL[method]
                command = [str(solver), "--board", spot["board"], "--pot", str(spot["pot"]),
                    "--stack", str(spot["stack"]), "--bet-size", str(spot["bet_size"]),
                    "--big-blind", str(BIG_BLIND),
                    "--first-to-act", str(FIRST_TO_ACT), "--bet-fractions", "1",
                    "--raise-fractions", "none", "--min-raise", str(BIG_BLIND),
                    "--range0", ranges[0], "--range1", ranges[1],
                    "--algorithm", config["algorithm"], "--seed", str(seed),
                    "--precision", "f64", "--iterations", str(iteration),
                    "--exploitability-interval", str(iteration), "--tree-manifest", str(tree_path),
                    "--frozen-strategy", str(profile_path), "--output", str(run_path)]
                if config["schedule"] is not None:
                    command += ["--dcfr-schedule", config["schedule"]]
                start = time.perf_counter()
                subprocess.run(command, check=True, capture_output=True, text=True)
                wall = time.perf_counter() - start
                native = json.loads(run_path.read_text())
                validate_game(native, spot, seed, None)
                validate_quality(native, None)
                if (native.get("algorithm") != config["algorithm"] or native.get("precision") != "f64" or
                        native.get("algorithm_ablation") != "none" or native.get("range_mode") != "explicit"):
                    raise ValueError(f"solver configuration differs at {stem}")
                if native["progress"]["iteration"] != iteration:
                    raise ValueError("solver stopped before the requested checkpoint")
                if not native["progress"]["complete"] or native["progress"]["target_reached"]:
                    raise ValueError("unexpected stopping reason")
                tree, profile = (json.loads(p.read_text()) for p in (tree_path, profile_path))
                if tree["first_to_act"] != FIRST_TO_ACT:
                    raise ValueError("tree acting seat differs from requested game")
                identity = (tree["tree_hash"], tuple(native["range_hashes"]))
                if game_identity is not None and identity != game_identity:
                    raise ValueError("game identity changed between checkpoints")
                game_identity = identity
                start = time.perf_counter()
                independent = evaluate(spot["board"], ranges, tree, profile, spot)
                oracle_seconds = time.perf_counter() - start
                for actual, expected in zip(independent["br_gap_chips"], native["metrics"]["br_gap"]):
                    if not math.isclose(actual, expected, rel_tol=1e-8, abs_tol=1e-7):
                        raise ValueError(f"independent BR disagrees at {stem}")
                quality = independent["exploitability_chips"] / spot["pot"] * 100
                observations.append({"iteration": iteration, "quality_pct_pot": quality,
                    "stopping_reason": "iteration_budget",
                    "solve_seconds": native["timing"]["solve_seconds"],
                    "native_br_seconds": native["timing"]["br_seconds"],
                    "oracle_seconds": oracle_seconds, "process_seconds": wall,
                    "peak_rss_bytes": native.get("peak_rss_bytes"),
                    "storage_bytes": native["metrics"]["storage_bytes"],
                    "terminal_value_batches": native["metrics"]["terminal_value_batches"],
                    "infosets": native["metrics"]["infosets"], "range_hashes": native["range_hashes"],
                    "profile_sha256": hashlib.sha256(profile_path.read_bytes()).hexdigest(),
                    "artifact_stem": stem, "independent": independent})
            hits = {}
            for target in POT_TARGETS_PCT:
                index = next((i for i, row in enumerate(observations)
                              if row["quality_pct_pot"] <= target), None)
                hits[str(target)] = None if index is None else {
                    "iteration": observations[index]["iteration"],
                    "previous_iteration": observations[index-1]["iteration"] if index else 0,
                    "solve_seconds": observations[index]["solve_seconds"]}
            runs.append({"method": method, "seed": seed, "observations": observations,
                         "first_observed_targets": hits})
    summary = {}
    for method in methods:
        selected = [r for r in runs if r["method"] == method]
        summary[method] = {}
        for target in POT_TARGETS_PCT:
            times = [r["first_observed_targets"][str(target)]["solve_seconds"] for r in selected
                     if r["first_observed_targets"][str(target)] is not None]
            summary[method][str(target)] = {"hits": len(times), "runs": len(selected),
                "median_solve_seconds": statistics.median(times) if times else None,
                "min_solve_seconds": min(times) if times else None,
                "max_solve_seconds": max(times) if times else None}
    report = {"schema": "pe-plo4-independent-river/v1", "spot": spot,
              "solver_sha256": hashlib.sha256(Path(solver).read_bytes()).hexdigest(),
              "declared_source_revision": source_revision,
              "environment": {"platform": platform.platform(), "machine": platform.machine(),
                              "python": platform.python_version(), "cpu": platform.processor()},
              "tree_hash": game_identity[0], "range_hashes": list(game_identity[1]),
              "ranges": ranges, "methods": methods, "seeds": seeds, "checkpoints": checkpoints,
              "quality": "NashConv / 2 / initial pot, percent; exact finite-range Python BR",
              "scope": "explicit ranges; fresh solves per checkpoint; seeds are timing repetitions for deterministic methods; no full-range claim",
              "runs": runs, "summary": summary}
    (output / "summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", required=True, type=Path)
    parser.add_argument("--spot")
    parser.add_argument("--range0")
    parser.add_argument("--range1")
    parser.add_argument("--suite", type=Path, help="JSON list of spot IDs and explicit ranges")
    parser.add_argument("--methods", nargs="+", default=["cfr", "cfr_plus", "dcfr"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[11, 23, 37])
    parser.add_argument("--checkpoints", nargs="+", type=int, default=[10, 50, 100])
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--source-revision", help="declared native solver source revision")
    args = parser.parse_args()
    try:
        if args.suite:
            if any((args.spot, args.range0, args.range1)):
                parser.error("--suite cannot be combined with --spot or ranges")
            fixtures = json.loads(args.suite.read_text())
            if not isinstance(fixtures, list) or not fixtures or len({f["spot"] for f in fixtures}) != len(fixtures):
                raise ValueError("suite must contain unique spot IDs")
            for fixture in fixtures:
                run(args.solver.resolve(), spot_by_id(fixture["spot"]), fixture["ranges"],
                    args.methods, args.seeds, args.checkpoints, args.output_dir / fixture["spot"],
                    args.source_revision)
            return
        if not all((args.spot, args.range0, args.range1)):
            parser.error("provide --suite or --spot, --range0 and --range1")
        ranges = [Path(r[1:]).read_text().strip() if r.startswith("@") else r
                  for r in (args.range0, args.range1)]
        run(args.solver.resolve(), spot_by_id(args.spot), ranges, args.methods, args.seeds,
            args.checkpoints, args.output_dir, args.source_revision)
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(2, f"independent river campaign: {error}\n")


if __name__ == "__main__":
    main()
