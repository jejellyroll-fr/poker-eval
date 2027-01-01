#!/usr/bin/env python3
"""Measure repeated quick benchmark runs without setting a performance gate."""

import argparse
import csv
import hashlib
import io
import json
import math
import platform
import statistics
import subprocess
from pathlib import Path


def parse_samples(output):
    samples = {}
    for row in csv.DictReader(io.StringIO(output)):
        key = tuple(row[field] for field in ("backend", "kernel", "batch", "actions", "combos"))
        value = float(row["ns_per_element"])
        if key in samples or not math.isfinite(value) or value <= 0:
            raise ValueError(f"Invalid or duplicate benchmark row: {key}")
        samples[key] = value
    if not samples:
        raise ValueError("Benchmark returned no samples")
    return samples


def summarize(runs):
    if len(runs) < 2 or any(run.keys() != runs[0].keys() for run in runs):
        raise ValueError("Need at least two runs with identical benchmark rows")
    result = []
    for key in runs[0]:
        values = [run[key] for run in runs]
        median = statistics.median(values)
        result.append({
            "case": dict(zip(("backend", "kernel", "batch", "actions", "combos"), key)),
            "ns_per_element": values,
            "median": median,
            "mad": statistics.median(abs(value - median) for value in values),
            "cv": statistics.stdev(values) / statistics.mean(values),
        })
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--machine-label", required=True)
    parser.add_argument("--runs", type=int, default=10)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.runs < 2 or args.warmup < 0:
        parser.error("--runs must be at least 2 and --warmup must be nonnegative")
    binary = args.binary.resolve()
    command = [str(binary), "--backend", "cpu_ref", "--quick", "--no-terminal", "--csv"]
    runs = []
    diagnostics = set()
    for index in range(args.warmup + args.runs):
        process = subprocess.run(command, capture_output=True, text=True, check=True)
        diagnostics.add(process.stderr.strip())
        samples = parse_samples(process.stdout)
        if index >= args.warmup:
            runs.append(samples)
    report = {
        "revision": args.revision, "machine_label": args.machine_label,
        "platform": platform.platform(), "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "arguments": command[1:], "warmup": args.warmup, "runs": args.runs,
        "diagnostics": sorted(diagnostics), "cases": summarize(runs),
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
