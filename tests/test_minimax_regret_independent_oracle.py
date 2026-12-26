from __future__ import annotations

import copy
import hashlib
import json
import math
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from minimax_regret_independent_oracle import independent_minimax_regret

ARTIFACT_SHA256 = "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8"
RESULTS = ROOT / "research/strategy_generalization/results"
CURRENT_ARTIFACT = RESULTS / "opponent-robustness-v1.json"
HISTORICAL_ARTIFACT = RESULTS / (
    "opponent-robustness-v1-historical-"
    "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json"
)


def load_matrix():
    # The current report may carry registry-enriched metadata and a new byte
    # hash while preserving the original numerical matrix. Resolve the exact
    # historical bytes by their immutable artifact when present.
    artifact = HISTORICAL_ARTIFACT if HISTORICAL_ARTIFACT.exists() else CURRENT_ARTIFACT
    raw = artifact.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == ARTIFACT_SHA256
    document = json.loads(raw)
    assert document["schema"] == "pe-finite-opponent-robustness/v1"
    return document["candidate_ev_by_model_chips"]


def test_independent_primal_dual_matches_finite_eight_model_regret_optimum():
    result = independent_minimax_regret(load_matrix())
    assert result["candidate_weights"] == pytest.approx({
        "certified_transfer": 0.3833293166729087,
        "target_category_argmax": 0.6166706833270913,
        "target_solver": 0.0,
    }, abs=1e-8)
    assert result["worst_case_expected_regret"] == pytest.approx(0.9572201651644405, abs=1e-9)
    assert result["strong_duality_gap"] == pytest.approx(0.0, abs=1e-8)
    assert max(abs(value) for value in result["simplex_residual"].values()) < 1e-10
    support = {model: weight for model, weight in result["dual_model_weights"].items()
               if weight > 1e-8}
    assert support == pytest.approx({
        "check_call_passive_seat0": 0.6166706833270913,
        "overfold_stress_seat0": 0.3833293166729087,
    }, abs=1e-8)
    for model, regret in result["per_model_expected_regret"].items():
        if model in support:
            assert regret == pytest.approx(result["worst_case_expected_regret"], abs=1e-8)
        else:
            assert regret <= result["worst_case_expected_regret"] + 1e-8


def test_primal_and_dual_are_candidate_order_and_model_order_invariant():
    matrix = load_matrix()
    base = independent_minimax_regret(matrix)
    reverse_candidates = dict(reversed(list(matrix.items())))
    reverse_models = list(reversed(next(iter(matrix.values())).keys()))
    permuted = independent_minimax_regret(reverse_candidates, reverse_models)
    assert permuted["candidate_weights"] == pytest.approx(base["candidate_weights"], abs=1e-8)
    assert permuted["dual_model_weights"] == pytest.approx(base["dual_model_weights"], abs=1e-8)
    assert permuted["worst_case_expected_regret"] == pytest.approx(base["worst_case_expected_regret"], abs=1e-9)


def test_scale_and_per_model_constant_shifts_preserve_optimal_mixtures():
    matrix = load_matrix()
    baseline = independent_minimax_regret(matrix)
    scale = 17.0
    scaled = {candidate: {model: value * scale for model, value in row.items()}
              for candidate, row in matrix.items()}
    scaled_result = independent_minimax_regret(scaled)
    assert scaled_result["candidate_weights"] == pytest.approx(baseline["candidate_weights"], abs=1e-8)
    assert scaled_result["dual_model_weights"] == pytest.approx(baseline["dual_model_weights"], abs=1e-8)
    assert scaled_result["worst_case_expected_regret"] == pytest.approx(
        scale * baseline["worst_case_expected_regret"], abs=1e-7
    )
    shifts = {model: 100.0 - 31.0 * index for index, model in enumerate(next(iter(matrix.values())))}
    shifted = {candidate: {model: value + shifts[model] for model, value in row.items()}
               for candidate, row in matrix.items()}
    shifted_result = independent_minimax_regret(shifted)
    assert shifted_result["candidate_weights"] == pytest.approx(baseline["candidate_weights"], abs=1e-8)
    assert shifted_result["dual_model_weights"] == pytest.approx(baseline["dual_model_weights"], abs=1e-8)
    assert shifted_result["worst_case_expected_regret"] == pytest.approx(
        baseline["worst_case_expected_regret"], abs=1e-8
    )


