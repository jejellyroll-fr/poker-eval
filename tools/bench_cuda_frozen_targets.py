#!/usr/bin/env python3
"""Compare certified CPU/CUDA time to target at fresh PLO4 budgets."""
import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.bench_cuda_frozen_plo4 import measure, policy_distance, sha, snapshot_ranges, binary_identity_errors


def compare(folder, rows, tolerance, policy_tolerance):
    if set(rows) != {"cpu", "cuda"} or any(r["status"] != "certified" for r in rows.values()):
        return None, None
    cpu, cuda = rows["cpu"], rows["cuda"]
    try:
        profiles = [json.loads((folder / backend / "policy.json").read_text())
                    for backend in ("cpu", "cuda")]
        distance = policy_distance(*profiles)
        gap = max(abs(a - b) for a, b in zip(cpu["br_gap_chips"], cuda["br_gap_chips"]))
        quality = abs(cpu["exploitability_chips"] - cuda["exploitability_chips"])
        passed = (cpu["tree_hash"] == cuda["tree_hash"] and
                  cpu["range_hashes"] == cuda["range_hashes"] and
                  distance <= policy_tolerance and gap <= tolerance and quality <= tolerance)
        return passed, {"policy_error": distance, "br_gap_error_chips": gap,
                        "exploitability_error_chips": quality}
    except (OSError, KeyError, TypeError, ValueError) as error:
        return False, {"error": str(error)}


def first_target(points, backend, target):
    def valid(row):
        return (row.get("status") == "certified"
                and isinstance(row.get("exploitability_chips"), (int, float))
                and math.isfinite(row["exploitability_chips"])
                and isinstance(row.get("certified_process_seconds"), (int, float))
                and math.isfinite(row["certified_process_seconds"])
                and row["certified_process_seconds"] > 0)

    if not points or any(not valid(p["backends"].get(backend, {})) for p in points):
        return {"status": "failed", "iterations": None, "certified_seconds": None}
    for point in sorted(points, key=lambda p: p["iterations"]):
        row = point["backends"][backend]
        if row["exploitability_chips"] <= target:
            return {"status": "reached", "iterations": point["iterations"],
                    "certified_seconds": row["certified_process_seconds"]}
    return {"status": "censored", "iterations": None, "certified_seconds": None}


def summarize(runs, backends, target):
    observations, speedups = [], []
    for run in runs:
        targets = {b: first_target(run["points"], b, target) for b in backends}
        parity = (all(p["parity_passed"] is True for p in run["points"])
                  if len(backends) == 2 else None)
        speedup = None
        if parity and all(t["status"] == "reached" for t in targets.values()):
            speedup = targets["cpu"]["certified_seconds"] / targets["cuda"]["certified_seconds"]
            speedups.append(speedup)
        observations.append({"repeat": run["repeat"], "targets": targets,
                             "parity_passed": parity, "cpu_over_cuda_speedup": speedup})
    conditional = statistics.median(speedups) if speedups else None
    all_pairs = bool(runs) and len(speedups) == len(runs)
    return {"observations": observations, "paired_speedup_count": len(speedups),
            "repeat_count": len(runs), "all_repeats_paired": all_pairs,
            "median_paired_speedup": conditional if all_pairs else None,
            "conditional_median_paired_speedup": conditional}


def campaign(args):
    identities = {"lane": sha(args.lane), "certifier": sha(args.certifier)}
    args.output.mkdir(parents=True, exist_ok=False)
    original_ranges = [args.range0, args.range1]
    range_arguments, range_sha256 = snapshot_ranges(original_ranges, args.output)
    args.range0, args.range1 = range_arguments
    runs = []
    for repeat in range(args.repeats):
        points = []
        for index, budget in enumerate(sorted(args.budgets)):
            folder = args.output / f"repeat-{repeat}-iterations-{budget}"
            folder.mkdir()
            order = args.backends if (repeat + index) % 2 == 0 else list(reversed(args.backends))
            workload = SimpleNamespace(**dict(vars(args), iterations=budget))
            rows = {b: measure(workload, b, folder / b) for b in order}
            parity, details = compare(folder, rows, args.tolerance, args.policy_tolerance)
            points.append({"iterations": budget, "backends": rows,
                           "parity_passed": parity, "comparison": details})
        runs.append({"repeat": repeat, "points": points})
    integrity_errors = binary_identity_errors({"lane": args.lane, "certifier": args.certifier}, identities)
    hashes = {tuple(row["range_hashes"]) for run in runs for point in run["points"]
              for row in point["backends"].values() if row["status"] == "certified"}
    if len(hashes) > 1:
        integrity_errors["ranges"] = "native range hashes differ across the campaign"
    if integrity_errors:
        for run in runs:
            for point in run["points"]:
                point["parity_passed"] = False
    complete = all(row["status"] == "certified" for run in runs for point in run["points"]
                   for row in point["backends"].values())
    complete = complete and not integrity_errors
    parity = (all(p["parity_passed"] is True for r in runs for p in r["points"])
              if len(args.backends) == 2 else None)
    report = {"schema": "pe-plo4-certified-target/v3", "binary_sha256": identities,
              "board": args.board, "ranges": original_ranges, "range_input_sha256": range_sha256,
              "integrity_errors": integrity_errors,
              "budgets": sorted(args.budgets), "target_chips": args.target_chips,
              "tolerance_chips": args.tolerance, "policy_tolerance": args.policy_tolerance,
              "backends": args.backends, "complete": complete, "parity_passed": parity,
              "runs": runs, "summary": summarize(runs, args.backends, args.target_chips),
              "timing_scope": "Fresh solve and native certification processes plus independent Python "
                              "oracle at each budget. Times exclude earlier budgets and report processing."}
    (args.output / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True,
                                                        allow_nan=False) + "\n")
    return 0 if complete and parity is not False else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", type=Path, required=True)
    parser.add_argument("--certifier", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--board", default="2c7dThJsQc")
    parser.add_argument("--range0", required=True)
    parser.add_argument("--range1", required=True)
    parser.add_argument("--budgets", type=int, nargs="+", default=[5, 10, 20, 40])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--target-chips", type=float, required=True)
    parser.add_argument("--backends", choices=["cpu", "cuda"], nargs="+", default=["cpu", "cuda"])
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--tolerance", type=float, default=1e-5)
    parser.add_argument("--policy-tolerance", type=float, default=1e-4)
    args = parser.parse_args()
    if (min(args.budgets) < 1 or len(set(args.budgets)) != len(args.budgets)
            or args.repeats < 1 or len(set(args.backends)) != len(args.backends)
            or not math.isfinite(args.target_chips) or args.target_chips < 0
            or not math.isfinite(args.timeout) or args.timeout <= 0
            or not math.isfinite(args.tolerance) or args.tolerance < 0
            or not math.isfinite(args.policy_tolerance) or args.policy_tolerance < 0):
        parser.error("invalid workload, target or tolerance")
    args.lane, args.certifier, args.output = (p.resolve() for p in (args.lane, args.certifier, args.output))
    return campaign(args)


if __name__ == "__main__":
    raise SystemExit(main())
