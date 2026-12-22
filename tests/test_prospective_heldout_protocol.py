import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from freeze_prospective_heldout import build_plan
from run_frozen_heldout_baselines import _baseline, validate_frozen_plan
from solver_profiles import validate_certificate


def test_frozen_plan_uses_new_suit_distinct_boards_and_zero_tuning():
    plan = build_plan()
    assert plan["freeze_before_solver_run_and_candidate_selection"] is True
    assert plan["candidate_generation"]["tuning_budget"] == 0
    assert [context["split"] for context in plan["contexts"]] == ["held_out", "held_out"]
    assert len({context["board_key"] for context in plan["contexts"]}) == 2
    assert len({context["tree_spec_sha256"] for context in plan["contexts"]}) == 2


def test_baseline_policies_do_not_depend_on_action_ev_or_solver_frequencies():
    profile = {
        "schema": "pe-plo4-frozen-strategy/v1",
        "tree_hash": "sha256:tree",
        "range_hashes": ["sha256:r0", "sha256:r1"],
        "board": ["As", "Kd", "Qc", "Jh", "2s"],
        "combo_width": 2,
        "averaging": "average_policy",
        "quantization": "float64",
        "decisions": [{
            "action_ids": ["check", "bet:0.5", "call", "fold"],
            "node": 0,
            "path": "r",
            "player": 0,
            "probabilities": [[0.2, 0.1], [0.7, 0.8], [0.05, 0.05], [0.05, 0.05]],
        }],
    }
    always_check = _baseline(profile, "always_check")
    bet_half = _baseline(profile, "bet_half_when_legal")
    assert always_check["decisions"][0]["probabilities"] == [[1.0, 1.0], [0.0, 0.0], [0.0, 0.0], [0.0, 0.0]]
    assert bet_half["decisions"][0]["probabilities"] == [[0.0, 0.0], [1.0, 1.0], [0.0, 0.0], [0.0, 0.0]]


def test_changed_frozen_plan_is_rejected_even_when_fixture_hash_is_unchanged():
    plan = build_plan()
    changed = json.loads(json.dumps(plan))
    changed["acceptance"]["require_exact_best_response_certificate"] = False
    assert changed["fixture_sha256"] == plan["fixture_sha256"]
    try:
        validate_frozen_plan(changed, ROOT / plan["fixture_path"])
    except ValueError as error:
        assert "differs from the plan rebuilt" in str(error)
    else:
        raise AssertionError("changed plan with unchanged fixture hash was accepted")


def test_certificate_validator_rejects_non_exact_mode_or_guarantee():
    certificate = {
        "schema": "pe-plo4-tree-certification/v1",
        "verdict": "certified",
        "converged": True,
        "mode": "exact",
        "guarantee": "nash",
        "tree_hash": "tree",
        "strategy_hash": "strategy",
        "range_hashes": ["range0", "range1"],
        "board": "AsKdQcJh2s",
        "exactness_scope": {
            "br_mode": "exact_best_response",
            "all_legal_deviations": True,
        },
        "nashconv": {"chips": 2.0},
        "exploitability": {"chips": 1.0},
        "br_gap": {"chips": [1.0, 1.0]},
    }
    for field, value in (("mode", "approximate"), ("guarantee", "heuristic")):
        changed = dict(certificate)
        changed[field] = value
        try:
            validate_certificate(
                changed,
                expected_tree_hash="tree",
                expected_strategy_hash="strategy",
                expected_range_hashes=["range0", "range1"],
                board="AsKdQcJh2s",
                label="test certificate",
            )
        except ValueError as error:
            assert "exact mode with Nash guarantee" in str(error)
        else:
            raise AssertionError(f"certificate with {field}={value!r} was accepted")


def test_checked_in_report_has_fresh_certified_outputs_and_no_generalization_claim():
    report_path = ROOT / "research/strategy_generalization/results/prospective-heldout-v1/heldout-baseline-report-v1.json"
    report = json.loads(report_path.read_text())
    assert report["status"] == (
        "FIXED_POLICY_NUMERIC_EVIDENCE_SOLVER_CONVERGENCE_INCONCLUSIVE_CANDIDATE_GENERALIZATION_UNSUPPORTED"
    )
    assert "do not certify" in report["certificate_semantics"]
    assert len(report["profiles"]) == 2
    assert report["tool_sha256"]["pe_plo4_lane_a"]
    for profile in report["profiles"]:
        assert profile["split"] == "held_out"
        assert profile["source_certificate"]["converged"] is True
        assert profile["target_reached"] is False
        assert profile["solver_convergence_status"] == "INCONCLUSIVE"
        assert profile["source_policy_equilibrium_claim"] is False
        assert len(profile["source_certificate_sha256"]) == 64
        for result in profile["candidate_results"].values():
            assert result["certificate"]["converged"] is True
            assert result["equilibrium_claim"] is False
            assert result["assessment_scope"] == "exact_fixed_policy_best_response_and_nashconv"
            assert result["artifact_sha256"]
            assert len(result["certificate_sha256"]) == 64
