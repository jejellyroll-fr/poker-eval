from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from opponent_robustness import (
    build_finite_model_set,
    evaluate_finite_opponent_set,
    load_fixture,
)


def test_finite_model_set_preserves_context_and_builds_stress_policies():
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(ROOT)
    models, aggregate = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    assert len(models) == 7
    assert aggregate["node"] == 30
    assert aggregate["weighted_action_mass_before"] == pytest.approx(
        aggregate["weighted_action_mass_after"], abs=1e-14
    )
    baseline = next(row for row in target["decisions"] if row["node"] == 30)
    shifted = next(row for row in models["same_aggregate_different_combo_seat0"]["decisions"]
                   if row["node"] == 30)
    assert any(baseline["probabilities"][action] != shifted["probabilities"][action]
               for action in range(len(baseline["action_ids"])))
    assert manifest["tree_hash"] == target["tree_hash"]


def test_root_ev_robustness_is_exact_and_finite_set_scoped():
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(ROOT)
    models, _ = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    report = evaluate_finite_opponent_set(
        manifest, target,
        {"target_solver": target, "target_category_argmax": argmax,
         "certified_transfer": transfer},
        models, ranges,
    )
    assert report["candidate_ev_by_model_chips"]["target_solver"][
        "target_solver_seat0"
    ] == pytest.approx(9.3138393889777, abs=1e-10)
    assert report["candidate_ev_by_model_chips"]["target_category_argmax"][
        "target_solver_seat0"
    ] == pytest.approx(18.0257373082094, abs=1e-10)
    assert report["candidate_ev_by_model_chips"]["certified_transfer"][
        "target_solver_seat0"
    ] == pytest.approx(15.9110521215420, abs=1e-10)
    assert report["worst_case_ev_chips"]["target_solver"] <= report["nominal_ev_chips"]["target_solver"]
    assert report["finite_model_set_only"] is True
    assert "not observed held-out opponents" in report["limitations"][0]


def test_persisted_native_cross_check_covers_all_candidate_model_pairs():
    report_path = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
    report = json.loads(report_path.read_text())
    native = report["native_certification"]
    assert native["status"] == "VERIFIED"
    assert native["combined_profile_count"] == 21
    assert native["max_abs_python_vs_native_root_delta_chips"] <= 1e-10
    assert len(native["profiles"]) == 21
    assert len(report["opponent_model_policy_documents"]) == 7
    assert native["reproduction"]["range0"] == report["reproduction_ranges"]["range0"]
