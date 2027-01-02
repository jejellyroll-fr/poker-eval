#!/usr/bin/env python3
"""Compare exact and experimental Delta-Sweep at measured quality checkpoints.

Each checkpoint is a fresh solve from iteration zero. Solve, best-response
and process wall times are reported separately. No crossing is interpolated.
"""
import argparse
from functools import partial
import hashlib
import json
import math
import platform
from pathlib import Path
import statistics
import sys

from plo4_cfr_delta_sweep_probe import run_one, parse_items


def campaign(solver, presets, combos, checkpoints, targets, repeats, runner=run_one,
             independent=False, pairwise=False):
    if (repeats < 1 or not checkpoints or sorted(set(checkpoints)) != checkpoints
            or min(checkpoints) < 1 or not targets
            or any(not math.isfinite(t) or t <= 0 for t in targets)):
        raise ValueError("positive ordered checkpoints, targets and repeats required")
    if pairwise and (not independent or any(count > 128 for count in combos)):
        raise ValueError("pairwise audit requires independent BR and at most 128 combos")
    cases = []
    for preset in presets:
        for count in combos:
            samples = []
            identity = None
            for delta in (False, True):
                runner(solver, preset, count, 1, delta)
            for repeat in range(repeats):
                by_lane = {"exact": [], "delta": []}
                for checkpoint_index, iterations in enumerate(checkpoints):
                    for delta in ((False, True) if (repeat + checkpoint_index) % 2 == 0
                                  else (True, False)):
                        run = runner(solver, preset, count, iterations, delta)
                        report = run["report"]
                        certificate = report.get("independent_br") if independent else None
                        if independent and (not certificate or
                                certificate.get("verdict") != "certified" or
                                not certificate.get("converged")):
                            raise ValueError("independent best response did not certify")
                        quality = float((certificate if independent else report)
                                        ["exploitability_mbb_per_game"])
                        if pairwise:
                            evidence = run.get("pairwise_audit", {})
                            if evidence.get("passed") is not True:
                                raise ValueError("missing successful pairwise audit")
                            quality = float(evidence["exploitability_mbb_per_game"])
                        internal_quality = float(report["exploitability_mbb_per_game"])
                        if independent and (not math.isfinite(internal_quality) or internal_quality < 0 or
                                abs(quality - internal_quality) > max(1e-6, abs(quality)*1e-8)):
                            raise ValueError("frozen-profile BR disagrees with solver measurement")
                        elapsed = float(run["elapsed_seconds"])
                        solve = float(report["solve_seconds"])
                        br = float(certificate["seconds"] if independent else
                                   report["best_response_seconds"])
                        if (report.get("iterations") != iterations or not report.get("complete")
                                or report.get("exploitability_measurement") != "exact_post_solve_best_response"
                                or not math.isfinite(quality) or quality < 0
                                or not math.isfinite(elapsed) or elapsed <= 0
                                or not math.isfinite(solve) or solve <= 0
                                or not math.isfinite(br) or br < 0
                                or solve + br > elapsed + 0.001):
                            raise ValueError("invalid or incomplete checkpoint")
                        board = report.get("board")
                        if not board or (identity is not None and board != identity):
                            raise ValueError("checkpoint board changed")
                        identity = board
                        checkpoint = {"iterations": iterations, "solve_seconds": solve,
                             "best_response_seconds": br, "process_seconds": elapsed,
                             "exploitability_mbb_per_game": quality,
                             "solver_exploitability_mbb_per_game": internal_quality,
                             "peak_rss_bytes": report.get("peak_rss_bytes"),
                             "seed": report.get("seed"), "precision": report.get("precision"),
                             "public_infosets": report.get("public_infosets"),
                             "terminal_value_batches": report.get("terminal_value_batches"),
                             "terminal_showdown_batches": report.get("terminal_showdown_batches"),
                             "stopping_reason": report.get("stopping_reason"),
                             "delta_sweep": report.get("delta_sweep")}
                        if pairwise:
                            if not run.get("pairwise_audit", {}).get("passed"):
                                raise ValueError("missing successful pairwise audit")
                            checkpoint.update(pairwise_audit=run["pairwise_audit"],
                                              pairwise_seconds=run["pairwise_seconds"],
                                              native_process_seconds=elapsed - run["pairwise_seconds"],
                                              pairwise_input={"board": board, "combos_per_range": count,
                                                  "frozen_policy": report["frozen_policy"],
                                                  "independent_br": certificate})
                        by_lane["delta" if delta else "exact"].append(checkpoint)
                samples.append(by_lane)
            results = []
            for target in targets:
                lanes = {}
                for lane in ("exact", "delta"):
                    hits = [next((r for r in sample[lane]
                                  if r["exploitability_mbb_per_game"] <= target), None)
                            for sample in samples]
                    timing = {}
                    for field in ("solve_seconds", "best_response_seconds", "process_seconds"):
                        values = [h[field] for h in hits if h is not None]
                        timing[field] = ({"median": statistics.median(values), "min": min(values),
                                          "max": max(values), "spread": max(values) - min(values)}
                                         if len(values) == repeats else None)
                    lanes[lane] = {"hits": hits, "reached": sum(h is not None for h in hits),
                                   "timing": timing}
                def ratio(field):
                    a, b = (lanes[lane]["timing"][field] for lane in ("exact", "delta"))
                    return a["median"] / b["median"] if a and b and b["median"] > 0 else None
                results.append({"target_mbb_per_game": target,
                                "evaluator": ("frozen_profile_pairwise_oracle" if pairwise else
                                              "frozen_profile_plo4_certifier" if independent
                                              else "solver_internal_br"),
                                "certified": independent, **lanes,
                                "median_speedup": ratio("solve_seconds"),
                                "process_median_speedup": ratio("process_seconds")})
            cases.append({"preset": preset, "combos": count, "board": identity,
                          "samples": samples, "targets": results})
    return {"schema": "pe-plo4-delta-time-target/v4" if pairwise else
            "pe-plo4-delta-time-target/v3" if independent else
            "pe-plo4-delta-time-target/v2", "issue": 354,
            "environment": {"platform": platform.platform(), "python": platform.python_version()},
            "checkpoints": checkpoints, "repeats": repeats,
            "timing": ("solve-only speedup; process time includes separate Python pairwise audit"
                       if pairwise else "solve-only speedup; separate BR and fresh process wall times"),
            "certification": ("exact frozen-profile BR for the declared finite river game"
                              if independent else
                              "experimental delta training; no independent game certificate"),
            "cases": cases}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--presets", default="cfr+,dcfr,hs-pcfr+-30")
    parser.add_argument("--combos", default="512,2000")
    parser.add_argument("--checkpoints", default="8,16,32,64,128")
    parser.add_argument("--targets", default="1000,500,250")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--independent-br", action="store_true",
                        help="certify each frozen policy with the PLO4 evaluator")
    parser.add_argument("--pairwise-audit", action="store_true",
                        help="also audit each frozen policy with the Python pairwise oracle (max 128 combos)")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        presets = parse_items(args.presets, integer=False)
        combos = parse_items(args.combos, integer=True)
        checkpoints = parse_items(args.checkpoints, integer=True)
        targets = [float(t) for t in args.targets.split(",")]
        solver = args.solver.resolve(strict=True)
        runner = (partial(run_one, independent=args.independent_br, pairwise=args.pairwise_audit)
                  if args.independent_br or args.pairwise_audit else run_one)
        report = campaign(solver, presets, combos, checkpoints, targets, args.repeats,
                          runner, independent=args.independent_br, pairwise=args.pairwise_audit)
        report["solver_sha256"] = hashlib.sha256(solver.read_bytes()).hexdigest()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, allow_nan=False)
            output.write("\n")
    except (ValueError, RuntimeError, OSError, argparse.ArgumentTypeError) as error:
        print(error, file=sys.stderr)
        return 2
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
