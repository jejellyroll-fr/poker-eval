"""Compact, resumable independent certification of wide weighted PLO4 rivers."""
import argparse
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

from plo4_weighted_river_campaign import (
    BOARDS, METHODS, CHECKPOINTS, TARGETS, compatible_weight, environment, ranges_for,
)


def append_record(path, value):
    # Each completed record is a separate gzip member, permitting incremental reads.
    with gzip.open(path, "at", encoding="utf-8") as stream:
        stream.write(json.dumps(value, separators=(",", ":"), allow_nan=False) + "\n")


def read_records(path):
    if not path.exists():
        return []
    with gzip.open(path, "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def invoke(command, timeout):
    start = time.perf_counter()
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                            env={**os.environ, "OMP_NUM_THREADS": "1"}, check=False)
    elapsed = time.perf_counter() - start
    if result.returncode:
        raise RuntimeError(f"exit {result.returncode}: {result.stderr[-2000:]}")
    return elapsed, result.stdout


def validate(lane, tree, profile, cert, mass, identity):
    actual = (tree["tree_hash"], tuple(lane["range_hashes"]))
    if identity is not None and actual != identity:
        raise ValueError("tree or range identity changed")
    if (cert["verdict"] != "certified" or not cert["converged"] or
            cert["mode"] != "exact" or cert["guarantee"] != "nash" or
            cert["tree_hash"] != actual[0] or tuple(cert["range_hashes"]) != actual[1] or
            cert["strategy_hash"] != profile["strategy_hash"] or
            cert["combos"]["joint_mass"] != mass or cert["averaging"] != "average_policy" or
            not cert["exactness_scope"]["all_legal_deviations"]):
        raise ValueError("independent certificate identity or status failed")
    if not math.isclose(cert["nashconv"]["chips"], lane["metrics"]["nash_conv"],
                        rel_tol=0, abs_tol=1e-8):
        raise ValueError("independent NashConv differs from lane")
    return actual


def summarize(records, boards, methods, checkpoints):
    result = {}
    for spot, *_ in boards:
        for method in methods:
            points = sorted((r for r in records if r["spot"] == spot and
                             r["method"] == method), key=lambda r: r["iteration"])
            targets = {}
            for target in TARGETS:
                hit = next((r for r in points if r["certificate"]["exploitability"]
                            ["percent_of_reference_pot"] <= target), None)
                targets[str(target)] = ({
                    "iteration": hit["iteration"], "solve_seconds": hit["solve_process_seconds"],
                    "verification_seconds": hit["certification_process_seconds"],
                    "end_to_end_seconds": hit["end_to_end_seconds"], "status": "observed",
                } if hit else {"status": "censored" if len(points) == len(checkpoints)
                               else "incomplete"})
            budgets = {}
            for seconds in (60, 180, 600, 1800, 3600, 7200):
                available = [r for r in points if r["solve_process_seconds"] <= seconds]
                point = max(available, key=lambda r: r["iteration"], default=None)
                budgets[str(seconds)] = ({
                    "iteration": point["iteration"],
                    "quality_pct": point["certificate"]["exploitability"]["percent_of_reference_pot"],
                    "solve_seconds": point["solve_process_seconds"],
                    "verification_seconds": point["certification_process_seconds"],
                } if point else None)
            result[f"{spot}/{method}"] = {"completed_checkpoints": [r["iteration"] for r in points],
                                          "targets": targets, "wall_budget_seconds": budgets}
    return result


