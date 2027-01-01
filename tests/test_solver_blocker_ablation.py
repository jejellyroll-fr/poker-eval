from __future__ import annotations

import json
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
    assert len(finite_proxy["model_weights"]) == 8
    assert finite_proxy["prior"] == "uniform over the eight explicitly declared persisted/stress policies"
    assert "check_call_passive_seat0" in finite_proxy["model_weights"]
    assert sum(finite_proxy["model_weights"].values()) == pytest.approx(1.0)
    assert set(finite_proxy["model_weights"]) == set(finite_proxy["model_policy_hashes"])
    assert all(value == pytest.approx(1 / 8)
               for value in finite_proxy["model_weights"].values())
    aggregate = finite_proxy["aggregate_preserving_model_check"]
    assert aggregate["registry_ref"] == {
        "model_id": "same_aggregate_different_combo_seat0", "revision": "v2",
    }
    registry = json.loads((ROOT / "research/strategy_generalization/results/"
                           "opponent-model-registry-v1.json").read_text())
    aggregate_entry = next(item for item in registry["records"]
                           if item["model_id"] == aggregate["registry_ref"]["model_id"]
                           and item["revision"] == aggregate["registry_ref"]["revision"])
    assert finite_proxy["model_policy_hashes"]["same_aggregate_different_combo_seat0"] == \
        aggregate_entry["full_policy_artifact_hash"]
    persisted = json.loads((ROOT / "research/strategy_generalization/results/"
                            "fixed-opponent-plo4-v1/solver-blocker-ablation-v4.json").read_text())
    persisted_proxy = persisted["scope"]["constructed_finite_model_set_proxy"]
    assert persisted_proxy["prior"] == finite_proxy["prior"]
    assert persisted_proxy["model_policy_hashes"] == finite_proxy["model_policy_hashes"]
    assert persisted_proxy["aggregate_preserving_model_check"]["delta"] == pytest.approx(
        aggregate_entry["effective_perturbation"]
    )
    assert finite_proxy["uniform_prior_mean_root_ev_chips"][
        "blocker_blind_category_heuristic"
    ] == pytest.approx(
        sum(finite_proxy["root_target_seat_ev_by_model_chips"][
            "blocker_blind_category_heuristic"].values()) / 8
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
    contexts = report["hero_conditioned_blocker_contexts"]
    assert len(contexts) > 8
    for context in contexts:
        assert context["status"] == "SUPPORTED"
        assert sum(context["conditional_opponent_action_probabilities"]) == pytest.approx(
            1.0, abs=1e-12
        )
        assert context["action_conditioned_continuation"]
        assert context["actor_combo_continuation_ev"]


def test_seat_zero_uses_seat_one_opponent_nodes_and_stress_models():
    target, rows, manifest, ranges = load_declared_fixture(ROOT)
    report = evaluate_four_arms(
        target, rows, manifest, ranges,
        profile_id="plo4-solver-two-raise-1", seat=0,
    )
    contexts = report["hero_conditioned_blocker_contexts"]
    assert contexts
    nodes = {int(node["id"]): node for node in manifest["nodes"]}
    assert all(nodes[item["node"]]["player"] == 1 for item in contexts)
    finite = report["scope"]["constructed_finite_model_set_proxy"]
    assert finite["opponent_seat"] == 1
    assert all(model_id.endswith("seat1") for model_id in finite["model_weights"])
    assert len(finite["model_weights"]) == 7
    assert finite["prior"].startswith("uniform over the seven ")
    assert report["reference_policy_status"].startswith(
        "frozen_solver_reference has NashConv 11.9788 chips: it is not an equilibrium")


def test_report_publication_is_idempotent_and_refuses_overwrite(tmp_path: Path):
    path = tmp_path / "blocker-report.json"
    write_immutable(path, b"one\n")
    write_immutable(path, b"one\n")
    with pytest.raises(FileExistsError, match="refusing to replace"):
        write_immutable(path, b"two\n")


def _assert_same_document(actual, expected, path="$"):
    """Exact structure and labels; floats within rounding of one another."""
    if isinstance(expected, dict):
        assert isinstance(actual, dict) and set(actual) == set(expected), path
        for key in expected:
            _assert_same_document(actual[key], expected[key], f"{path}.{key}")
    elif isinstance(expected, list):
        assert isinstance(actual, list) and len(actual) == len(expected), path
        for index, item in enumerate(expected):
            _assert_same_document(actual[index], item, f"{path}[{index}]")
    elif isinstance(expected, float):
        assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12), path
    else:
        assert type(actual) is type(expected) and actual == expected, path


def test_persisted_ablation_report_matches_the_generator():
    target, rows, manifest, ranges = load_declared_fixture(ROOT)
    registry = json.loads((ROOT / "research/strategy_generalization/results/"
                           "opponent-model-registry-v1.json").read_text())
    report = evaluate_four_arms(
        target, rows, manifest, ranges,
        profile_id="plo4-solver-two-raise-1", seat=1, registry=registry,
    )
    persisted = json.loads((ROOT / "research/strategy_generalization/results/"
                            "fixed-opponent-plo4-v1/solver-blocker-ablation-v4.json").read_text())
    _assert_same_document(json.loads(json.dumps(report, allow_nan=False)), persisted)
