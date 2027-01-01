#!/usr/bin/env python3
"""Create reproducible, leakage-checked held-out splits for #460 campaigns.

This is an offline research adapter. It validates each source corpus and
assigns whole corpus manifests to train/validation partitions. Calibration
math and solver-domain APIs are deliberately outside this module.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

from validate_observations import ObservationError, iso_utc, validate_dataset


SCHEMA = "pe-population-calibration-campaign/v1"
REPORT_SCHEMA = "pe-population-calibration-split-report/v1"
MAX_DATASETS = 100_000


def fail(message: str) -> None:
    raise ObservationError(message)


def nonempty_string(value: Any, label: str, max_bytes: int = 512) -> str:
    if (not isinstance(value, str) or not value or len(value.encode("utf-8")) >= max_bytes
            or any(ord(character) < 0x20 for character in value)):
        fail(f"{label} must be a non-empty bounded string")
    return value


def exact_keys(value: Any, required: set[str], label: str) -> None:
    if not isinstance(value, dict):
        fail(f"{label} must be an object")
    missing = required - set(value)
    extra = set(value) - required
    if missing:
        fail(f"{label} is missing keys: {', '.join(sorted(missing))}")
    if extra:
        fail(f"{label} has unsupported keys: {', '.join(sorted(extra))}")


def load_campaign(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    try:
        campaign = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ObservationError(f"cannot read campaign manifest: {exc}") from exc
    exact_keys(campaign,
               {"schema", "campaign_id", "split_method", "holdout_fraction", "seed", "datasets"},
               "campaign")
    if campaign.get("schema") != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    campaign_id = nonempty_string(campaign.get("campaign_id"), "campaign_id")
    method = campaign.get("split_method")
    if not isinstance(method, str) or method not in {"chronological", "grouped"}:
        fail("split_method must be chronological or grouped")
    holdout_fraction = campaign.get("holdout_fraction")
    if (isinstance(holdout_fraction, bool) or not isinstance(holdout_fraction, (int, float))
            or not math.isfinite(holdout_fraction) or not 0.0 < holdout_fraction < 1.0):
        fail("holdout_fraction must be finite and in (0, 1)")
    seed = campaign.get("seed")
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed <= 0xFFFFFFFFFFFFFFFF:
        fail("seed must be an unsigned 64-bit integer")
    sources = campaign.get("datasets")
    if not isinstance(sources, list) or not 2 <= len(sources) <= MAX_DATASETS:
        fail("datasets must contain between 2 and 100000 source manifests")

    resolved_paths: set[Path] = set()
    dataset_ids: set[str] = set()
    records: list[dict[str, Any]] = []
    for index, source in enumerate(sources):
        exact_keys(source, {"manifest", "group_id", "start_utc", "end_utc"}, f"datasets[{index}]")
        manifest_name = nonempty_string(source.get("manifest"), f"datasets[{index}].manifest")
        group_id = nonempty_string(source.get("group_id"), f"datasets[{index}].group_id")
        start = iso_utc(source.get("start_utc"), f"datasets[{index}].start_utc")
        end = iso_utc(source.get("end_utc"), f"datasets[{index}].end_utc")
        if start >= end:
            fail(f"datasets[{index}] end_utc must be later than start_utc")
        manifest_path = (path.parent / manifest_name).resolve()
        if manifest_path in resolved_paths:
            fail("each campaign entry must reference a distinct corpus manifest")
        resolved_paths.add(manifest_path)
        try:
            raw_bytes = manifest_path.read_bytes()
            dataset = json.loads(raw_bytes.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ObservationError(f"cannot read dataset manifest {manifest_name}: {exc}") from exc
        validation = validate_dataset(dataset)
        dataset_start = iso_utc(dataset["sampling_window"]["start_utc"],
                                f"{manifest_name}.sampling_window.start_utc")
        dataset_end = iso_utc(dataset["sampling_window"]["end_utc"],
                              f"{manifest_name}.sampling_window.end_utc")
        if (start, end) != (dataset_start, dataset_end):
            fail(f"datasets[{index}] window must exactly match its validated corpus sampling_window")
        dataset_id = validation["dataset_id"]
        if dataset_id in dataset_ids:
            fail("dataset_id values must be unique within a campaign")
        dataset_ids.add(dataset_id)
        records.append({
            "dataset_id": dataset_id,
            "manifest": manifest_name,
            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "group_id": group_id,
            "start": start,
            "end": end,
        })

    metadata = {
        "campaign_id": campaign_id,
        "split_method": method,
        "holdout_fraction": float(holdout_fraction),
        "seed": seed,
    }
    return metadata, records


def partition(records: list[dict[str, Any]], method: str,
              holdout_fraction: float, seed: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if method == "chronological":
        ordered = sorted(records, key=lambda row: (row["start"], row["end"], row["dataset_id"]))
        for previous, current in zip(ordered, ordered[1:]):
            if previous["end"] > current["start"]:
                fail("chronological corpus windows overlap; time leakage cannot be ruled out")
        holdout_count = min(len(ordered) - 1,
                            max(1, int(math.floor(len(ordered) * holdout_fraction + 0.5))))
        train = ordered[:-holdout_count]
        validation = ordered[-holdout_count:]
        train_groups = {row["group_id"] for row in train}
        if any(row["group_id"] in train_groups for row in validation):
            fail("chronological boundary splits a group across train and validation")
        return train, validation

    groups = sorted({row["group_id"] for row in records}, key=lambda group: (
        hashlib.sha256(f"{seed}\0{group}".encode("utf-8")).digest(), group
    ))
    if len(groups) < 2:
        fail("grouped split requires at least two distinct groups")
    holdout_count = min(len(groups) - 1,
                        max(1, int(math.floor(len(groups) * holdout_fraction + 0.5))))
    validation_groups = set(groups[-holdout_count:])
    train = [row for row in records if row["group_id"] not in validation_groups]
    validation = [row for row in records if row["group_id"] in validation_groups]
    return train, validation


def report_for(metadata: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    train, validation = partition(records, metadata["split_method"],
                                  metadata["holdout_fraction"], metadata["seed"])

    def public_rows(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
        return [{
            "dataset_id": row["dataset_id"],
            "manifest": row["manifest"],
            "manifest_sha256": row["sha256"],
            "group_id": row["group_id"],
            "start_utc": row["start"].isoformat().replace("+00:00", "Z"),
            "end_utc": row["end"].isoformat().replace("+00:00", "Z"),
        } for row in sorted(rows, key=lambda item: (item["start"], item["dataset_id"]))]

    train_groups = {row["group_id"] for row in train}
    validation_groups = {row["group_id"] for row in validation}
    train_end = max(row["end"] for row in train)
    validation_start = min(row["start"] for row in validation)
    return {
        "schema": REPORT_SCHEMA,
        **metadata,
        "train": public_rows(train),
        "validation": public_rows(validation),
        "group_overlap": sorted(train_groups & validation_groups),
        "chronological_order": train_end <= validation_start,
        "claims": {
            "real_population_validated": False,
            "selection_bias_corrected": False,
            "universal_exploitability_guarantee": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, help="versioned offline campaign manifest")
    parser.add_argument("--output", type=Path, help="write the deterministic split report to this path")
    args = parser.parse_args(argv)
    try:
        metadata, records = load_campaign(args.campaign)
        report = report_for(metadata, records)
        output = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output:
            output_path = args.output.resolve()
            protected_paths = {args.campaign.resolve()}
            protected_paths.update(
                (args.campaign.resolve().parent / row["manifest"]).resolve()
                for row in records
            )
            if output_path in protected_paths:
                fail("split report must not overwrite the campaign or a source corpus")
            args.output.write_text(output, encoding="utf-8")
    except (OSError, UnicodeError, ObservationError) as exc:
        print(f"invalid population calibration campaign: {exc}", file=sys.stderr)
        return 2
    print(output, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
