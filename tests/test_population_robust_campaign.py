#!/usr/bin/env python3
"""Exercise the bounded finite-model EV campaign adapter and C evaluator."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "research/population_calibration/robust_campaign.py"
HASH_A = "sha256:" + "1" * 64
HASH_B = "sha256:" + "2" * 64
HASH_C = "sha256:" + "3" * 64


def campaign() -> dict:
    return {
        "schema": "pe-population-robust-campaign/v1",
        "campaign_id": "finite-model-oracle",
        "context_sha256": HASH_A,
        "legal_actions_sha256": HASH_B,
        "uncertainty_multiplier": 1.0,
        "actions": ["action_0", "action_1"],
        "scenarios": [
            {"model_sha256": HASH_C, "weight": 0.8,
             "action_ev": {"action_0": 2.0, "action_1": 1.25},
             "standard_errors": {"action_0": 0.1, "action_1": 0.2}},
            {"model_sha256": "sha256:" + "4" * 64, "weight": 0.2,
             "action_ev": {"action_0": 0.5, "action_1": 1.75},
             "standard_errors": {"action_0": 0.2, "action_1": 0.1}},
        ],
    }


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_population_robust_campaign.py ROBUST_EVALUATOR")
    evaluator = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="pe-population-robust-test-") as temp:
        root = Path(temp)
        manifest_path = root / "campaign.json"
        report_path = root / "report.json"
        manifest = campaign()
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        completed = subprocess.run(
            [sys.executable, str(RUNNER), str(manifest_path), "--evaluator",
             str(evaluator), "--output", str(report_path)],
            capture_output=True, text=True, timeout=30, check=False)
        if completed.returncode != 0:
            raise AssertionError(f"robust campaign failed: {completed.stderr}{completed.stdout}")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report["schema"] != "pe-population-robust-campaign-report/v1":
            raise AssertionError("unexpected report schema")
        if report["robust_action"] != {"index": 1, "id": "action_1"}:
            raise AssertionError("finite-set maximin choice was not action_1")
        rows = {row["id"]: row for row in report["actions"]}
        expected = {
            "action_0": (1.7, 0.3),
            "action_1": (1.35, 1.05),
        }
        for action_id, (nominal, lower) in expected.items():
            if abs(rows[action_id]["nominal_ev"] - nominal) > 1e-12:
                raise AssertionError(f"wrong nominal EV for {action_id}")
            if abs(rows[action_id]["worst_case_lower_ev"] - lower) > 1e-12:
                raise AssertionError(f"wrong finite-set lower EV for {action_id}")
        if report["scope"]["universal_population_robustness"]:
            raise AssertionError("finite model set must not claim universal robustness")
        if report["scope"]["hashes_are_source_attestations"]:
            raise AssertionError("reference hashes must not claim source authentication")
        if len(report["scenarios"]) != 2:
            raise AssertionError("report is missing scenario provenance")
        if not report["scenarios"][0]["scenario_sha256"].startswith("sha256:"):
            raise AssertionError("report is missing the canonical scenario digest")

        without_errors = campaign()
        without_errors["scenarios"][1].pop("standard_errors")
        manifest_path.write_text(json.dumps(without_errors), encoding="utf-8")
        point_report_path = root / "point-report.json"
        point_result = subprocess.run(
            [sys.executable, str(RUNNER), str(manifest_path), "--evaluator",
             str(evaluator), "--output", str(point_report_path)],
            capture_output=True, text=True, timeout=30, check=False)
        if point_result.returncode != 0:
            raise AssertionError(f"point-estimate campaign failed: {point_result.stderr}")
        point_report = json.loads(point_report_path.read_text(encoding="utf-8"))
        point_rows = {row["id"]: row for row in point_report["actions"]}
        if abs(point_rows["action_0"]["worst_case_lower_ev"] - 0.5) > 1e-12:
            raise AssertionError("missing standard errors must leave point EV unadjusted")
        if point_report["scenarios"][1]["has_standard_errors"]:
            raise AssertionError("report must expose a scenario with missing standard errors")

        invalid = campaign()
        invalid["scenarios"][0]["action_ev"].pop("action_1")
        manifest_path.write_text(json.dumps(invalid), encoding="utf-8")
        rejected = subprocess.run(
            [sys.executable, str(RUNNER), str(manifest_path), "--evaluator",
             str(evaluator)], capture_output=True, text=True, timeout=30, check=False)
        if rejected.returncode == 0 or "exactly the declared legal actions" not in rejected.stderr:
            raise AssertionError("campaign with incomplete legal-action EVs was not rejected")
    print("test_population_robust_campaign: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
