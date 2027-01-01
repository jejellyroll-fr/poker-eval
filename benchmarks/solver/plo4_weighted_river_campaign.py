"""Run and independently certify a finite weighted multi-size PLO4 river campaign."""
import argparse
from collections import defaultdict
import math
import gzip
import hashlib
import json
import platform
import sys
from itertools import combinations
from pathlib import Path
import random
import statistics
import subprocess
import tempfile
import time

BOARDS = (
    ("k9", "Ks9d4c2hTs", 63, 68.5),
    ("a7", "As7c5d3h2s", 60, 75),
    ("qj", "QhJhTh9c8d", 72, 90),
)
METHODS = {
    "cfr": ["--algorithm", "cfr"],
    "dcfr": ["--algorithm", "dcfr", "--dcfr-schedule", "fixed"],
    "dcfr_hs30": ["--algorithm", "dcfr", "--dcfr-schedule", "hs30",
                  "--dcfr-horizon", "1000"],
}
RANKS = "23456789TJQKA"
SUITS = "cdhs"
CARDS = [rank + suit for suit in SUITS for rank in RANKS]
SEEDS = (11, 23, 37)
CHECKPOINTS = (100, 250, 500, 1000)
TARGETS = (0.1, 0.01, 0.005)
WALL_BUDGETS = (0.05, 0.1, 0.25, 0.5)


def ranges_for(board, width, seed):
    if not 4 <= width <= 89182:
        raise ValueError("width must be between four and 89182")
    dead = {board[i:i + 2] for i in range(0, 10, 2)}
    live = [c for c in CARDS if c not in dead]
    rng = random.Random(seed)
    hands = rng.sample(list(combinations(live, 4)), 2 * width)
    # Share some hands across seats to exercise blockers.
    seats = [hands[:width], hands[:4] + hands[width:2 * width - 4]]
    weights = ((0, 0.5, 1, 1.5, 2, 3), (2, 1, 0.5, 3, 0, 1.5))
    return [",".join("".join(hand) + ":" + str(weights[s][i % 6])
                     for i, hand in enumerate(seats[s])) for s in (0, 1)]


def parse_range(text):
    """Parse distinct four-card combinations with finite nonnegative weights."""
    seen, result = set(), []
    for entry in text.split(","):
        try:
            cards, raw_weight = entry.split(":")
            if len(cards) != 8:
                raise ValueError("invalid hand length")
            indices = [CARDS.index(cards[i:i + 2]) for i in range(0, 8, 2)]
            mask = sum(1 << i for i in set(indices))
            weight = float(raw_weight)
            if len(set(indices)) != 4 or mask in seen or not math.isfinite(weight) or weight < 0:
                raise ValueError("invalid or duplicate weighted hand")
        except (ValueError, OverflowError) as error:
            raise ValueError("invalid weighted range entry") from error
        seen.add(mask)
        result.append((mask, weight))
    return result


def compatible_weight(ranges):
    """Sum compatible weighted pairs by inclusion-exclusion over card subsets."""
    if len(ranges) != 2:
        raise ValueError("two seat ranges required")
    first, second = map(parse_range, ranges)
    subsets = defaultdict(float)
    for mask, weight in first:
        subset = mask
        while subset:
            subsets[subset] += weight
            subset = (subset - 1) & mask
        subsets[0] += weight
    def compatible(mask):
        terms = [subsets[0]]
        subset = mask
        while subset:
            terms.append((-1 if subset.bit_count() % 2 else 1) * subsets[subset])
            subset = (subset - 1) & mask
        return math.fsum(terms)
    return math.fsum(weight * compatible(mask) for mask, weight in second)


