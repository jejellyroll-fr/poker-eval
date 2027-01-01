#!/usr/bin/env python3
"""Build deterministic, grouped strategy-analysis splits.

This research adapter keeps board isomorphs, tree/range families and solver
trajectories together. It does not evaluate strategies or provide solver
certificates; those remain the responsibility of independent evaluators.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

SCHEMA = "pe-strategy-generalization-campaign/v1"
REPORT_SCHEMA = "pe-strategy-generalization-split-report/v1"
MAX_CASES = 100_000
GROUP_FIELDS = ("game_context_sha256", "rows_sha256", "tree_family",
                "board_isomorphism_class", "range_family", "trajectory_id")


class CampaignError(ValueError):
    """Invalid or leaky strategy-analysis campaign."""


def _object(value: Any, keys: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CampaignError(f"{label} must be an object")
    missing, extra = keys - set(value), set(value) - keys
    if missing:
        raise CampaignError(f"{label} is missing keys: {', '.join(sorted(missing))}")
    if extra:
        raise CampaignError(f"{label} has unsupported keys: {', '.join(sorted(extra))}")
    return value


def _string(value: Any, label: str, max_bytes: int = 256) -> str:
    if (not isinstance(value, str) or not value.strip() or
            len(value.encode("utf-8")) > max_bytes or
            any(ord(char) < 0x20 for char in value)):
        raise CampaignError(f"{label} must be a non-empty bounded string")
    return value


def _sha256(value: Any, label: str) -> str:
    value = _string(value, label, 64)
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise CampaignError(f"{label} must be a lowercase SHA-256 digest")
    return value


def load_campaign(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    try:
        raw_campaign = path.read_bytes()
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise CampaignError(f"cannot read campaign manifest: {error}") from error
    return parse_campaign(raw_campaign)


def parse_campaign(raw_campaign: bytes) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    try:
        campaign = json.loads(raw_campaign.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise CampaignError(f"cannot read campaign manifest: {error}") from error
    _object(campaign, {"schema", "campaign_id", "seed", "holdout_fraction", "cases"},
            "campaign")
    if campaign["schema"] != SCHEMA:
        raise CampaignError(f"schema must be {SCHEMA}")
    campaign_id = _string(campaign["campaign_id"], "campaign_id")
    seed = campaign["seed"]
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 0xFFFFFFFFFFFFFFFF:
        raise CampaignError("seed must be an unsigned 64-bit integer")
    fraction = campaign["holdout_fraction"]
    if (isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or
            not math.isfinite(fraction) or not 0.0 < fraction < 1.0):
        raise CampaignError("holdout_fraction must be finite and in (0, 1)")
    cases = campaign["cases"]
    if not isinstance(cases, list) or not 4 <= len(cases) <= MAX_CASES:
        raise CampaignError("cases must contain between 4 and 100000 entries")

    metadata = {"campaign_id": campaign_id, "campaign_sha256": hashlib.sha256(raw_campaign).hexdigest(),
                "seed": seed, "holdout_fraction": float(fraction)}
    records: list[dict[str, Any]] = []
    ids: set[str] = set()
    contexts: dict[str, str] = {}
    for index, raw in enumerate(cases):
        case = _object(raw, {"case_id", "game_context_sha256", "rows_sha256", *GROUP_FIELDS},
                       f"cases[{index}]")
        record = {
            "case_id": _string(case["case_id"], f"cases[{index}].case_id"),
            "game_context_sha256": _sha256(case["game_context_sha256"],
                                            f"cases[{index}].game_context_sha256"),
            "rows_sha256": _sha256(case["rows_sha256"], f"cases[{index}].rows_sha256"),
            **{field: _string(case[field], f"cases[{index}].{field}")
               for field in GROUP_FIELDS},
        }
        if record["case_id"] in ids:
            raise CampaignError("case_id values must be unique")
        ids.add(record["case_id"])
        previous = contexts.get(record["game_context_sha256"])
        if previous is not None and previous != record["board_isomorphism_class"]:
            raise CampaignError("the same exact game context cannot map to different board classes")
        contexts[record["game_context_sha256"]] = record["board_isomorphism_class"]
        records.append(record)
    if len({tuple(row[field] for field in GROUP_FIELDS) for row in records}) < 2:
        raise CampaignError("grouped split requires at least two distinct groups")
    return metadata, records


def _group_key(record: dict[str, Any]) -> tuple[str, ...]:
    return tuple(record[field] for field in GROUP_FIELDS)


def _semantic_groups(records: list[dict[str, Any]]) -> dict[str, str]:
    """Union rows sharing any protected family identifier."""
    parent = list(range(len(records)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    seen: dict[tuple[str, str], int] = {}
    for index, record in enumerate(records):
        for field in GROUP_FIELDS:
            key = (field, record[field])
            previous = seen.setdefault(key, index)
            left, right = find(index), find(previous)
            if left != right:
                parent[max(left, right)] = min(left, right)

    members: dict[int, list[str]] = {}
    for index, record in enumerate(records):
        members.setdefault(find(index), []).append(record["case_id"])
    ids = {root: hashlib.sha256("\0".join(sorted(case_ids)).encode()).hexdigest()
           for root, case_ids in members.items()}
    return {record["case_id"]: ids[find(index)]
            for index, record in enumerate(records)}


def split_campaign(metadata: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any]:
    """Assign complete semantic groups to train, validation and final test."""
    group_for_case = _semantic_groups(records)
    members: dict[str, list[str]] = {}
    for row in records:
        members.setdefault(group_for_case[row["case_id"]], []).append(row["case_id"])
    groups = sorted(members, key=lambda group: (
        hashlib.sha256(f"{metadata['seed']}\0{group}".encode()).digest(), group
    ))
    if len(groups) < 3:
        raise CampaignError("at least three distinct groups are required for train/validation/test")
    holdout_count = min(
        len(groups) - 1,
        max(2, math.floor(len(groups) * metadata["holdout_fraction"] + 0.5)),
    )
    test_count = max(1, holdout_count // 2)
    validation_count = holdout_count - test_count
    if validation_count == 0:
        validation_count, test_count = 1, 1
    train_groups = groups[:-holdout_count]
    validation_groups = groups[-holdout_count:-test_count]
    test_groups = groups[-test_count:]
    assignments = {**{group: "train" for group in train_groups},
                   **{group: "validation" for group in validation_groups},
                   **{group: "test" for group in test_groups}}
    partitions: dict[str, list[dict[str, Any]]] = {name: [] for name in
                                                    ("train", "validation", "test")}
    for row in records:
        output = dict(row)
        output["group_id"] = group_for_case[row["case_id"]]
        output["split"] = assignments[group_for_case[row["case_id"]]]
        partitions[output["split"]].append(output)
    group_sets = {name: {row["group_id"] for row in rows}
                  for name, rows in partitions.items()}
    context_sets = {name: {row["game_context_sha256"] for row in rows}
                    for name, rows in partitions.items()}
    group_overlap = sorted((group_sets["train"] & group_sets["validation"]) |
                           (group_sets["train"] & group_sets["test"]) |
                           (group_sets["validation"] & group_sets["test"]))
    context_overlap = sorted((context_sets["train"] & context_sets["validation"]) |
                             (context_sets["train"] & context_sets["test"]) |
                             (context_sets["validation"] & context_sets["test"]))
    if group_overlap or context_overlap:
        raise CampaignError("split leaked a semantic group or exact game context")
    return {
        "schema": REPORT_SCHEMA,
        **metadata,
        "grouping_fields": list(GROUP_FIELDS),
        "train": sorted(partitions["train"], key=lambda row: row["case_id"]),
        "validation": sorted(partitions["validation"], key=lambda row: row["case_id"]),
        "test": sorted(partitions["test"], key=lambda row: row["case_id"]),
        "group_overlap": group_overlap,
        "exact_context_overlap": context_overlap,
        "claims": {
            "shared_context_board_isomorphism_tree_range_and_trajectory_ids_union_groups": True,
            "final_test_used_for_candidate_generation": False,
            "strategy_quality_evaluated": False,
            "model_numerical_claims_trusted": False,
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        metadata, records = load_campaign(args.campaign)
        report = split_campaign(metadata, records)
        encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output:
            output = args.output.resolve()
            if output == args.campaign.resolve():
                raise CampaignError("output must not overwrite the source campaign")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except CampaignError as error:
        print(f"strategy-generalization: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
