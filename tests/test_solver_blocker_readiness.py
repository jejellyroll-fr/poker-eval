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
    checked_in = json.loads((ROOT / "research/strategy_generalization/results/solver-blocker-readiness-plo4-v1.json").read_text())
    assert report == checked_in
    assert report["status"] == "PARTIAL"
    assert report["emitted_numerical_evidence"] is False
    assert "per-combo conditional action EV rows for source profiles" in report["available_artifact_capabilities"]
    assert "per-combo source policy probabilities" in report["available_artifact_capabilities"]
    assert report["complete_transferred_policy_persisted"] is False
    assert report["emitted_numerical_evidence"] is False
    coverage = report["source_profile_row_coverage"]
    assert coverage["profile_count"] == 2
    assert coverage["acting_seats"] == [0, 1]
    assert coverage["combo_row_count"] > 0
    assert coverage["includes_per_combo_reference_policy"] is True
    assert any("held-out" in item for item in report["blockers"])
    assert any("compatible opponent ranges" in item for item in report["required_unblockers"])


def test_incomplete_solver_rows_fail_closed():
    report = readiness.assess({"profiles": [{"nodes": [{"rows": []}]}]}, {})
    assert report["status"] == "INVALID"
    assert any("no combo rows" in item for item in report["invalid_evidence"])


def test_empty_profiles_and_empty_nodes_are_invalid_instead_of_vacuously_supported():
    assert readiness.assess({"profiles": []}, {})["status"] == "INVALID"
    empty_node = readiness.assess({"profiles": [{"profile_id": "empty", "nodes": []}]}, {})
    assert empty_node["status"] == "INVALID"
    assert empty_node["available_artifact_capabilities"] == []


def test_malformed_probability_and_conditional_ev_vectors_are_invalid():
    rows = {"profiles": [{"profile_id": "bad", "nodes": [{
        "node": 0, "player": 0, "action_ids": ["check", "bet"], "rows": [{
            "hand": "AsAhKsKh", "reach_weight": 1.0,
            "conditional_action_ev": [0.0],
            "action_probabilities": [0.5, 0.6],
        }],
    }]}]}
    report = readiness.assess(rows, {})
    assert report["status"] == "INVALID"
    assert any("conditional EVs" in item for item in report["invalid_evidence"])
    assert any("action probabilities" in item for item in report["invalid_evidence"])


def test_partial_or_empty_persisted_policy_does_not_count_as_complete():
    rows = json.loads((ROOT / "research/strategy_generalization/results/solver-profile-rows-plo4-v4.json").read_text())
    report = readiness.assess(rows, {"experiments": [{"transferred_policy_by_node": {}}]})
    assert report["status"] == "INVALID"
    assert report["complete_transferred_policy_persisted"] is False
    assert any("incomplete persisted policy" in item for item in report["invalid_evidence"])
