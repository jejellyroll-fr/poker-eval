#!/usr/bin/env python3
"""Summarize repeated held-out transfer runs for one algorithm and budget."""

import argparse
import json
import statistics
from pathlib import Path


def moments(values):
    return {"mean": statistics.mean(values), "sample_stddev": statistics.stdev(values),
            "min": min(values), "max": max(values)}


def rss_bytes(costs):
    value = costs["peak_rss_native"]
    unit = costs["peak_rss_unit"]
    if unit == "bytes":
        return value
    if unit == "KiB":
        return value * 1024
    raise ValueError(f"unknown RSS unit {unit}")


def summarize(runs):
    if len(runs) < 2:
        raise ValueError("at least two training seeds are required")
    first = runs[0]
    seeds = [run["config"]["seed"] for run in runs]
    if len(set(seeds)) != len(seeds):
        raise ValueError("duplicate training seed")
    config = {k: v for k, v in first["config"].items() if k != "seed"}
    fixtures = [target["fixture"]["fixture_sha256"] for target in first["targets"]]
    for run in runs:
        if (run["algorithm"] != first["algorithm"] or run["source_fixture_sha256"] != first["source_fixture_sha256"]
                or {k: v for k, v in run["config"].items() if k != "seed"} != config
                or [target["fixture"]["fixture_sha256"] for target in run["targets"]] != fixtures):
            raise ValueError("runs must use the same algorithm, budget and fixtures")
    targets = []
    for index in range(len(fixtures)):
        rows = [run["targets"][index] for run in runs]
        targets.append({"fixture": rows[0]["fixture"], "split": rows[0]["split"],
                        "metrics": {key: moments([row[key] for row in rows]) for key in (
                            "exploitability", "policy_export_seconds", "network_forward_seconds", "exact_br_seconds")}})
    return {"algorithm": first["algorithm"], "seeds": seeds, "config": config, "targets": targets,
            "training_seconds": moments([run["training_seconds"] for run in runs]),
            "training_peak_rss_bytes": moments([rss_bytes(run["source_costs"]) for run in runs]),
            "checkpoint_bytes": moments([run["source_costs"]["checkpoint_bytes"] for run in runs]),
            "evaluation_peak_rss_bytes": moments([rss_bytes(run) for run in runs]),
            "uncertainty": "Sample standard deviation across training seeds; no confidence interval is inferred."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = summarize([json.loads(path.read_text()) for path in args.summary])
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
