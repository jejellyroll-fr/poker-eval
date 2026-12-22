from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from solver_blocker_ablation import (
    evaluate_four_arms,
    load_declared_fixture,
    write_immutable,
)


def test_four_arm_proxy_reproduces_root_values_and_reports_missing_population_model():
    target, rows, manifest, ranges = load_declared_fixture(ROOT)
    report = evaluate_four_arms(
        target, rows, manifest, ranges,
        profile_id="plo4-solver-two-raise-1", seat=1,
    )
    arms = report["arms"]
    assert arms["frozen_solver_reference"]["target_seat_ev_chips"] == pytest.approx(
        9.3138393889777, abs=1e-10
    )
    assert arms["blocker_blind_category_heuristic"]["target_seat_ev_chips"] == pytest.approx(
        18.0257373082094, abs=1e-10
    )
    assert report["scope"]["population_aware_arm_status"] == "UNSUPPORTED_NO_POPULATION_MODEL"
    assert arms["blocker_blind_category_heuristic"]["status"] == \
        "UNSUPPORTED_NO_POPULATION_MODEL"
    assert arms["blocker_blind_category_heuristic"]["computed_diagnostic_proxy"] == \
        "SUPPORTED_BLOCKER_BLIND_CATEGORY_PROXY"
    finite_proxy = report["scope"]["constructed_finite_model_set_proxy"]
    assert finite_proxy["status"] == "CONSTRUCTED_FINITE_MODEL_SET_PROXY"
    assert finite_proxy["population_inference"] is False
    assert len(finite_proxy["model_weights"]) == 7
    assert sum(finite_proxy["model_weights"].values()) == pytest.approx(1.0)
    assert set(finite_proxy["model_weights"]) == set(finite_proxy["model_policy_hashes"])
    assert all(value == pytest.approx(1 / 7)
               for value in finite_proxy["model_weights"].values())
    assert finite_proxy["uniform_prior_mean_root_ev_chips"][
        "blocker_blind_category_heuristic"
    ] == pytest.approx(
        sum(finite_proxy["root_target_seat_ev_by_model_chips"][
            "blocker_blind_category_heuristic"].values()) / 7
    )
    assert arms["nuts_blocker_only_heuristic"]["status"] == "SUPPORTED_FROZEN_MODEL_ONLY"
    assert arms["full_conditional_combo_heuristic"]["status"] == "SUPPORTED_FROZEN_MODEL_ONLY"
    audit = report["independent_blocker_adapter_audit"]
    assert audit["combo_reach_row_count"] == 80
    assert audit["pairwise_ev_audit_row_count"] == 80
    assert audit["reach_audit_max_abs_delta"] <= 2.78e-17
    assert audit["pairwise_ev_audit_max_abs_delta"] == 0.0
    assert arms["blocker_blind_category_heuristic"]["policy_hash"] == \
        arms["nuts_blocker_only_heuristic"]["policy_hash"] == \
        arms["full_conditional_combo_heuristic"]["policy_hash"]
    assert arms["frozen_solver_reference"]["relative_ev_delta_vs_blocker_blind_chips"] == \
        pytest.approx(-8.7118979192, abs=1e-10)
    assert report["policy_equivalence_groups"] == [[
        "blocker_blind_category_heuristic", "full_conditional_combo_heuristic",
        "nuts_blocker_only_heuristic",
    ]]
    assert all(arms[name]["relative_ev_delta_vs_blocker_blind_chips"] == 0.0
               for name in report["policy_equivalence_groups"][0])
    audit = finite_proxy["feature_decision_audit"]
    assert audit["blocker_blind_category_heuristic"][
        "differs_from_blocker_blind_category_cells"
    ] == 0
    assert audit["nuts_blocker_only_heuristic"][
        "differs_from_blocker_blind_category_cells"
    ] == 0
    assert audit["full_conditional_combo_heuristic"][
        "differs_from_blocker_blind_category_cells"
    ] == 0
    assert audit["blocker_blind_category_heuristic"]["policy_hash"] == \
        audit["nuts_blocker_only_heuristic"]["policy_hash"] == \
        audit["full_conditional_combo_heuristic"]["policy_hash"]
    assert audit["nuts_blocker_only_heuristic"]["feature_set"] == [
        "made_category", "blocks_top_ranked_opponent_combo"
    ]
    assert audit["full_conditional_combo_heuristic"]["feature_set"] == [
        "per-combo conditional action EV"
    ]
    expected_fold = {
        "5c5d4h2c": (0.2439657584, 0.3431400112),
        "QcQdJdJh": (0.2439657584, 0.3431400112),
        "AcAhKcKh": (0.8400803718, 0.9370886665),
        "9h9d7s7h": (0.2439657584, 0.3431400112),
    }
    contexts = report["hero_conditioned_blocker_contexts"]
    assert len(contexts) == 8
    for context in contexts:
        node_offset = 0 if context["node"] == 30 else 1
        assert context["status"] == "SUPPORTED"
        assert sum(context["conditional_opponent_action_probabilities"]) == pytest.approx(
            1.0, abs=1e-12
        )
        assert context["conditional_opponent_action_probabilities"][0] == pytest.approx(
            expected_fold[context["hero_hand"]][node_offset], abs=1e-10
        )
        expected_count = 1 if context["hero_hand"] == "AcAhKcKh" else 4
        assert len(context["compatible_opponent_combos"]) == expected_count
        assert context["compatible_opponent_mass"] == pytest.approx(
            1.0 if expected_count == 1 else 4.5, abs=1e-12
        )
        assert context["action_conditioned_continuation"]
        assert context["actor_combo_continuation_ev"]


def test_report_publication_is_idempotent_and_refuses_overwrite(tmp_path: Path):
    path = tmp_path / "blocker-report.json"
    write_immutable(path, b"one\n")
    write_immutable(path, b"one\n")
    with pytest.raises(FileExistsError, match="refusing to replace"):
        write_immutable(path, b"two\n")
