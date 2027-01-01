#!/usr/bin/env python3
"""Exercise the synthetic held-out calibration adapter and C scoring CLI."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "research/population_calibration/synthetic_observations_v1.json"
EVALUATOR = ROOT / "research/population_calibration/evaluate_campaign.py"
EVALUATOR_TIMEOUT_SECONDS = 60


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_population_calibration_evaluation.py CALIBRATOR")
    calibrator = Path(sys.argv[1]).resolve()
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="pe-population-evaluation-test-") as temp:
        root = Path(temp)
        windows = [
            ("train", "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"),
            ("validation-match", "2026-01-03T00:00:00Z", "2026-01-04T00:00:00Z"),
            ("validation-shift", "2026-01-03T00:00:00Z", "2026-01-04T00:00:00Z"),
            ("validation-incompatible-actions", "2026-01-03T00:00:00Z",
             "2026-01-04T00:00:00Z"),
        ]
        manifests = {}
        for dataset_id, start, end in windows:
            dataset = json.loads(json.dumps(fixture))
            dataset["dataset_id"] = dataset_id
            dataset["sampling_window"] = {"start_utc": start, "end_utc": end}
            if dataset_id == "validation-shift":
                dataset.pop("non_identifiability_witness", None)
                for observation in dataset["observations"]:
                    if observation["context"]["variant"] == "plo4":
                        observation["observed_counts"] = {
                            "fold": 0, "call": 0, "raise_to_5.5bb": 950,
                        }
            if dataset_id == "validation-incompatible-actions":
                for observation in dataset["observations"]:
                    if observation["context"]["variant"] == "plo4":
                        for action in observation["legal_actions"]:
                            if action["id"] == "raise_to_5.5bb":
                                action["size_bb"] += 1.0
            filename = f"{dataset_id}.json"
            (root / filename).write_text(
                json.dumps(dataset, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            manifests[dataset_id] = {
                "manifest": filename,
                "group_id": dataset_id,
                "start_utc": start,
                "end_utc": end,
            }

        def run_campaign(campaign_id: str, validation_id: str) -> dict:
            campaign = {
                "schema": "pe-population-calibration-campaign/v1",
                "campaign_id": campaign_id,
                "split_method": "chronological",
                "holdout_fraction": 0.5,
                "seed": 7,
                "datasets": [manifests["train"], manifests[validation_id]],
            }
            campaign_path = root / f"{campaign_id}.json"
            report_path = root / f"{campaign_id}-report.json"
            campaign_path.write_text(json.dumps(campaign), encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, str(EVALUATOR), str(campaign_path),
                 "--calibrator", str(calibrator), "--output", str(report_path)],
                capture_output=True, text=True,
                timeout=EVALUATOR_TIMEOUT_SECONDS, check=False)
            if completed.returncode != 0:
                raise AssertionError(f"campaign evaluation failed: {completed.stderr}{completed.stdout}")
            return json.loads(report_path.read_text(encoding="utf-8"))

        matched = run_campaign("synthetic-heldout-match", "validation-match")
        shifted = run_campaign("synthetic-heldout-shift", "validation-shift")
        for report in (matched, shifted):
            if report["schema"] != "pe-population-calibration-evaluation/v1":
                raise AssertionError("unexpected report schema")
            if report["matched_contexts"] != 2 or report["unmatched_validation_contexts"] != 0:
                raise AssertionError("synthetic exact-context holdout was not fully matched")
            if report["summary"]["validation_observed"] <= 0:
                raise AssertionError("held-out action outcomes were not scored")
            if report["claims"]["hand_conditional_policy_identified"]:
                raise AssertionError("aggregate counts must not claim hand-conditional identification")
            if report["claims"]["ev_benefit_demonstrated"]:
                raise AssertionError("predictive calibration does not demonstrate EV benefit")
            if len(report["sources"]) != 2 or not report["split"]["chronological_order"]:
                raise AssertionError("report is missing deterministic split provenance")

        def plo4(report: dict) -> dict:
            return next(row for row in report["contexts"] if row["variant"] == "plo4")

        if not plo4(matched)["brier_score"] < plo4(matched)["uniform_brier_score"]:
            raise AssertionError("matched synthetic data should beat the uniform prediction baseline")
        if not plo4(shifted)["brier_score"] > plo4(shifted)["uniform_brier_score"]:
            raise AssertionError("shifted synthetic data should expose negative transfer")

        incompatible_campaign = {
            "schema": "pe-population-calibration-campaign/v1",
            "campaign_id": "synthetic-incompatible-actions",
            "split_method": "chronological",
            "holdout_fraction": 0.5,
            "seed": 7,
            "datasets": [manifests["train"],
                         manifests["validation-incompatible-actions"]],
        }
        incompatible_path = root / "synthetic-incompatible-actions.json"
        incompatible_path.write_text(json.dumps(incompatible_campaign),
                                     encoding="utf-8")
        rejected = subprocess.run(
            [sys.executable, str(EVALUATOR), str(incompatible_path),
             "--calibrator", str(calibrator)],
            capture_output=True, text=True,
            timeout=EVALUATOR_TIMEOUT_SECONDS, check=False)
        if (rejected.returncode == 0 or
                "inconsistent variant or legal action definitions" not in
                rejected.stderr):
            raise AssertionError("same action IDs with different sizing were not rejected")
    print("test_population_calibration_evaluation: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
