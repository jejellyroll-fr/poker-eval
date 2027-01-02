"""Measure original-game quality at common observed phase-time budgets."""
import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics

from . import audit_matched_turn, matched_turn_quality as matched

CHECKPOINTS = (1, 5, 10, 25, 50, 100, 200, 350, 500)
BUDGETS = (.02, .05, .1, .25, .5, 1.)


def summarize(report, budgets=BUDGETS):
    audit_matched_turn.audit(report)
    if not budgets or any(type(b) not in (int, float) or not math.isfinite(b) or b <= 0
                          for b in budgets) or list(budgets) != sorted(set(budgets)):
        raise ValueError("budgets must be positive, finite and increasing")
    results = {}
    for run in report["runs"]:
        by_budget = {}
        for budget in budgets:
            samples = []
            for rep in run["repetitions"]:
                points = [(row, rep["preprocessing_seconds"] + row["solve_seconds"] +
                           row["verification_seconds"]) for row in rep["checkpoints"]]
                eligible = [(row, seconds) for row, seconds in points if seconds <= budget]
                hit = eligible[-1] if eligible else None
                samples.append({"status": "observed" if hit else "no_checkpoint_within_budget",
                                "iteration": hit[0]["iteration"] if hit else None,
                                "phase_seconds": hit[1] if hit else None,
                                "original_nashconv_bb": hit[0]["original_nashconv_bb"] if hit else None,
                                "policy_sha256": hit[0].get("policy_sha256") if hit else None,
                                "horizon_exhausted": bool(hit and hit[0]["iteration"] == points[-1][0]["iteration"])})
            values = [s["original_nashconv_bb"] for s in samples if s["status"] == "observed"]
            by_budget[str(budget)] = {"runs": samples, "quality_min_median_max_bb":
                [min(values), statistics.median(values), max(values)] if len(values) == len(samples) else None}
        results[f'{run["size"]}/{run["mode"]}'] = {"fixture_sha256": run["fixture_sha256"], "budgets": by_budget}
    for key, group in results.items():
        size = key.split("/")[0]
        reference = results[f"{size}/identity"]
        if group["fixture_sha256"] != reference["fixture_sha256"]:
            raise ValueError("different original games")
        for budget, row in group["budgets"].items():
            base = reference["budgets"][budget]["runs"]
            differences = [a["original_nashconv_bb"] - b["original_nashconv_bb"]
                           for a, b in zip(row["runs"], base) if a["status"] == b["status"] == "observed"]
            row["candidate_minus_identity_bb"] = {"paired_observations": len(differences),
                "median_all_repeats": statistics.median(differences) if len(differences) == len(base) else None}
    return {"schema": "pe-fixed-budget-quality/v1", "budgets_seconds": list(budgets),
            "scope": "Latest observed checkpoint within cold preprocessing + solve + cumulative verification. "
                     "No interpolation. Process startup excluded. Positive differences mean worse quality.",
            "source_report_sha256": matched.digest(report), "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="audit an existing matched-turn report (.json or .json.gz)")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--capture", type=Path, help="save new source report as gzip; required for a new run")
    parser.add_argument("--frozen", type=Path, help="independently audit and reconcile a frozen policy archive")
    args = parser.parse_args()
    if args.output.exists() or (args.capture and args.capture.exists()) or (not args.source and not args.capture):
        parser.error("use new output paths and provide --capture for a new run")
    if args.source:
        opener = gzip.open if args.source.suffix == ".gz" else open
        with opener(args.source, "rt", encoding="utf-8") as source:
            report = json.load(source)
    else:
        report = matched.run(checkpoints=list(CHECKPOINTS))
    result = summarize(report)
    if args.frozen:
        from . import frozen_turn_audit
        opener = gzip.open if args.frozen.suffix == ".gz" else open
        with opener(args.frozen, "rt", encoding="utf-8") as source:
            frozen = json.load(source)
        result["frozen_audit"] = frozen_turn_audit.audit(frozen)
        result["frozen_reconciliation"] = audit_matched_turn.reconcile_frozen(report, frozen)
        result["frozen_report_sha256"] = matched.digest(frozen)
    if args.capture:
        with args.capture.open("xb") as raw:
            with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as zipped:
                zipped.write(json.dumps(report, separators=(",", ":"), allow_nan=False).encode())
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
