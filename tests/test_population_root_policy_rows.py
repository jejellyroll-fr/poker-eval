#!/usr/bin/env python3
"""Exercise the bounded hand-conditional root-impact adapter."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research.population_calibration.root_policy_rows import CampaignError, run_campaign


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_population_root_policy_rows.py EVALUATOR")
    evaluator = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="pe-population-root-rows-test-") as temporary:
        root = Path(temporary)
        source_roles = ["decision_context", "population_observations", "baseline_policy",
                        "candidate_policy", "range_reach", "conditional_ev"]
        sources = []
        for index, role in enumerate(source_roles):
            path = root / f"{role}.json"
            path.write_text(json.dumps({"role": role}), encoding="utf-8")
            sources.append({"id": f"source-{index}", "role": role,
                            "path": path.name, "sha256": sha256(path.read_bytes())})
        source_ids = [item["id"] for item in sources]
        campaign = {
            "schema": "pe-population-root-impact-rows/v1",
            "campaign_id": "row-paired-impact-fixture",
            "context_sha256": "sha256:" + "1" * 64,
            "legal_actions_sha256": "sha256:" + "2" * 64,
            "uncertainty_multiplier": 1.0,
            "actions": ["check", "bet"],
            "sources": sources,
            "scenarios": [
                {"model_sha256": "sha256:" + "3" * 64, "weight": 0.75,
                 "model_split": "in_domain", "opportunity_mass": 10.0,
                 "rows": [{"row_id": "hand-a", "range_weight": 1.0,
                           "baseline_root_reach": 1.0, "candidate_root_reach": 1.0,
                           "baseline_policy": {"check": 1.0, "bet": 0.0},
                           "candidate_policy": {"check": 0.0, "bet": 1.0},
                           "action_ev": {"check": 0.0, "bet": 2.0},
                           "standard_errors": {"check": 0.0, "bet": 0.1},
                           "source_ids": source_ids}]},
                {"model_sha256": "sha256:" + "4" * 64, "weight": 0.25,
                 "model_split": "misspecified", "opportunity_mass": 10.0,
                 "rows": [{"row_id": "hand-a", "range_weight": 1.0,
                           "baseline_root_reach": 1.0, "candidate_root_reach": 1.0,
                           "baseline_policy": {"check": 1.0, "bet": 0.0},
                           "candidate_policy": {"check": 0.0, "bet": 1.0},
                           "action_ev": {"check": 0.0, "bet": -4.0},
                           "source_ids": source_ids}]},
            ],
        }
        path = root / "campaign.json"
        path.write_text(json.dumps(campaign), encoding="utf-8")
        report = run_campaign(path, evaluator)
        assert report["schema"] == "pe-population-root-impact-rows-result/v1"
        assert report["campaign_id"] == campaign["campaign_id"]
        assert report["row_count"] == 2
        assert abs(report["baseline_nominal_root_ev"]) < 1e-12
        assert abs(report["candidate_nominal_root_ev"] - 5.0) < 1e-12
        assert abs(report["nominal_delta_root_ev"] - 5.0) < 1e-12
        assert abs(report["worst_case_delta_root_ev"] + 40.0) < 1e-12
        assert report["validation"]["model_splits"]["in_domain"][
            "worst_case_paired_delta_root_ev"] == 20.0
        negative = report["validation"]["model_splits"]["misspecified"]
        assert negative["negative_scenario_count"] == 1
        assert negative["worst_case_paired_delta_root_ev"] == -40.0

        invalid = json.loads(path.read_text(encoding="utf-8"))
        invalid["scenarios"][1]["rows"][0]["row_id"] = "different-hand"
        invalid_path = root / "invalid-row-ids.json"
        invalid_path.write_text(json.dumps(invalid), encoding="utf-8")
        try:
            run_campaign(invalid_path, evaluator)
        except CampaignError as error:
            assert "identical ordered row IDs" in str(error)
        else:
            raise AssertionError("the adapter must reject mismatched row identities")

        evidence = root / sources[0]["path"]
        evidence.write_bytes(b"mutated evidence")
        try:
            run_campaign(path, evaluator)
        except CampaignError as error:
            assert "source digest mismatch" in str(error)
        else:
            raise AssertionError("the adapter must reject mutated source evidence")
    print("test_population_root_policy_rows: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
