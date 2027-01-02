"""Measure the standalone native precision controller on declared fixtures."""
import argparse
import hashlib
import json
import platform
import statistics
import subprocess  # nosec B404: local compiler and probe
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("research/pac_cfr/controller_cost_probe.c", "src/solver/domain/adaptive_precision.c",
           "include/poker_eval/solver/pe_adaptive_precision.h",
           "include/poker_eval/solver/pe_solver_config.h", "research/pac_cfr/controller_cost.py")
FLAGS = ["-O2", "-std=c11", "-I", str(ROOT / "include")]


def build(directory, compiler):
    executable = Path(directory) / "controller-cost"
    # nosemgrep: explicit compiler argument list
    subprocess.run([compiler, *FLAGS, *(str(ROOT / p) for p in SOURCES[:2]),
                    "-lm", "-o", str(executable)], check=True)  # nosec B603
    return executable


def measure(executable, scenario, mode, combos, iterations):
    # nosemgrep: local probe argument list
    output = subprocess.check_output(
        [str(executable), scenario, mode, str(combos), str(iterations)], text=True)  # nosec B603
    row = json.loads(output)
    counts = row["counts"]
    if row["elapsed_ns"] <= 0 or row["block_bytes"] <= 0 or len(counts) != 3:
        raise ValueError("invalid probe output")
    if mode == "controller" and sum(counts) != iterations:
        raise ValueError("incomplete controller decisions")
    if mode == "validate" and any(counts):
        raise ValueError("unexpected baseline decisions")
    return row


def audit_report(report):
    """Check provenance, complete case coverage, decisions and derived medians."""
    if report["schema"] != 1 or report["iterations"] < 1 or report["repeats"] < 1:
        raise ValueError("invalid report header")
    hashes = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in SOURCES}
    if report["sources_sha256"] != hashes:
        raise ValueError("source hashes differ")
    expected = {(scenario, combos) for scenario in ("reduced", "float", "tie")
                for combos in (1, 16, 128)}
    seen = set()
    for case in report["cases"]:
        key = (case["scenario"], case["combos"])
        if key not in expected or key in seen:
            raise ValueError("unexpected or duplicate case")
        seen.add(key)
        for mode in ("validate", "controller"):
            rows = case["samples"][mode]
            if len(rows) != report["repeats"]:
                raise ValueError("missing samples")
            for row in rows:
                counts = row["counts"]
                if (row["elapsed_ns"] <= 0 or row["block_bytes"] <= 0 or len(counts) != 3
                        or any(type(n) is not int or n < 0 for n in counts)):
                    raise ValueError("invalid sample")
                if mode == "validate" and any(counts):
                    raise ValueError("baseline has decisions")
                if mode == "controller":
                    if sum(counts) != report["iterations"]:
                        raise ValueError("incomplete decisions")
                    if key[0] == "reduced" and counts != [report["iterations"], 0, 0]:
                        raise ValueError("unexpected reduced decision")
                    if key[0] == "tie" and counts != [0, 0, report["iterations"]]:
                        raise ValueError("tie did not select F64")
            if len({(tuple(r["counts"]), r["block_bytes"]) for r in rows}) != 1:
                raise ValueError("inconsistent samples")
            median = statistics.median(r["elapsed_ns"] for r in rows) / report["iterations"]
            if case["median_ns_per_update"][mode] != median:
                raise ValueError("incorrect median")
    if seen != expected:
        raise ValueError("missing cases")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--iterations", type=int, default=3000)
    parser.add_argument("--repeats", type=int, default=5)
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--output", type=Path)
    destination.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.audit:
        audit_report(json.loads(args.audit.read_text()))
        return
    if not 1 <= args.iterations <= 10000000 or not 1 <= args.repeats <= 100:
        parser.error("iterations or repeats out of range")
    # nosemgrep: compiler version uses an explicit argument list
    report = {"schema": 1, "platform": platform.platform(),
              "compiler": subprocess.check_output([args.cc, "--version"], text=True).splitlines()[0],  # nosec B603
              "flags": ["-O2", "-std=c11", "-I", "include"], "iterations": args.iterations, "repeats": args.repeats,
              "sources_sha256": {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
                                 for p in SOURCES}, "cases": []}
    with tempfile.TemporaryDirectory() as directory:
        executable = build(directory, args.cc)
        for scenario in ("reduced", "float", "tie"):
            for combos in (1, 16, 128):
                samples = {"validate": [], "controller": []}
                for repeat in range(args.repeats):
                    modes = ("validate", "controller") if repeat % 2 == 0 else ("controller", "validate")
                    for mode in modes:
                        samples[mode].append(measure(executable, scenario, mode, combos, args.iterations))
                decisions = [r["counts"] for r in samples["controller"]]
                if any(c != decisions[0] for c in decisions):
                    raise ValueError("inconsistent controller decisions")
                report["cases"].append({"scenario": scenario, "combos": combos, "samples": samples,
                    "median_ns_per_update": {mode: statistics.median(r["elapsed_ns"] for r in rows)
                        / args.iterations for mode, rows in samples.items()}})
    audit_report(report)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
