from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import opponent_robustness as robustness
from opponent_robustness import (
    _compare_evs,
    _ranking_reversals,
    _ranking_tie_transitions,
    build_finite_model_set,
    evaluate_finite_opponent_set,
    load_fixture,
    verify_native_certificate_documents,
)
from solver_profiles import SolverProfileError, canonical_profile_hash


def test_finite_model_set_preserves_context_and_builds_stress_policies():
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(ROOT)
    models, aggregate = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    assert len(models) == 8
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


def test_finite_model_set_uses_supplied_root_registry():
    _manifest, target, mixed, argmax, transfer, ranges = load_fixture(ROOT)
    with pytest.raises(ValueError, match="resolve exactly once"):
        build_finite_model_set(
            target, mixed, argmax, transfer, ranges,
            registry={"schema": "pe-555-opponent-model-registry/v1", "records": []},
        )
def test_model_provenance_marks_constructed_passive_and_aggregate_models():
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(ROOT)
    models, _ = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    report = evaluate_finite_opponent_set(
        manifest, target, {"target_solver": target}, models, ranges
    )
    provenance = report["model_provenance"]
    assert provenance["target_solver_seat0"]["model_kind"] == "persisted_policy"
    assert provenance["overfold_stress_seat0"]["model_kind"] == "constructed_stress_policy"
    assert provenance["same_aggregate_different_combo_seat0"]["model_kind"] == "constructed_policy"
    assert provenance["check_call_passive_seat0"]["model_kind"] == "constructed_policy"


def test_main_writes_report_when_profile_generation_and_output_are_requested(
        monkeypatch, tmp_path):
    report_path = tmp_path / "refreshed.json"
    profiles_path = tmp_path / "profiles"
    monkeypatch.setattr(robustness, "write_combined_profile_documents",
                        lambda _root, _destination: 24)
    monkeypatch.setattr(robustness, "build_report", lambda _root: {"refreshed": True})
    assert robustness.main([
        "--write-combined-profiles", str(profiles_path),
        "--output", str(report_path),
    ]) == 0
    assert json.loads(report_path.read_text()) == {"refreshed": True}


def test_check_call_passive_is_deterministic_for_opponent_seat_only():
    _manifest, target, mixed, argmax, transfer, ranges = load_fixture(ROOT)
    models, _ = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    passive = models["check_call_passive_seat0"]
    for row in passive["decisions"]:
        if row["player"] != 0:
            assert row["probabilities"] == next(
                candidate["probabilities"] for candidate in target["decisions"]
                if candidate["node"] == row["node"]
            )
        else:
            preferred = ("check" if "check" in row["action_ids"] else
                         "call" if "call" in row["action_ids"] else "call-all-in")
            index = row["action_ids"].index(preferred)
            assert all(value == (1.0 if action == index else 0.0)
                       for action, vector in enumerate(row["probabilities"])
                       for value in vector)


def test_ranking_reversals_compare_values_and_ignore_insertion_order_and_names():
    ev = {"a": {"m1": 1.0, "m2": 2.0}, "b": {"m1": 2.0, "m2": 1.0}}
    expected = [{"models": ["m1", "m2"], "candidates": ["a", "b"],
                 "comparison": "STRICT_REVERSAL"}]
    assert _ranking_reversals(ev) == expected
    assert _ranking_reversals({"b": ev["b"], "a": ev["a"]}) == expected
    assert _ranking_reversals({"renamed-z": ev["a"], "renamed-a": ev["b"]}) == [
        {"models": ["m1", "m2"], "candidates": ["renamed-a", "renamed-z"],
         "comparison": "STRICT_REVERSAL"}
    ]


def test_ranking_ties_do_not_create_reversals_and_are_reported_separately():
    ev = {"a": {"m1": 1.0, "m2": 1.0, "m3": 2.0},
          "b": {"m1": 1.0, "m2": 2.0, "m3": 3.0}}
    assert _ranking_reversals(ev) == []
    assert _ranking_tie_transitions(ev) == [{
        "candidates": ["a", "b"], "tied_models": ["m1"],
        "strictly_ordered_models": ["m2", "m3"],
    }]
    assert _ranking_reversals({
        "a": {"m1": 3.0, "m2": 1.0}, "b": {"m1": 2.0, "m2": 2.0},
        "c": {"m1": 1.0, "m2": 3.0},
    }) == [
        {"models": ["m1", "m2"], "candidates": ["a", "b"], "comparison": "STRICT_REVERSAL"},
        {"models": ["m1", "m2"], "candidates": ["a", "c"], "comparison": "STRICT_REVERSAL"},
        {"models": ["m1", "m2"], "candidates": ["b", "c"], "comparison": "STRICT_REVERSAL"},
    ]


def test_economic_comparison_tolerance_and_invalid_values():
    assert _compare_evs(1.0, 1.0) == "TIED"
    assert _compare_evs(1.0, 1.0 + 1e-11) == "TIED"
    assert _compare_evs(1e12, 1e12 + 0.1) == "TIED"
    assert _compare_evs(1e-12, 2e-12) == "TIED"
    assert _compare_evs(-2.0, -1.0) == "B_BETTER"
    assert _compare_evs(float("nan"), 1.0) == "INCONCLUSIVE"
    assert _compare_evs(float("inf"), 1.0) == "INCONCLUSIVE"


