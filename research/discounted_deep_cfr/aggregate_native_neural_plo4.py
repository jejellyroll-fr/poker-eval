#!/usr/bin/env python3
"""Aggregate independently audited, matched PLO4 pilot runs across seeds."""

import argparse
import hashlib
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.discounted_deep_cfr.audit_native_neural_plo4 import audit


def distribution(values):
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def aggregate(fixture, directories):
    if not directories:
        raise ValueError("at least one run is required")
    summaries, hashes = [], []
    for directory in directories:
        audit(fixture, directory)
        raw = (directory / "summary.json").read_bytes()
        summaries.append(json.loads(raw))
        hashes.append(hashlib.sha256(raw).hexdigest())
    first = summaries[0]
    fields = ("fixture_sha256", "native_binary_sha256", "native_build_identity",
              "neural_variant", "neural_baseline", "traversals_per_player_per_iteration")
    schedule = [p["iteration"] for p in first["runs"]["native"]]
    targets = set(first["targets"]["native"])
    seeds = set()
    neural_settings = None
    for directory, summary in zip(directories, summaries, strict=True):
        if any(summary[field] != first[field] for field in fields):
            raise ValueError("incompatible fixture, build or neural configuration")
        if summary["seed"] in seeds:
            raise ValueError("duplicate seed")
        seeds.add(summary["seed"])
        for kind in ("native", "neural"):
            if ([p["iteration"] for p in summary["runs"][kind]] != schedule
                    or set(summary["targets"][kind]) != targets):
                raise ValueError("incompatible checkpoints or targets")
        for iteration in schedule:
            report = json.loads((directory / f"neural-{iteration}" / "report.json").read_text())
            config = {k: v for k, v in report["config"].items()
                      if k not in ("iterations", "checkpoint_iterations", "targets")}
            settings = (config, report["environment"], report["torch"], report["device"])
            if neural_settings is not None and settings != neural_settings:
                raise ValueError("neural training settings or environment differ")
            neural_settings = settings
    groups = {}
    for kind in ("native", "neural"):
        points = {}
        for index, iteration in enumerate(schedule):
            rows = [s["runs"][kind][index] for s in summaries]
            points[str(iteration)] = {
                "pot_fraction": distribution([p["pot_normalized_exploitability"] for p in rows]),
                "process_wall_seconds": distribution([p["process_wall_seconds"] for p in rows])}
        hits = {}
        for target in sorted(targets, key=float):
            results = [s["targets"][kind][target] for s in summaries]
            times = [r["process_wall_seconds"] for r in results if r["status"] == "reached"]
            hits[target] = {"reached": len(times), "censored": len(results) - len(times),
                            "wall_seconds_reached_only": distribution(times) if times else None}
        groups[kind] = {"checkpoints": points, "targets": hits}
    return {"schema": "native-neural-plo4-aggregate/v1", "fixture_sha256": first["fixture_sha256"],
            "native_binary_sha256": first["native_binary_sha256"],
            "neural_variant": first["neural_variant"], "neural_baseline": first["neural_baseline"],
            "seeds": sorted(seeds), "source_summary_sha256": sorted(hashes), "groups": groups,
            "scope": "One bounded synthetic river. Ranges describe observed runs, not confidence intervals."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--run", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = aggregate(args.fixture, args.run)
    with args.output.open("x") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
