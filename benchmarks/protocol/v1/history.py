#!/usr/bin/env python3
"""Build a reproducible historical comparison from immutable v1 run reports.

This command derives a report from existing #348 run records. It does not
maintain a second database or alter source artifacts.
"""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
import tempfile
from pathlib import Path
import random
import re
import statistics
import sys
import tempfile
from typing import Any

from validate import load, validate_document, validate_report_for_manifest

COMPARISON_SCHEMA = "pe-benchmark-history-comparison/v2"
COMMIT_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
BOOTSTRAP_SAMPLES = 10_000


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_entry(report_path: Path, manifest_path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        report = load(report_path)
        manifest = load(manifest_path)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        return None, f"cannot read report/manifest: {error}"
    if not isinstance(report, dict) or not isinstance(manifest, dict):
        return None, "report and manifest must be JSON objects"
    errors = validate_report_for_manifest(report, manifest, manifest_path.resolve())
    if errors:
        return None, "; ".join(errors)
    if report.get("track") != "A":
        return None, "only verified Track A reports are comparable in history v1"
    if report.get("verification", {}).get("status") != "verified":
        return None, "independent verification is not complete"
    solver = report.get("solver", {})
    if not isinstance(solver.get("algorithm"), str) or not solver["algorithm"]:
        return None, "solver.algorithm is required for historical comparison"
    if not isinstance(solver.get("parameters"), dict):
        return None, "solver.parameters must explicitly identify the configuration"
    if not isinstance(solver.get("commit"), str) or not COMMIT_RE.fullmatch(solver["commit"]):
        return None, "solver.commit must be a full lowercase 40- or 64-digit revision"
    conditions = report.get("conditions", {})
    hardware = conditions.get("hardware", {}) if isinstance(conditions, dict) else {}
    if not isinstance(hardware, dict) or not isinstance(hardware.get("os"), str) or not hardware["os"]:
        return None, "conditions.hardware.os is required for historical comparison"
    if not isinstance(conditions.get("environment_sha256"), str):
        return None, "conditions.environment_sha256 is required (include build flags and runtime)"
    return {"report": report, "manifest": manifest,
            "report_path": str(report_path.resolve()),
            "manifest_path": str(manifest_path.resolve()),
            "report_sha256": sha256_file(report_path),
            "manifest_sha256": sha256_file(manifest_path)}, None


def identity(entry: dict[str, Any]) -> dict[str, Any]:
    """Return every comparability field except commit, version, run ID and seed."""
    report = entry["report"]
    solver = report["solver"]
    conditions = dict(report["conditions"])
    pairing_field = "replicate_id" if "replicate_id" in conditions else "seed"
    conditions.pop("seed", None)
    conditions.pop("replicate_id", None)
    model = report.get("abstraction_model")
    abstraction_identity = None
    if isinstance(model, dict):
        # Keep model/configuration provenance in the grouping key, but exclude
        # runtime and footprint measurements so improvements remain comparable.
        stable_fields = (
            "schema_version", "policy_id", "training_hand_count", "hole_cards",
            "bucket_count", "bucket_distribution", "fingerprint_fnv1a64", "seed",
            "cache_capacity", "lossy", "provenance_available",
        )
        abstraction_identity = {key: model[key] for key in stable_fields if key in model}
    return {
        "solver_name": solver["name"],
        "algorithm": solver["algorithm"],
        "parameters": solver["parameters"],
        "track": report["track"],
        "game_sha256": report["game_sha256"],
        "conditions": conditions,
        "pairing_field": pairing_field,
        "abstraction_model": abstraction_identity,
        "quality": {key: report["quality"][key]
                    for key in ("metric", "direction", "method", "target")},
    }


def reached_target(report: dict[str, Any]) -> bool:
    quality = report["quality"]
    estimate, target = quality["estimate"], quality["target"]
    quality_reached = (estimate <= target if quality["direction"] == "lower_is_better"
                       else estimate >= target)
    return quality_reached and report["stop_cause"] in {"target_reached", "quality_target"}


def bootstrap_interval(values: list[float], seed_material: str) -> dict[str, Any]:
    if len(values) < 2:
        return {"n": len(values), "mean": values[0] if values else None,
                "median": values[0] if values else None,
                "interval_95": None, "status": "insufficient_repeats"}
    rng = random.Random(int(hashlib.sha256(seed_material.encode("utf-8")).hexdigest()[:16], 16))
    means = [statistics.fmean(rng.choice(values) for _ in values)
             for _ in range(BOOTSTRAP_SAMPLES)]
    means.sort()
    return {
        "n": len(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
        "interval_95": {"lower": means[int(0.025 * (len(means) - 1))],
                        "upper": means[int(0.975 * (len(means) - 1))]},
        "interval_method": "nonparametric paired bootstrap of the arithmetic mean",
        "status": "reported",
    }


def trend(interval: dict[str, Any]) -> str:
    bounds = interval.get("interval_95")
    if not bounds:
        return "insufficient_repeats"
    if bounds["lower"] > 0.0:
        return "regression"
    if bounds["upper"] < 0.0:
        return "improvement"
    return "no_clear_change"


def compare_group(
    key: str,
    group: list[dict[str, Any]],
    baseline_commit: str,
) -> list[dict[str, Any]]:
    pairing_field = identity(group[0])["pairing_field"]
    by_commit: dict[str, dict[str, dict[str, Any] | None]] = {}
    for entry in group:
        report = entry["report"]
        commit = report["solver"]["commit"]
        conditions = report["conditions"]
        pair_id = (conditions["replicate_id"] if pairing_field == "replicate_id"
                   else f"seed:{conditions['seed']}")
        runs = by_commit.setdefault(commit, {})
        # A replicate ID pairs deterministic executions; a seed pairs
        # stochastic executions. Duplicate keys remain ambiguous.
        runs[pair_id] = None if pair_id in runs else entry
    if baseline_commit not in by_commit:
        return []
    baseline = by_commit[baseline_commit]
    results = []
    for candidate_commit, candidate in sorted(by_commit.items()):
        if candidate_commit == baseline_commit:
            continue
        eligible_pairs = {pair_id for pair_id in set(baseline) & set(candidate)
                          if baseline[pair_id] is not None and candidate[pair_id] is not None}
        # A replicate label alone cannot pair stochastic inputs from different
        # seeds. Keep those runs visible without including them in statistics.
        seed_mismatches = {pair_id for pair_id in eligible_pairs
                           if baseline[pair_id]["report"]["conditions"]["seed"] !=
                           candidate[pair_id]["report"]["conditions"]["seed"]}
        common_pairs = sorted(eligible_pairs - seed_mismatches)
        per_pair = []
        for pair_id in common_pairs:
            base_report = baseline[pair_id]["report"]  # type: ignore[index]
            candidate_report = candidate[pair_id]["report"]  # type: ignore[index]
            base_quality, candidate_quality = base_report["quality"], candidate_report["quality"]
            # Positive quality deltas always mean worse, independent of metric direction.
            quality_delta = (candidate_quality["estimate"] - base_quality["estimate"]
                             if base_quality["direction"] == "lower_is_better"
                             else base_quality["estimate"] - candidate_quality["estimate"])
            both_reached = reached_target(base_report) and reached_target(candidate_report)
            per_pair.append({
                "pair_id": pair_id,
                "baseline_seed": base_report["conditions"]["seed"],
                "candidate_seed": candidate_report["conditions"]["seed"],
                "baseline_run_id": base_report["run_id"],
                "candidate_run_id": candidate_report["run_id"],
                "baseline_report": baseline[pair_id]["report_path"],  # type: ignore[index]
                "candidate_report": candidate[pair_id]["report_path"],  # type: ignore[index]
                "baseline_manifest": baseline[pair_id]["manifest_path"],  # type: ignore[index]
                "candidate_manifest": candidate[pair_id]["manifest_path"],  # type: ignore[index]
                "baseline_solver_version": base_report["solver"]["version"],
                "candidate_solver_version": candidate_report["solver"]["version"],
                "baseline_report_sha256": baseline[pair_id]["report_sha256"],  # type: ignore[index]
                "candidate_report_sha256": candidate[pair_id]["report_sha256"],  # type: ignore[index]
                "baseline_manifest_sha256": baseline[pair_id]["manifest_sha256"],  # type: ignore[index]
                "candidate_manifest_sha256": candidate[pair_id]["manifest_sha256"],  # type: ignore[index]
                "baseline_target_reached": reached_target(base_report),
                "candidate_target_reached": reached_target(candidate_report),
                "quality_worsening_delta": quality_delta,
                "wall_seconds_delta": (
                    candidate_report["resources"]["wall_seconds"] -
                    base_report["resources"]["wall_seconds"] if both_reached else None),
                "peak_memory_bytes_delta": (
                    candidate_report["resources"]["peak_memory_bytes"] -
                    base_report["resources"]["peak_memory_bytes"]),
            })
        quality = bootstrap_interval(
            [row["quality_worsening_delta"] for row in per_pair], key + candidate_commit + "quality")
        memory = bootstrap_interval(
            [float(row["peak_memory_bytes_delta"]) for row in per_pair], key + candidate_commit + "memory")
        reached_deltas = [row["wall_seconds_delta"] for row in per_pair
                          if row["wall_seconds_delta"] is not None]
        wall = bootstrap_interval([float(value) for value in reached_deltas],
                                  key + candidate_commit + "wall")
        results.append({
            "identity_sha256": key,
            "pairing_field": pairing_field,
            "baseline_commit": baseline_commit,
            "candidate_commit": candidate_commit,
            "baseline_solver_version": next(
                e["report"]["solver"]["version"] for e in group
                if e["report"]["solver"]["commit"] == baseline_commit),
            "candidate_solver_version": next(
                e["report"]["solver"]["version"] for e in group
                if e["report"]["solver"]["commit"] == candidate_commit),
            "matched_pair_count": len(common_pairs),
            "unmatched_baseline_pairs": sorted(
                pair_id for pair_id, entry in baseline.items()
                if entry is not None and (pair_id not in candidate or candidate[pair_id] is None
                                          or pair_id in seed_mismatches)),
            "unmatched_candidate_pairs": sorted(
                pair_id for pair_id, entry in candidate.items()
                if entry is not None and (pair_id not in baseline or baseline[pair_id] is None
                                          or pair_id in seed_mismatches)),
            "seed_mismatch_pairs": sorted(seed_mismatches),
            "ambiguous_baseline_pairs": sorted(
                pair_id for pair_id, entry in baseline.items() if entry is None),
            "ambiguous_candidate_pairs": sorted(
                pair_id for pair_id, entry in candidate.items() if entry is None),
            "per_pair": per_pair,
            "quality_worsening": quality,
            "quality_trend": trend(quality),
            "wall_seconds_delta": wall,
            "wall_seconds_trend": (
                trend(wall) if len(reached_deltas) == len(per_pair)
                else "censored_target_unreached"),
            "peak_memory_bytes_delta": memory,
            "peak_memory_trend": trend(memory),
            "time_to_target_status": (
                "no_common_pairs" if not per_pair else
                "complete" if len(reached_deltas) == len(per_pair) else
                "censored_target_unreached"),
        })
    return results


def build_history(entries: list[dict[str, Any]], baseline_commit: str) -> dict[str, Any]:
    run_id_counts = Counter(entry["report"]["run_id"] for entry in entries)
    grouped: dict[str, list[dict[str, Any]]] = {}
    excluded = [{"run_id": run_id, "reason": "duplicate run_id"}
                for run_id, count in sorted(run_id_counts.items()) if count > 1]
    for entry in entries:
        report = entry["report"]
        run_id = report["run_id"]
        if run_id_counts[run_id] > 1:
            continue
        key = digest(identity(entry))
        grouped.setdefault(key, []).append(entry)
    comparisons = []
    for key, group in sorted(grouped.items()):
        commits = {entry["report"]["solver"]["commit"] for entry in group}
        comparisons.extend(compare_group(key, group, baseline_commit))
        if baseline_commit not in commits:
            excluded.append({"identity_sha256": key,
                             "run_ids": [e["report"]["run_id"] for e in group],
                             "reason": "selected baseline commit is absent for this exact configuration"})
        elif len(commits) == 1:
            excluded.append({"identity_sha256": key,
                             "run_ids": [e["report"]["run_id"] for e in group],
                             "reason": "only one solver commit is present"})
    return {
        "schema": COMPARISON_SCHEMA,
        "baseline_commit": baseline_commit,
        "bootstrap_samples": BOOTSTRAP_SAMPLES,
        "positive_delta_means": "worse for quality, slower for wall time, or more peak memory",
        "comparisons": comparisons,
        "excluded": excluded,
    }


def publish_history(output_path, document):
    """Publish a complete file exclusively, including against late symlinks."""
    fd, temporary = tempfile.mkstemp(prefix=".history-", dir=output_path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(document, output, indent=2, sort_keys=True, allow_nan=False)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.link(temporary, output_path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", action="append", nargs=2, metavar=("REPORT", "MANIFEST"),
                        required=True, help="repeat for each immutable report and its game manifest")
    parser.add_argument("--baseline-commit", required=True, help="full commit SHA to compare against")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("--output must be a fresh path; refusing to overwrite evidence")
    if not COMMIT_RE.fullmatch(args.baseline_commit):
        parser.error("--baseline-commit must be a full lowercase 40- or 64-digit revision")
    entries, excluded = [], []
    input_paths = set()
    for report_arg, manifest_arg in args.entry:
        report_path, manifest_path = Path(report_arg), Path(manifest_arg)
        input_paths.update((report_path.resolve(), manifest_path.resolve()))
        # Protect every referenced topology artifact, including when its
        # report is later excluded from comparison or its hash is invalid.
        try:
            manifest = load(manifest_path)
        except (OSError, json.JSONDecodeError, ValueError):
            manifest = None
        if isinstance(manifest, dict):
            action_tree = manifest.get("action_tree")
            artifact = action_tree.get("artifact") if isinstance(action_tree, dict) else None
            if isinstance(artifact, str) and artifact:
                input_paths.add((manifest_path.parent / artifact).resolve())
        entry, error = load_entry(report_path, manifest_path)
        if error:
            excluded.append({"report": str(report_path), "manifest": str(manifest_path),
                             "reason": error})
        else:
            entries.append(entry)
    output_path = args.output.absolute()
    if output_path.resolve() in input_paths:
        parser.error("--output must not overwrite an input report, manifest, or action-tree artifact")
    if not entries:
        print("no eligible benchmark reports", file=sys.stderr)
        return 1
    document = build_history(entries, args.baseline_commit)
    document["excluded"].extend(excluded)
    schema_errors = validate_document(document, "history-comparison.schema.json")
    if schema_errors:
        print("invalid history comparison: " + "; ".join(schema_errors), file=sys.stderr)
        return 1
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        publish_history(output_path, document)
    except (OSError, ValueError) as error:
        print(f"cannot publish history without overwriting evidence: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"schema": document["schema"],
                      "comparisons": len(document["comparisons"]),
                      "excluded": len(document["excluded"]),
                      "output": str(output_path)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