def test_large_and_small_scale_preserve_optimal_mixtures_and_objectives():
    matrix = load_matrix()
    baseline = independent_minimax_regret(matrix)
    for scale in (1e-12, 1e6):
        scaled = {candidate: {model: value * scale for model, value in row.items()}
                  for candidate, row in matrix.items()}
        result = independent_minimax_regret(scaled)
        assert result["candidate_weights"] == pytest.approx(
            baseline["candidate_weights"], abs=1e-8
        )
        assert result["dual_model_weights"] == pytest.approx(
            baseline["dual_model_weights"], abs=1e-8
        )
        assert result["worst_case_expected_regret"] == pytest.approx(
            scale * baseline["worst_case_expected_regret"], rel=1e-8, abs=1e-20
        )


def test_extreme_representable_scales_preserve_independent_primal_dual_weights():
    matrix = {
        "A": {"m0": 1.0, "m1": 0.0},
        "B": {"m0": 0.0, "m1": 1.0},
    }
    baseline = independent_minimax_regret(matrix)
    for scale in (1e-300, 1e300):
        scaled = {candidate: {model: value * scale for model, value in row.items()}
                  for candidate, row in matrix.items()}
        result = independent_minimax_regret(scaled)
        assert result["candidate_weights"] == pytest.approx(
            baseline["candidate_weights"], abs=1e-12
        )
        assert result["dual_model_weights"] == pytest.approx(
            baseline["dual_model_weights"], abs=1e-12
        )
        assert result["worst_case_expected_regret"] == pytest.approx(
            scale * baseline["worst_case_expected_regret"], rel=1e-12, abs=0.0
        )


def test_finite_input_subtraction_overflow_is_rejected_explicitly():
    matrix = {
        "A": {"m0": 1e308, "m1": -1e308},
        "B": {"m0": -1e308, "m1": 1e308},
    }
    with pytest.raises(ValueError, match="outside the finite chip range"):
        independent_minimax_regret(matrix)


def test_independent_oracle_accepts_more_than_eight_candidates():
    matrix = {
        **{f"candidate-{index}": {"m0": float(index), "m1": float(8 - index)}
           for index in range(9)}
    }
    result = independent_minimax_regret(matrix)
    assert len(result["candidates"]) == 9
    assert math.fsum(result["candidate_weights"].values()) == pytest.approx(1.0)
    assert result["worst_case_expected_regret"] == pytest.approx(4.0)


def test_small_objective_improvement_is_not_discarded_by_feasibility_tolerance():
    result = independent_minimax_regret({"A": {"m": 0.0}, "B": {"m": -1e-12}})
    assert result["candidate_weights"] == pytest.approx({"A": 1.0, "B": 0.0})
    assert result["worst_case_expected_regret"] == pytest.approx(0.0, abs=1e-24)


def test_negative_evs_duplicate_columns_equivalent_and_dominated_candidates():
    matrix = {
        "A": {"m0": -100.0, "m1": -102.0, "m1-copy": -102.0},
        "A-equivalent": {"m0": -100.0, "m1": -102.0, "m1-copy": -102.0},
        "B": {"m0": -103.0, "m1": -100.0, "m1-copy": -100.0},
        "dominated": {"m0": -104.0, "m1": -104.0, "m1-copy": -104.0},
    }
    result = independent_minimax_regret(matrix)
    assert result["worst_case_expected_regret"] == pytest.approx(1.2, abs=1e-12)
    assert result["candidate_weights"]["B"] == pytest.approx(0.4, abs=1e-12)
    assert result["candidate_weights"]["dominated"] == pytest.approx(0.0, abs=1e-12)
    assert result["per_model_expected_regret"]["m1"] == pytest.approx(
        result["per_model_expected_regret"]["m1-copy"], abs=1e-12
    )
    assert math.fsum(result["candidate_weights"].values()) == pytest.approx(1.0)


