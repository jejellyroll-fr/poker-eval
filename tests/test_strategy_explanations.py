from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from strategy_explanations import (
    build_bundle,
    render_detail,
    render_summary,
    validate_bundle,
    verify_evidence,
)


def test_explanation_bundle_is_deterministic_and_artifact_bound():
    research = ROOT / "research" / "strategy_generalization"
    first = build_bundle(research)
    second = build_bundle(research)
    assert first == second
    verify_evidence(research, first)
    assert render_summary(research, first) == render_summary(research, second)
    assert render_detail(research, first) == render_detail(research, second)
    board = first["context"]["board"].replace(",", "")
    assert {board[index:index + 2] for index in range(0, len(board), 2)} == {
        "Kd", "Ks", "Td", "8h", "3d"
    }
    assert len(first["examples"]) == 8
    assert first["attribution"]["pairwise_ev_audit_max_abs_delta"] == 0.0


def test_stale_context_and_unsupported_quantitative_claims_fail_closed():
    bundle = build_bundle(ROOT / "research" / "strategy_generalization")
    stale = copy.deepcopy(bundle)
    stale["context"]["tree_hash"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="tree hash mismatch"):
        validate_bundle(stale)
    unsupported = copy.deepcopy(bundle)
    unsupported["unsupported"][0]["value"] = 0.0
    with pytest.raises(ValueError, match="cannot carry"):
        validate_bundle(unsupported)


def test_verified_pattern_examples_cover_the_declared_scientific_claims():
    bundle = build_bundle(ROOT / "research" / "strategy_generalization")
    patterns = bundle["verified_patterns"]
    assert patterns["quads_check_then_bet_transfer"]["controlled_root_ev_loss_chips"] == pytest.approx(
        0.4331976069, abs=1e-10
    )
    call_evs = patterns["fold_to_call_counterexample"]["conditional_call_ev_chips"]
    assert all(value < 0 for value in call_evs.values())
    assert patterns["profitable_fixed_opponent_deviation"]["ev_delta_chips"] == pytest.approx(
        8.7118979192, abs=1e-10
    )
    tradeoff = patterns["nominal_ev_and_exploitability_tradeoff"]
    assert tradeoff["target_argmax_ev_chips"] > tradeoff["target_solver_ev_chips"]
    assert tradeoff["target_argmax_nashconv_chips"] > tradeoff["target_solver_nashconv_chips"]
    assert all(row["joint_reach_probability"] == 0.0
               for row in patterns["unreachable_opponent_decisions"]["nodes"])
    assert patterns["finite_constructed_opponent_set"]["population_inference"] is False
    reversal = patterns["node0_full_root_intervention"]
    assert reversal["model_id"] == "check_call_passive_seat0"
    assert reversal["ranking_reversal_verified"] is True
    assert reversal["root_ev_delta_chips"] == pytest.approx(1.55223880597, abs=1e-10)


def test_evidence_digest_tampering_is_rejected(tmp_path: Path):
    research = ROOT / "research" / "strategy_generalization"
    bundle = build_bundle(research)
    staged = tmp_path / "research" / "strategy_generalization"
    source_dir = research / "results" / "fixed-opponent-plo4-v1"
    destination = staged / "results" / "fixed-opponent-plo4-v1"
    destination.mkdir(parents=True)
    for evidence in bundle["evidence"].values():
        relative = Path(evidence["path"])
        source = (source_dir / relative).resolve()
        target = (destination / relative).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    tampered = next(iter(bundle["evidence"].values()))
    (destination / tampered["path"]).write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="digest mismatch"):
        verify_evidence(staged, bundle)


def test_render_rejects_claim_mutation_even_with_valid_evidence():
    research = ROOT / "research" / "strategy_generalization"
    bundle = build_bundle(research)
    forged = copy.deepcopy(bundle)
    forged["attribution"]["root_ev_by_subset_seat1"]["both"] += 1.0
    with pytest.raises(ValueError, match="claims do not match"):
        render_summary(research, forged)


def test_candidate_reach_is_separate_from_baseline_rows():
    bundle = build_bundle(ROOT / "research" / "strategy_generalization")
    row = next(item for item in bundle["examples"]
               if item["node"] == 3 and item["combo"] == "AcAhKcKh")
    assert row["baseline_reach_policy"] == "target solver"
    assert row["candidate_history_reach_probability"]["transferred"] == 0.0
    assert row["candidate_conditional_action_ev_chips"]["transferred"] is None
    assert row["conditional_action_ev_policy"].startswith("target solver baseline rows only")
    assert row["candidate_conditional_action_ev_status"] == "UNAVAILABLE_BASELINE_ROWS_ONLY"
    assert row["candidate_history_reach_probability"]["target_argmax"] > 0.0


def test_explanation_does_not_label_baseline_action_evs_as_candidate_values():
    bundle = build_bundle(ROOT / "research" / "strategy_generalization")
    assert all(row["conditional_action_ev_policy"].startswith(
        "target solver baseline rows only"
    ) for row in bundle["examples"])
    assert all(row["candidate_conditional_action_ev_chips"] == {
        "target_argmax": None, "transferred": None,
    } for row in bundle["examples"])