def run(lane, certify, output, binary_revision, width=19000, seed=11,
        boards=BOARDS, methods=METHODS, checkpoints=CHECKPOINTS, timeout=1800):
    output.mkdir(parents=True, exist_ok=True)
    machine = environment(lane, certify)
    # The caller may launch from any checkout. Binary provenance is supplied explicitly.
    machine.pop("source_revision", None)
    metadata = {
        "schema": "issue284-wide-weighted/v1", "width": width, "seed": seed,
        "binary_revision": binary_revision, "environment": machine,
        "boards": boards, "methods": methods, "checkpoints": checkpoints,
        "tree": {"bet_fractions": [0.5, 1], "raise_fractions": [1], "min_raise": 2,
                 "big_blind": 2, "invested": 0, "rake": 0},
        "timing": "fresh process per checkpoint; solve process includes internal BR and export; "
                  "independent certification measured separately",
        "scope": "exact BR for declared finite weighted HU PLO4 river games only",
        "policy_storage": "temporary frozen policies; hashes and complete input ranges retained",
        "workers": 1, "targets_percent_of_initial_pot": TARGETS,
    }
    manifest = output / "manifest.json"
    if manifest.exists():
        if json.loads(manifest.read_text()) != json.loads(json.dumps(metadata)):
            raise ValueError("existing campaign metadata differs")
    else:
        manifest.write_text(json.dumps(metadata, indent=2) + "\n")
    records_path = output / "records.jsonl.gz"
    records = read_records(records_path)
    done = {(r["spot"], r["method"], r["iteration"]) for r in records}
    ranges_path = output / "ranges.jsonl.gz"
    saved_ranges = {r["spot"]: r for r in read_records(ranges_path)}
    with tempfile.TemporaryDirectory(prefix="plo4-wide-") as directory:
        tmp = Path(directory)
        tree_path, profile_path, report_path = (tmp / n for n in
                                                ("tree.json", "profile.json", "lane.json"))
        for spot, board, pot, stack in boards:
            ranges = ranges_for(board, width, seed)
            mass = compatible_weight(ranges)
            range_record = {"spot": spot, "board": board, "ranges": ranges,
                            "ordered_compatible_weight": mass}
            if spot in saved_ranges:
                if saved_ranges[spot] != range_record:
                    raise ValueError("saved range differs")
            else:
                append_record(ranges_path, range_record)
            paths = [tmp / f"range{s}.txt" for s in (0, 1)]
            for path, contents in zip(paths, ranges):
                path.write_text(contents)
            range_args = ["@" + str(path) for path in paths]
            identity = None
            for r in records:
                if r["spot"] == spot:
                    identity = (r["tree"]["tree_hash"], tuple(r["lane"]["range_hashes"]))
                    break
            for method, args in methods.items():
                for iteration in checkpoints:
                    key = (spot, method, iteration)
                    if key in done:
                        continue
                    print(f"Starting {key}", flush=True)
                    command = [
                        str(lane), "--board", board, "--pot", str(pot), "--stack", str(stack),
                        "--invested", "0", "--big-blind", "2", "--bet-fractions", "0.5,1",
                        "--raise-fractions", "1", "--min-raise", "2",
                        "--range0", range_args[0], "--range1", range_args[1],
                        "--iterations", str(iteration), "--exploitability-interval", "50",
                        "--seed", str(seed), *args, "--tree-manifest", str(tree_path),
                        "--frozen-strategy", str(profile_path), "--output", str(report_path),
                    ]
                    solve_wall, _ = invoke(command, timeout)
                    lane_report = json.loads(report_path.read_text())
                    tree = json.loads(tree_path.read_text())
                    profile = json.loads(profile_path.read_text())
                    verify_wall, text = invoke([
                        str(certify), "--tree-manifest", str(tree_path),
                        "--frozen-strategy", str(profile_path), "--range0", range_args[0],
                        "--range1", range_args[1]], timeout)
                    cert = json.loads(text)
                    identity = validate(lane_report, tree, profile, cert, mass, identity)
                    cert.pop("input", None)  # temporary paths have no replay value
                    record = {"spot": spot, "board": board, "method": method,
                              "iteration": iteration, "seed": seed, "tree": tree,
                              "strategy_hash": profile["strategy_hash"], "lane": lane_report,
                              "certificate": cert, "ordered_compatible_weight": mass,
                              "solve_process_seconds": solve_wall,
                              "certification_process_seconds": verify_wall,
                              "end_to_end_seconds": solve_wall + verify_wall}
                    append_record(records_path, record)
                    records.append(record)
                    print(f"Certified {key}: {cert['exploitability']['percent_of_reference_pot']:.6g}% "
                          f"solve={solve_wall:.2f}s verify={verify_wall:.2f}s", flush=True)
                    profile_path.unlink()
    (output / "summary.json").write_text(json.dumps(
        summarize(records, boards, methods, checkpoints), indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", type=Path, required=True)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--binary-revision", required=True)
    parser.add_argument("--width", type=int, default=19000)
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    run(args.lane.resolve(), args.certify.resolve(), args.output.resolve(),
        args.binary_revision, args.width, timeout=args.timeout)


if __name__ == "__main__":
    main()
