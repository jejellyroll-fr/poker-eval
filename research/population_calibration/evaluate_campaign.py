#!/usr/bin/env python3
"""Evaluate aggregate action-frequency calibration on a held-out #460 split.

This offline adapter validates source manifests and split assignments, merges
action counts by exact context identity, and delegates calibration and
predictive scoring to the C solver-domain API through pe-population-calibrate.
It does not estimate hand-conditional policies or poker EV.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess  # nosec B404 -- invokes the validated local C adapter without a shell.
import sys
import tempfile
from typing import Any

from split_observations import ObservationError, load_campaign, partition, report_for
from validate_observations import validate_dataset


MAX_EXACT_COUNT = 2**53 - 1
MAX_CAMPAIGN_DATASETS = 1000
MAX_CAMPAIGN_CONTEXTS = 10000
MAX_ACTION_ROWS = 100000
TOLERANCE = 1e-14
CALIBRATOR_EXECUTABLE = (
    "pe-population-calibrate.exe" if os.name == "nt"
    else "pe-population-calibrate"
)


def fail(message: str) -> None:
    raise ObservationError(message)


def add_counts(total: int, value: int, label: str) -> int:
    result = total + value
    if result > MAX_EXACT_COUNT:
        fail(f"{label} exceeds the exactly representable count limit")
    return result


def aggregate_records(campaign_path: Path, records: list[dict[str, Any]],
                      max_contexts: int) -> tuple[dict[str, dict[str, Any]], float, float]:
    contexts: dict[str, dict[str, Any]] = {}
    prior: float | None = None
    confidence: float | None = None
    for record in records:
        manifest_path = (campaign_path.parent / record["manifest"]).resolve()
        try:
            raw = manifest_path.read_bytes()
            dataset = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            fail(f"cannot reload validated corpus {record['manifest']}: {exc}")
        digest = hashlib.sha256(raw).hexdigest()
        if digest != record["sha256"]:
            fail(f"source manifest changed after split validation: {record['manifest']}")
        validated = validate_dataset(dataset)
        if validated["dataset_id"] != record["dataset_id"]:
            fail(f"dataset identity changed after split validation: {record['manifest']}")

        uncertainty = dataset["uncertainty"]
        current_prior = float(uncertainty["prior_per_action"])
        current_confidence = float(uncertainty["confidence_level"])
        if prior is None:
            prior, confidence = current_prior, current_confidence
        elif (abs(current_prior - prior) > TOLERANCE or
              abs(current_confidence - confidence) > TOLERANCE):
            fail("all corpora in a held-out campaign must use the same prior and confidence level")

        for observation in dataset["observations"]:
            context_hash = observation["context_sha256"]
            actions = sorted(observation["legal_actions"], key=lambda action: action["id"])
            action_ids = [action["id"] for action in actions]
            if any("|" in action_id or "\t" in action_id for action_id in action_ids):
                fail("legal action identifiers cannot contain TSV delimiters")
            item = contexts.get(context_hash)
            if item is None:
                if len(contexts) >= max_contexts:
                    fail(f"campaign exceeds the context limit ({max_contexts})")
                item = {
                    "variant": observation["context"]["variant"],
                    "actions": action_ids,
                    "legal_actions": actions,
                    "train_present": False,
                    "train_opportunities": 0,
                    "train_counts": {action_id: 0 for action_id in action_ids},
                    "validation_present": False,
                    "validation_opportunities": 0,
                    "validation_counts": {action_id: 0 for action_id in action_ids},
                }
                contexts[context_hash] = item
            elif (item["variant"] != observation["context"]["variant"] or
                  item["actions"] != action_ids or
                  item["legal_actions"] != actions):
                fail(f"context {context_hash} has inconsistent variant or legal action definitions")

            is_train = record["split"] == "train"
            opp_key = "train_opportunities" if is_train else "validation_opportunities"
            counts_key = "train_counts" if is_train else "validation_counts"
            present_key = "train_present" if is_train else "validation_present"
            item[present_key] = True
            item[opp_key] = add_counts(
                item[opp_key], int(observation["opportunities"]), f"{context_hash} opportunities")
            for action_id in action_ids:
                item[counts_key][action_id] = add_counts(
                    item[counts_key][action_id],
                    int(observation["observed_counts"][action_id]),
                    f"{context_hash} action count")

    if prior is None or confidence is None:
        fail("campaign has no source observations")
    return contexts, prior, confidence


def write_evaluation_input(path: Path, campaign_id: str, split_method: str,
                           seed: int, holdout_fraction: float, prior: float,
                           confidence: float, train_contexts: int,
                           validation_contexts: int,
                           rows: dict[str, dict[str, Any]],
                           matched: set[str]) -> int:
    matched_rows = sorted(matched)
    if len(matched_rows) == 0:
        fail("no contexts were materialized for evaluation")
    if len(matched_rows) > MAX_CAMPAIGN_CONTEXTS:
        fail(f"campaign exceeds the context limit ({MAX_CAMPAIGN_CONTEXTS})")
    action_rows = sum(len(rows[key]["actions"]) for key in matched_rows)
    if action_rows > MAX_ACTION_ROWS:
        fail(f"campaign exceeds the action-row limit ({MAX_ACTION_ROWS})")
    with path.open("w", encoding="utf-8", newline="\n") as output:
        output.write("pe-population-evaluation-input/v1\n")
        output.write(f"campaign_id\t{campaign_id}\n")
        output.write(f"split_method\t{split_method}\n")
        output.write(f"seed\t{seed}\n")
        output.write(f"holdout_fraction\t{holdout_fraction:.17g}\n")
        output.write(f"prior_per_action\t{prior:.17g}\n")
        output.write(f"confidence_level\t{confidence:.17g}\n")
        output.write(f"train_contexts\t{train_contexts}\n")
        output.write(f"validation_contexts\t{validation_contexts}\n")
        output.write(f"matched_contexts\t{len(matched_rows)}\n")
        for context_hash in matched_rows:
            row = rows[context_hash]
            actions = row["actions"]
            output.write("\t".join((
                "row", context_hash, row["variant"], str(len(actions)),
                "|".join(actions), str(row["train_opportunities"]),
                "|".join(str(row["train_counts"][action]) for action in actions),
                str(row["validation_opportunities"]),
                "|".join(str(row["validation_counts"][action]) for action in actions),
            )) + "\n")
    return len(matched)


def evaluate(campaign_path: Path, calibrator: Path, max_contexts: int,
             max_datasets: int) -> dict[str, Any]:
    try:
        raw_campaign = json.loads(campaign_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        fail(f"cannot read campaign manifest: {exc}")
    declared_datasets = raw_campaign.get("datasets") if isinstance(raw_campaign, dict) else None
    if isinstance(declared_datasets, list) and len(declared_datasets) > max_datasets:
        fail(f"campaign exceeds the dataset limit ({max_datasets})")
    metadata, records = load_campaign(campaign_path)
    if len(records) > max_datasets:
        fail(f"campaign exceeds the dataset limit ({max_datasets})")
    train_records, _ = partition(
        records, metadata["split_method"], metadata["holdout_fraction"], metadata["seed"])
    split = report_for(metadata, records)
    train_ids = {row["dataset_id"] for row in train_records}
    annotated_records = [
        {**row, "split": "train" if row["dataset_id"] in train_ids else "validation"}
        for row in records
    ]
    aggregated, prior, confidence = aggregate_records(
        campaign_path, annotated_records, max_contexts)
    train_contexts = {key for key, row in aggregated.items()
                      if row["train_present"]}
    validation_contexts = {key for key, row in aggregated.items()
                           if row["validation_present"]}
    matched = train_contexts & validation_contexts
    unmatched_validation = validation_contexts - train_contexts
    unmatched_train = train_contexts - validation_contexts
    if not matched:
        fail("no exact context is present in both training and validation corpora")

    with tempfile.TemporaryDirectory(prefix="pe-population-eval-") as temp_dir:
        input_path = Path(temp_dir) / "evaluation.tsv"
        report_path = Path(temp_dir) / "evaluation.json"
        matched_count = write_evaluation_input(
            input_path, metadata["campaign_id"], metadata["split_method"],
            metadata["seed"], metadata["holdout_fraction"], prior, confidence,
            len(train_contexts), len(validation_contexts), aggregated, matched)
        child_env = os.environ.copy()
        child_env["PATH"] = os.pathsep.join(filter(None, (
            str(calibrator.parent), child_env.get("PATH", ""))))
        try:
            with report_path.open("w", encoding="utf-8") as report_file:
                if os.name == "nt":
                    completed = subprocess.run(
                        ["pe-population-calibrate.exe", "--evaluate",
                         str(input_path)],
                        cwd=calibrator.parent, env=child_env,
                        stdout=report_file, stderr=subprocess.PIPE, text=True,
                        check=False)  # nosec B603 -- local executable is validated above; no shell.
                else:
                    completed = subprocess.run(
                        ["pe-population-calibrate", "--evaluate",
                         str(input_path)],
                        cwd=calibrator.parent, env=child_env,
                        stdout=report_file, stderr=subprocess.PIPE, text=True,
                        check=False)  # nosec B603 -- local executable is validated above; no shell.
        except OSError as exc:
            fail(f"cannot run population calibration evaluator {calibrator}: {exc}")
        if completed.returncode != 0:
            fail(f"population calibration evaluator failed: {completed.stderr.strip()}")
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            fail(f"population calibration evaluator returned invalid JSON: {exc}")

    if (report.get("schema") != "pe-population-calibration-evaluation/v1" or
            report.get("campaign_id") != metadata["campaign_id"] or
            report.get("matched_contexts") != matched_count):
        fail("population calibration evaluator output did not match the campaign input")
    report.update({
        "split": split,
        "unmatched_train_contexts": len(unmatched_train),
        "unmatched_validation_contexts": len(unmatched_validation),
        "unmatched_validation_opportunities": sum(
            aggregated[key]["validation_opportunities"] for key in unmatched_validation),
        "unmatched_validation_observed": sum(
            sum(aggregated[key]["validation_counts"].values())
            for key in unmatched_validation),
        "sources": [
            {key: row[key] for key in (
                "dataset_id", "manifest", "manifest_sha256", "group_id", "start_utc", "end_utc")}
            | {"split": "train" if row["dataset_id"] in train_ids else "validation"}
            for row in split["train"] + split["validation"]
        ],
        "evaluation_scope": {
            "observations": "aggregate action counts",
            "held_out_scores_use_observed_outcomes_only": True,
            "missing_outcomes_imputed": False,
            "private_cards_inferred": False,
            "population_ev_or_strategy_benefit_measured": False,
            "score_uncertainty": "not_estimated; per-session outcome clusters are not retained",
        },
    })
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, help="versioned population campaign manifest")
    parser.add_argument("--calibrator", required=True, type=Path,
                        help="built pe-population-calibrate executable")
    parser.add_argument("--max-contexts", type=int, default=MAX_CAMPAIGN_CONTEXTS)
    parser.add_argument("--max-datasets", type=int, default=MAX_CAMPAIGN_DATASETS)
    parser.add_argument("--output", type=Path, help="write the evaluation report here")
    args = parser.parse_args(argv)
    try:
        calibrator = args.calibrator.resolve(strict=True)
    except OSError:
        calibrator = None
    if (calibrator is None or calibrator.name != CALIBRATOR_EXECUTABLE or
            not calibrator.is_file() or not os.access(calibrator, os.X_OK) or
            args.max_contexts < 1 or args.max_contexts > MAX_CAMPAIGN_CONTEXTS):
        print("invalid calibrator path or context limit", file=sys.stderr)
        return 2
    if args.max_datasets < 2 or args.max_datasets > MAX_CAMPAIGN_DATASETS:
        print("max-datasets must be between 2 and 1000", file=sys.stderr)
        return 2
    try:
        report = evaluate(args.campaign.resolve(), calibrator,
                          args.max_contexts, args.max_datasets)
        rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output:
            output_path = args.output.resolve()
            protected = {args.campaign.resolve()}
            split_meta, source_rows = load_campaign(args.campaign.resolve())
            del split_meta
            protected.update((args.campaign.resolve().parent / row["manifest"]).resolve()
                             for row in source_rows)
            if output_path in protected:
                fail("evaluation output must not overwrite the campaign or a source corpus")
            output_path.write_text(rendered, encoding="utf-8")
    except (OSError, UnicodeError, ObservationError) as exc:
        print(f"population calibration evaluation failed: {exc}", file=sys.stderr)
        return 2
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