def environment(lane, certify):
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def command(args):
        try:
            return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    return {
        "platform": platform.platform(), "machine": platform.machine(),
        "cpu_model": command(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.processor(),
        "python": sys.version, "source_revision": command(["git", "rev-parse", "HEAD"]),
        "lane_sha256": digest(lane), "certifier_sha256": digest(certify),
    }


def invoke(command):
    start = time.perf_counter()
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - start
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {result.stderr}")
    return elapsed, result.stdout


def summarize(records):
    summary = {}
    matched_wall = {}
    quality_summary = {}
    costs = {}
    for spot, *_ in BOARDS:
        for method in METHODS:
            group = [r for r in records if r["spot"] == spot and r["method"] == method]
            targets = {}
            for target in TARGETS:
                hits = []
                for seed in SEEDS:
                    points = sorted((r for r in group if r["seed"] == seed),
                                    key=lambda r: r["iteration"])
                    hit = next((r for r in points if r["certificate"]["exploitability"]
                                ["percent_of_reference_pot"] <= target), None)
                    hits.append({"seed": seed, "iteration": hit["iteration"] if hit else None,
                                 "seconds": hit["solve_process_seconds"] if hit else None,
                                 "certification_seconds": hit["certification_process_seconds"] if hit else None,
                                 "end_to_end_seconds": hit["end_to_end_seconds"] if hit else None,
                                 "censored": hit is None})
                seconds = [h["seconds"] for h in hits if not h["censored"]]
                targets[str(target)] = {
                    "runs": hits, "reached": len(seconds),
                    "median_seconds": statistics.median(seconds) if seconds else None,
                }
            summary[f"{spot}/{method}"] = targets
            budgets = {}
            for budget in WALL_BUDGETS:
                samples = []
                for seed in SEEDS:
                    available = [r for r in group if r["seed"] == seed and
                                 r["solve_process_seconds"] <= budget]
                    point = max(available, key=lambda r: r["iteration"]) if available else None
                    samples.append({
                        "seed": seed,
                        "iteration": point["iteration"] if point else None,
                        "quality_pct": point["certificate"]["exploitability"]
                        ["percent_of_reference_pot"] if point else None,
                        "solve_process_seconds": point["solve_process_seconds"] if point else None,
                        "certification_process_seconds": point["certification_process_seconds"] if point else None,
                        "end_to_end_seconds": point["end_to_end_seconds"] if point else None,
                    })
                budgets[str(budget)] = samples
            matched_wall[f"{spot}/{method}"] = budgets
            final = [r for r in group if r["iteration"] == 1000]
            quality = [r["certificate"]["exploitability"]["percent_of_reference_pot"] for r in final]
            quality_summary[f"{spot}/{method}"] = {
                "percent_min_median_max": [min(quality), statistics.median(quality), max(quality)],
                "per_seed": {str(r["seed"]): r["certificate"]["exploitability"]["percent_of_reference_pot"]
                             for r in final},
            }
            costs[f"{spot}/{method}"] = [{
                "seed": r["seed"], "iteration": r["iteration"],
                "range_sizes": [len(parse_range(text)) for text in r["ranges"]],
                "ordered_compatible_weight": r["ordered_compatible_weight"],
                "solve_process_seconds": r["solve_process_seconds"],
                "native_solve_seconds": r["lane"]["timing"]["solve_seconds"],
                "native_br_seconds": r["lane"]["timing"]["br_seconds"],
                "certification_process_seconds": r["certification_process_seconds"],
                "end_to_end_seconds": r["end_to_end_seconds"],
                "peak_rss_bytes": r["lane"]["peak_rss_bytes"],
            } for r in group]
    return {"summary": summary, "matched_wall_seconds": matched_wall,
            "quality_at_1000": quality_summary, "checkpoint_costs": costs}


def run_campaign(lane, certify, output, width=32):
    output.mkdir(parents=True, exist_ok=True)
    records = []
    with tempfile.TemporaryDirectory(prefix="plo4-weighted-") as directory:
        tmp = Path(directory)
        tree_path, profile_path, report_path = (tmp / name for name in
                                               ("tree.json", "profile.json", "lane.json"))
        for name, board, pot, stack in BOARDS:
            for seed in SEEDS:
                ranges = ranges_for(board, width, seed)
                joint_mass = compatible_weight(ranges)
                range_args = ranges
                if width > 512:
                    paths = [tmp / f"range{seat}.txt" for seat in (0, 1)]
                    for path, text in zip(paths, ranges):
                        path.write_text(text)
                    range_args = ["@" + str(path) for path in paths]
                expected_identity = None
                for method, args in METHODS.items():
                    for iteration in CHECKPOINTS:
                        command = [
                            str(lane), "--board", board, "--pot", str(pot),
                            "--stack", str(stack), "--invested", "0", "--big-blind", "2",
                            "--bet-fractions", "0.5,1", "--raise-fractions", "1",
                            "--min-raise", "2", "--range0", range_args[0], "--range1", range_args[1],
                            "--iterations", str(iteration), "--exploitability-interval", "50",
                            "--seed", str(seed), *args, "--tree-manifest", str(tree_path),
                            "--frozen-strategy", str(profile_path), "--output", str(report_path),
                        ]
                        solve_wall, _ = invoke(command)
                        lane_report = json.loads(report_path.read_text())
                        tree = json.loads(tree_path.read_text())
                        profile = json.loads(profile_path.read_text())
                        verify_wall, text = invoke([
                            str(certify), "--tree-manifest", str(tree_path),
                            "--frozen-strategy", str(profile_path),
                            "--range0", range_args[0], "--range1", range_args[1],
                        ])
                        certificate = json.loads(text)
                        identity = (tree["tree_hash"], tuple(lane_report["range_hashes"]))
                        if expected_identity is None:
                            expected_identity = identity
                        if identity != expected_identity:
                            raise ValueError("tree or range identity changed between runs")
                        if (certificate["verdict"] != "certified" or
                            not certificate["converged"] or
                            certificate["tree_hash"] != identity[0] or
                            tuple(certificate["range_hashes"]) != identity[1] or
                            certificate["strategy_hash"] != profile["strategy_hash"] or
                            certificate["combos"]["joint_mass"] != joint_mass or
                            certificate["averaging"] != "average_policy"):
                            raise ValueError("independent certificate identity or status failed")
                        if abs(certificate["nashconv"]["chips"] -
                               lane_report["metrics"]["nash_conv"]) > 1e-8:
                            raise ValueError("independent NashConv differs from lane")
                        records.append({
                            "spot": name, "board": board, "seed": seed, "method": method,
                            "ordered_compatible_weight": joint_mass,
                            "iteration": iteration, "ranges": ranges,
                            "solve_process_seconds": solve_wall,
                            "certification_process_seconds": verify_wall,
                            "end_to_end_seconds": solve_wall + verify_wall,
                            "tree": tree, "profile": profile, "lane": lane_report,
                            "certificate": certificate,
                        })
    with (output / "profiles.json.gz").open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
            for record in records:
                compressed.write(json.dumps(record, separators=(",", ":")).encode() + b"\n")
    report = {
        "schema": "issue284-weighted-multisize/v2", "width": width,
        "environment": environment(lane, certify),
        "scope": "exact BR for declared weighted finite river games",
        "timing": "matched budgets use solve process time including internal BR and export; independent certification is separate",
        "checkpoints": CHECKPOINTS, "seeds": SEEDS, **summarize(records),
    }
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", type=Path, required=True)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int, default=32)
    args = parser.parse_args()
    run_campaign(args.lane.resolve(), args.certify.resolve(), args.output, args.width)


if __name__ == "__main__":
    main()
