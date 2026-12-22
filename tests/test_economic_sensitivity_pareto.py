from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from economic_sensitivity_pareto import analyze_sensitivity

RESULTS = ROOT / "research/strategy_generalization/results"
CURRENT_MATRIX = RESULTS / "opponent-robustness-v1.json"
HISTORICAL_MATRIX = RESULTS / (
    "opponent-robustness-v1-historical-"
    "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json"
)
MATRIX = HISTORICAL_MATRIX if HISTORICAL_MATRIX.exists() else CURRENT_MATRIX
MINIMAX = ROOT / "research/strategy_generalization/results/mixed-minimax-regret-v1/mixed-minimax-regret-v1.json"
SCENARIOS = ROOT / "research/strategy_generalization/fixtures/economic-sensitivity-scenarios-v1.json"


def test_sensitivity_keeps_hero_mixture_and_opponent_prior_distinct():
    report = analyze_sensitivity(MATRIX, MINIMAX, SCENARIOS)
    assert report["weight_semantics"]["these_weights_are_not_interchangeable"] is True
    assert report["candidate_policy_mixtures"]["historical_mixed_minimax_regret"]["target_category_argmax"] == pytest.approx(0.6166706833270914)
    assert report["opponent_model_priors"]["uniform_declared_model_ids"]["check_call_passive_seat0"] == 0.125
    assert report["opponent_model_priors"]["uniform_distinct_behaviors"]["check_call_passive_seat0"] == pytest.approx(1 / 7)


def test_break_even_and_prior_sensitivity_reproduce_historical_crossing():
    report = analyze_sensitivity(MATRIX, MINIMAX, SCENARIOS)
    assert report["two_model_crossing"]["passive_weight"] == pytest.approx(0.576691851511854)
    cases = report["best_mixtures_and_regret_by_prior"]
    assert cases["solver_passive_p_0"]["best_mixtures"] == ["target_category_argmax"]
    assert cases["solver_passive_p_1"]["best_mixtures"] == ["certified_transfer"]
    assert set(report["pareto_frontier_mixtures"]) == {
        "certified_transfer", "target_category_argmax", "historical_mixed_minimax_regret"
    }


def test_rejects_modified_minimax_source_binding(tmp_path):
    changed = json.loads(MINIMAX.read_text(encoding="utf-8"))
    changed["source_artifact"]["sha256"] = "0" * 64
    path = tmp_path / "minimax.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="bound to this exact historical matrix"):
        analyze_sensitivity(MATRIX, path, SCENARIOS)


def test_rejects_nonfinite_or_bad_prior_scenario(tmp_path):
    changed = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    changed["opponent_priors"]["uniform_declared_model_ids"]["target_solver_seat0"] = float("nan")
    path = tmp_path / "scenarios.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="finite"):
        analyze_sensitivity(MATRIX, MINIMAX, path)
