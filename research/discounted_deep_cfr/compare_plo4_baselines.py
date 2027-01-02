#!/usr/bin/env python3
"""Compare certified checkpoint reports on one bounded PLO4 fixture."""

import argparse
import hashlib
import json
import math
from pathlib import Path


def load_run(directory):
    report = json.loads((directory / "report.json").read_text())
    schema = report.get("schema")
    if schema == "tabular-plo4-time-to-target/v1":
        label = report["solver"]
    elif schema == "neural-plo4-time-to-target/v1":
        label = "{}-{}-seed{}".format(report["variant"], report["baseline"], report["seed"])
    else:
        raise ValueError("unsupported report schema")
    if report["initial_pot_units"] != 2 or report["bet_units"] != 1:
        raise ValueError("incompatible pot or bet units")
    points = report["checkpoints"]
    iterations = [p["iteration"] for p in points]
    if not iterations or iterations != sorted(set(iterations)):
        raise ValueError("checkpoints must be nonempty and strictly increasing")
    for point in points:
        raw = (directory / "policy-{}.json".format(point["iteration"])).read_bytes()
        if hashlib.sha256(raw).hexdigest() != point["policy_sha256"]:
            raise ValueError("policy hash differs from report")
        check = point["independent_check"]
        lp, spiel = check["sequence_form_exploitability"], check["openspiel_exploitability"]
        quality = point["pot_normalized_exploitability"]
        if (not all(math.isfinite(x) and x >= 0 for x in (lp, spiel, quality))
                or abs(lp - spiel) > 1e-6 or abs(quality - lp / 2) > 1e-9):
            raise ValueError("inconsistent certificate or pot normalization")
        solve, elapsed = point["solve_seconds"], point["elapsed_seconds"]
        if not all(math.isfinite(x) and x > 0 for x in (solve, elapsed)) or elapsed < solve:
            raise ValueError("invalid solve or elapsed timing")
    return report, label


def compare(directories, targets):
    if not targets or len(set(targets)) != len(targets) or any(not math.isfinite(t) or t <= 0 for t in targets):
        raise ValueError("targets must be finite and positive")
    loaded = [load_run(directory) for directory in directories]
    if not any(r["schema"].startswith("tabular-") for r, _ in loaded):
        raise ValueError("requires a tabular report")
    if not any(r["schema"].startswith("neural-") for r, _ in loaded):
        raise ValueError("requires a neural report")
    reference = loaded[0][0]
    identity = (reference["fixture_id"], reference["fixture_sha256"],
                [p["iteration"] for p in reference["checkpoints"]])
    labels = set()
    runs = []
    for report, label in loaded:
        current = (report["fixture_id"], report["fixture_sha256"],
                   [p["iteration"] for p in report["checkpoints"]])
        if current != identity or label in labels:
            raise ValueError("fixture, checkpoint schedule or run label differs")
        labels.add(label)
        points = report["checkpoints"]
        hits = {}
        for target in targets:
            hit = next((p for p in points if p["pot_normalized_exploitability"] <= target), None)
            hits[str(target)] = {
                "status": "reached" if hit else "censored",
                "iteration": hit["iteration"] if hit else None,
                "solve_seconds": hit["solve_seconds"] if hit else None,
                "elapsed_seconds": hit["elapsed_seconds"] if hit else None,
            }
        runs.append({"label": label, "final_pot_fraction": points[-1]["pot_normalized_exploitability"],
                     "precision": report.get("environment", {}).get("precision", "unrecorded"),
                     "peak_rss_native": report["peak_rss_native"],
                     "peak_rss_unit": report["peak_rss_unit"], "targets": hits})
    return {"schema": "plo4-baseline-comparison/v1", "fixture_id": identity[0],
            "fixture_sha256": identity[1], "checkpoints": identity[2], "runs": runs,
            "precision_matched": len({r["precision"] for r in runs}) == 1
                and all(r["precision"] != "unrecorded" for r in runs),
            "scope": "bounded synthetic river only; native #284 comparison remains open"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, action="append", required=True)
    parser.add_argument("--targets", type=float, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.run, args.targets)
    with args.output.open("x") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")


if __name__ == "__main__":
    main()