def test_exhaustive_oracle_rejects_unbounded_active_set_counts():
    matrix = {f"candidate-{index}": {f"model-{model}": float(index + model)
                                     for model in range(20)}
              for index in range(20)}
    with pytest.raises(ValueError, match="too large for exhaustive independent oracle"):
        independent_minimax_regret(matrix)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_nonfinite_matrix_values_are_rejected(bad):
    matrix = copy.deepcopy(load_matrix())
    candidate = next(iter(matrix))
    model = next(iter(matrix[candidate]))
    matrix[candidate][model] = bad
    with pytest.raises(ValueError, match="finite"):
        independent_minimax_regret(matrix)


def test_mismatched_columns_and_invalid_model_order_are_rejected():
    matrix = copy.deepcopy(load_matrix())
    candidate = next(iter(matrix))
    matrix[candidate].pop(next(iter(matrix[candidate])))
    with pytest.raises(ValueError, match="exactly"):
        independent_minimax_regret(matrix)
    matrix = load_matrix()
    models = list(next(iter(matrix.values())))
    with pytest.raises(ValueError, match="unique"):
        independent_minimax_regret(matrix, models + [models[0]])



@pytest.mark.parametrize("third", [
    # Dominated outlier: irrelevant to the optimum.
    {"m0": -1e10, "m1": -1e10},
    {"m0": -1e15, "m1": -1e15},
])
def test_dominated_outlier_does_not_mask_the_competitive_constraints(third):
    result = independent_minimax_regret(
        {"A": {"m0": 0.0, "m1": -1.0}, "B": {"m0": -1.0, "m1": 0.0}, "C": third}
    )
    assert result["candidate_weights"] == {"A": 0.5, "B": 0.5, "C": 0.0}
    assert result["worst_case_expected_regret"] == 0.5
    assert result["dual_upper_bound"] == 0.5
    assert result["strong_duality_gap"] == 0.0


@pytest.mark.parametrize("sink", [-1e15, -1e300])
def test_non_dominated_outlier_keeps_the_exact_optimum_and_duality(sink):
    # C is the best candidate in m0, so no dominance rule can remove it.
    result = independent_minimax_regret(
        {"A": {"m0": 0.0, "m1": 1.0}, "B": {"m0": 1.0, "m1": 0.0},
         "C": {"m0": 1.5, "m1": sink}}
    )
    assert result["candidate_weights"] == {"A": 0.25, "B": 0.75, "C": 0.0}
    assert result["worst_case_expected_regret"] == 0.75
    assert result["dual_upper_bound"] == 0.75
    assert result["strong_duality_gap"] == 0.0


def test_oracle_agrees_with_the_solver_on_seeded_outlier_matrices():
    from mixed_minimax_regret import solve_mixed_minimax_regret

    rng = random.Random(718)
    for _ in range(150):
        models = [f"m{i}" for i in range(rng.randint(1, 3))]
        matrix = {f"c{i}": {m: float(rng.randint(-4, 4)) for m in models}
                  for i in range(rng.randint(1, 4))}
        for row in matrix.values():
            for model in models:
                if rng.random() < 0.1:
                    row[model] = rng.choice((-1e15, 1e15, -1e300))
        oracle = independent_minimax_regret(matrix)
        solver = solve_mixed_minimax_regret(matrix)
        assert oracle["strong_duality_gap"] == 0.0
        assert oracle["worst_case_expected_regret"] == solver["worst_case_expected_regret_chips"]