def test_missing_observations_are_unsupported_not_ties():
    ev = {"a": {"m1": 1.0}, "b": {"m2": 2.0}}
    assert _ranking_reversals(ev) == []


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
    passive = "check_call_passive_seat0"
    assert report["candidate_ev_by_model_chips"]["target_solver"][passive] == pytest.approx(
        22.11131190627, abs=1e-10
    )
    assert report["candidate_ev_by_model_chips"]["target_category_argmax"][passive] == pytest.approx(
        21.73134328358, abs=1e-10
    )
    assert report["candidate_ev_by_model_chips"]["certified_transfer"][passive] == pytest.approx(
        23.28358208955, abs=1e-10
    )
    assert report["ranking_by_model"]["target_solver_seat0"] == [
        "target_category_argmax", "certified_transfer", "target_solver"
    ]
    assert report["ranking_by_model"][passive] == [
        "certified_transfer", "target_solver", "target_category_argmax"
    ]
    assert report["ranking_reversals"]
    assert report["worst_case_ev_chips"]["target_solver"] <= report["nominal_ev_chips"]["target_solver"]
    assert report["finite_model_set_only"] is True
    assert "not observed held-out opponents" in report["limitations"][0]


def test_persisted_native_cross_check_covers_all_candidate_model_pairs():
    report_path = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
    report = json.loads(report_path.read_text())
    native = report["native_certification"]
    assert native["status"] == "VERIFIED"
    assert native["combined_profile_count"] == 24
    assert native["max_abs_python_vs_native_root_delta_chips"] <= 1e-10
    assert len(native["profiles"]) == 24
    assert len(report["opponent_model_policy_documents"]) == 8
    assert native["reproduction"]["range0"] == report["reproduction_ranges"]["range0"]
    actual_max_delta = max(
        abs(row["native_root_ev_chips"][1] - row["python_hero_root_ev_chips"])
        for row in native["profiles"].values()
    )
    assert native["max_abs_python_vs_native_root_delta_chips"] == pytest.approx(
        actual_max_delta, abs=1e-18
    )
    assert report["model_provenance"]["check_call_passive_seat0"]["model_kind"] == (
        "constructed_policy"
    )


def test_report_and_combined_profiles_load_the_registry_from_the_repository(tmp_path, monkeypatch):
    """Both generator entry points must work when given the repository root."""
    monkeypatch.setattr(robustness, "_persisted_native_ledger",
                        lambda *_args: {"status": "not exercised"})

    assert robustness.write_combined_profile_documents(ROOT, tmp_path) == 24
    report = robustness.build_report(ROOT)

    assert set(report["opponent_model_registry"]["model_revisions"]) == set(
        report["opponent_model_policy_documents"])


def _verify_mutated_certificates(tmp_path, mutate):
    results = ROOT / "research/strategy_generalization/results"
    for path in (results / "opponent-robustness-v1/native-certificates").glob("*.json"):
        certificate = json.loads(path.read_text())
        mutate(certificate)
        (tmp_path / path.name).write_text(json.dumps(certificate))
    return verify_native_certificate_documents(results / "opponent-robustness-v1.json", tmp_path)


def test_committed_certificates_satisfy_the_full_contract(tmp_path):
    result = _verify_mutated_certificates(tmp_path, lambda certificate: None)
    assert (result["status"], result["profile_count"]) == ("VERIFIED", 24)


@pytest.mark.parametrize("mutate", [
    lambda c: c.update(tree_hash="sha256:" + "0" * 64),
    lambda c: c.update(range_hashes=["x", "y"]),
    lambda c: c.update(board="2c3c4c5c6c"),
    lambda c: c.update(mode="sampled"),
    lambda c: c.pop("exactness_scope"),
    lambda c: c["policy_value"]["chips"].__setitem__(1, float("nan")),
    lambda c: c["nashconv"].update(chips=float("inf")),
])
def test_saved_certificates_from_another_context_or_non_finite_are_rejected(tmp_path, mutate):
    with pytest.raises(SolverProfileError, match="native certificate mismatch"):
        _verify_mutated_certificates(tmp_path, mutate)


def test_a_ledger_without_certificates_is_not_verified(tmp_path):
    ledger = tmp_path / "ledger.json"
    ledger.write_text(json.dumps({"native_certification": {
        "profiles": {}, "combined_profile_count": 0, "comparison_tolerance_chips": 1e-10}}))
    with pytest.raises(SolverProfileError, match="declares no certificates"):
        verify_native_certificate_documents(ledger, tmp_path)


def test_evaluation_rejects_duplicate_rows_missing_baseline_and_hero_side_models():
    manifest, target, mixed, argmax, transfer, ranges = load_fixture(ROOT)
    models, _ = build_finite_model_set(target, mixed, argmax, transfer, ranges)
    repeated = copy.deepcopy(argmax)
    repeated["decisions"].append(copy.deepcopy(repeated["decisions"][0]))
    repeated["strategy_hash"] = canonical_profile_hash(repeated)
    with pytest.raises(SolverProfileError, match="repeats a decision node"):
        evaluate_finite_opponent_set(
            manifest, target, {"target_solver": target, "other": repeated}, models, ranges)
    with pytest.raises(SolverProfileError, match="lacks the target_solver baseline"):
        evaluate_finite_opponent_set(manifest, target, {"other": argmax}, models, ranges)
    with pytest.raises(SolverProfileError, match="do not act for the opponent seat"):
        evaluate_finite_opponent_set(
            manifest, target, {"target_solver": target}, models, ranges, hero_seat=0)
