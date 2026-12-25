import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research" / "strategy_generalization"))
from multimodel_economic_regions import analyze


def test_prior_change_duplicate_weighting_and_minimax_regret():
    models = ["solver", "passive", "stress"]
    matrix = {
        "nominal": {"solver": 10.0, "passive": 12.0, "stress": -4.0},
        "safe": {"solver": 8.0, "passive": 10.0, "stress": 2.0},
        "aggressive": {"solver": 5.0, "passive": 15.0, "stress": -10.0},
    }
    priors = {
        "nominal_prior": {"solver": 0.45, "passive": 0.45, "stress": 0.10},
        "stress_prior": {"solver": 0.2, "passive": 0.2, "stress": 0.6},
    }
    report = analyze(matrix, models, priors, bins=20, duplicate_groups={"solver_behavior": ["solver", "passive"]})
    assert max(report["prior_weighted_ev_chips"]["nominal_prior"], key=report["prior_weighted_ev_chips"]["nominal_prior"].get) == "nominal"
    assert max(report["prior_weighted_ev_chips"]["stress_prior"], key=report["prior_weighted_ev_chips"]["stress_prior"].get) == "safe"
    assert "safe" in report["minimax_regret"]["candidates"]
    assert report["duplicate_weight_sensitivity"]["solver_behavior"]["declared_uniform_weight"] == pytest.approx(2 / 3)
    assert len(report["simplex_grid"]) == 231


def test_eight_models_use_explicit_priors_and_do_not_grid_explode():
    models = [f"m{i}" for i in range(8)]
    matrix = {"a": {m: float(i) for i, m in enumerate(models)},
              "b": {m: float(7 - i) for i, m in enumerate(models)}}
    uniform = {m: 1 / 8 for m in models}
    report = analyze(matrix, models, {"declared_uniform": uniform}, duplicate_groups={"dup": ["m0", "m1"]})
    assert report["simplex_grid"] == []
    assert report["minimax_regret"]["candidates"] == ["a", "b"]
    assert report["duplicate_weight_sensitivity"]["dup"]["declared_uniform_weight"] == 0.25


def test_distinct_behavior_weights_account_for_all_duplicate_groups():
    models = ["m0", "m1", "m2", "m3"]
    matrix = {"a": {model: float(i) for i, model in enumerate(models)}}
    report = analyze(
        matrix, models, {"uniform": {model: 0.25 for model in models}},
        duplicate_groups={"first": ["m0", "m1"], "second": ["m2", "m3"]},
    )
    weights = report["duplicate_weight_sensitivity"]
    assert weights["first"]["distinct_behavior_uniform_weight"] == pytest.approx(0.5)
    assert weights["second"]["distinct_behavior_uniform_weight"] == pytest.approx(0.5)


def test_rejects_repeated_model_ids_in_duplicate_group():
    models = ["m0", "m1", "m2"]
    matrix = {"a": {model: float(i) for i, model in enumerate(models)}}
    with pytest.raises(ValueError, match="repeats model IDs"):
        analyze(
            matrix, models, {"uniform": {model: 1 / 3 for model in models}},
            duplicate_groups={"bad": ["m0", "m0"]},
        )


def test_rejects_bad_priors_unsupported_models_and_nonfinite_evs():
    with pytest.raises(ValueError):
        analyze({"a": {"x": 1}}, ["x"], {"bad": {"x": 0.8}})
    with pytest.raises(ValueError):
        analyze({"a": {"x": float("nan")}}, ["x"], {"p": {"x": 1}})
    with pytest.raises(ValueError):
        analyze({"a": {"x": 1}}, ["x"], {"p": {"x": 1}}, duplicate_groups={"bad": ["ghost"]})


def test_overflowing_regret_and_unrepresentable_evs_are_rejected():
    with pytest.raises(ValueError, match="finite chip range"):
        analyze({"a": {"x": 1e308}, "b": {"x": -1e308}}, ["x"], {"p": {"x": 1}})
    with pytest.raises(ValueError, match="must be finite"):
        analyze({"a": {"x": 10**400}}, ["x"], {"p": {"x": 1}})
