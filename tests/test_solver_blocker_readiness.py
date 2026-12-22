from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import solver_blocker_readiness as readiness


def test_checked_in_solver_rows_are_not_mislabeled_as_blocker_ablation():
    rows = json.loads((ROOT / "research/strategy_generalization/results/solver-profile-rows-plo4-v4.json").read_text())
    transfer = json.loads((ROOT / "research/strategy_generalization/results/solver-complete-policy-transfer-plo4-v1.json").read_text())
    report = readiness.assess(rows, transfer)
    assert report["status"] == "UNSUPPORTED"
    assert report["emitted_numerical_evidence"] is False
    assert "per-combo conditional action EV rows for source profiles" in report["available_artifact_capabilities"]
    assert "per-combo source policy probabilities" in report["available_artifact_capabilities"]
    assert report["complete_transferred_policy_persisted"] is False
    coverage = report["source_profile_row_coverage"]
    assert coverage["profile_count"] == 2
    assert coverage["acting_seats"] == [0, 1]
    assert coverage["combo_row_count"] > 0
    assert coverage["includes_per_combo_reference_policy"] is True
    assert any("held-out" in item for item in report["blockers"])
    assert any("compatible opponent ranges" in item for item in report["required_unblockers"])


def test_incomplete_solver_rows_fail_closed():
    report = readiness.assess({"profiles": [{"nodes": [{"rows": []}]}]}, {})
    assert report["status"] == "UNSUPPORTED"
    assert "profile-row artifact is missing complete decision rows" in report["blockers"]
