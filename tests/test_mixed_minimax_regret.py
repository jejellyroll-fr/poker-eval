from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from mixed_minimax_regret import (
    load_historical_matrix,
    solve_mixed_minimax_regret,
    write_outputs,
)


def test_historical_eight_model_mixture_matches_independent_targets():
    artifact = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
    result, source_sha = load_historical_matrix(artifact)
    assert source_sha == result["source_artifact"]["sha256"]
    assert result["matrix_revision"] == "historical-opponent-robustness-v1"
    assert result["source_artifact"]["path"] == (
        "research/strategy_generalization/results/opponent-robustness-v1.json"
    )
    assert result["source_artifact"]["path_scope"] == "repository"
    assert result["candidate_weights"]["target_solver"] == 0.0
    assert result["candidate_weights"]["target_category_argmax"] == pytest.approx(0.6166706833270913, abs=1e-12)
    assert result["candidate_weights"]["certified_transfer"] == pytest.approx(0.3833293166729087, abs=1e-12)
    assert result["worst_case_expected_regret_chips"] == pytest.approx(0.9572201651644398, abs=1e-12)
    assert result["regret_improvement_vs_best_pure_fraction"] == pytest.approx(0.3833293166729087, abs=1e-12)
    assert max(result["expected_regret_by_model_chips"].values()) == pytest.approx(result["worst_case_expected_regret_chips"])
    assert result["historical_ranking_diagnostics"]["strict_reversals_across_declared_model_ids"] == 12
    assert result["historical_ranking_diagnostics"]["strict_reversals_after_excluding_duplicate_model_id"] == 11


def test_insertion_order_and_candidate_renaming_do_not_change_objective():
    matrix = {"a": {"m0": 0.0, "m1": 10.0}, "b": {"m0": 10.0, "m1": 0.0}}
    first = solve_mixed_minimax_regret(matrix)
    reversed_input = {"renamed-b": dict(reversed(list(matrix["b"].items()))),
                      "renamed-a": dict(reversed(list(matrix["a"].items())))}
    second = solve_mixed_minimax_regret(reversed_input)
    assert first["worst_case_expected_regret_chips"] == pytest.approx(5.0)
    assert second["worst_case_expected_regret_chips"] == pytest.approx(first["worst_case_expected_regret_chips"])
    assert sorted(first["candidate_weights"].values()) == pytest.approx(sorted(second["candidate_weights"].values()))


def test_degenerate_equivalent_candidates_have_deterministic_solution():
    matrix = {"z": {"m0": 1.0, "m1": 2.0}, "a": {"m0": 1.0, "m1": 2.0}}
    result = solve_mixed_minimax_regret(matrix)
    assert result["worst_case_expected_regret_chips"] == 0.0
    assert result["candidate_weights"] == {"a": 0.0, "z": 1.0}
    assert result["equivalent_candidate_groups"] == [["a", "z"]]


def test_positive_scaling_preserves_weights_and_scales_regret():
    matrix = {"a": {"m0": 2.0, "m1": -1.0}, "b": {"m0": 0.0, "m1": 3.0}, "c": {"m0": 1.0, "m1": 1.0}}
    base = solve_mixed_minimax_regret(matrix)
    scaled = solve_mixed_minimax_regret({c: {m: value * 7.0 for m, value in row.items()} for c, row in matrix.items()})
    assert scaled["candidate_weights"] == pytest.approx(base["candidate_weights"])
    assert scaled["worst_case_expected_regret_chips"] == pytest.approx(7.0 * base["worst_case_expected_regret_chips"])


def test_large_scale_pivot_regression_keeps_the_mixed_vertex():
    # This input used to lose the nonsingular mixed vertex during elimination.
    matrix = {"a": {"x": 0.0, "y": 1e7}, "b": {"x": 1e7, "y": 0.0}}
    result = solve_mixed_minimax_regret(matrix)
    assert result["candidate_weights"] == pytest.approx({"a": 0.5, "b": 0.5})
    assert result["worst_case_expected_regret_chips"] == pytest.approx(5e6)


def test_twelve_by_twelve_worst_case_exceeds_combined_vertex_budget():
    matrix = {
        f"c{candidate:02d}": {
            f"m{model:02d}": float(candidate == model)
            for model in range(12)
        }
        for candidate in range(12)
    }
    with pytest.raises(ValueError, match="measured work budget"):
        solve_mixed_minimax_regret(matrix)


def test_svg_has_distinct_candidate_colors_and_an_escaped_legend(tmp_path):
    matrix = {
        "<policy>": {"m0": 1.0, "m1": 0.0, "m2": 0.0},
        "policy-b": {"m0": 0.0, "m1": 1.0, "m2": 0.0},
        "policy-c": {"m0": 0.0, "m1": 0.0, "m2": 1.0},
        "policy-d": {"m0": 0.5, "m1": 0.25, "m2": 0.0},
        "policy-e": {"m0": 0.0, "m1": 0.5, "m2": 0.25},
    }
    result = solve_mixed_minimax_regret(matrix)
    write_outputs(result, tmp_path)
    svg = ET.parse(tmp_path / "mixed-minimax-regret-v1.svg").getroot()
    namespace = {"svg": "http://www.w3.org/2000/svg"}
    rects = svg.findall("svg:rect", namespace)
    fills = {rect.attrib["fill"] for rect in rects}
    candidate_colors = fills - {"white", "#222222"}
    assert len(candidate_colors) == len(matrix)
    labels = [node.text for node in svg.findall("svg:text", namespace)]
    assert "<policy>" in labels
    assert "mixed policy" in labels


def test_extreme_positive_rescaling_and_negative_ev_preserve_solution():
    matrix = {"a": {"m0": -2.0, "m1": -1.0},
              "b": {"m0": -1.0, "m1": -2.0}}
    baseline = solve_mixed_minimax_regret(matrix)
    assert baseline["candidate_weights"] == pytest.approx({"a": 0.5, "b": 0.5})
    for scale in (1e-300, 1e300):
        result = solve_mixed_minimax_regret({
            candidate: {model: value * scale for model, value in row.items()}
            for candidate, row in matrix.items()
        })
        assert result["candidate_weights"] == pytest.approx(baseline["candidate_weights"])
        assert result["worst_case_expected_regret_chips"] == pytest.approx(
            scale * baseline["worst_case_expected_regret_chips"], rel=1e-12, abs=0.0
        )


def test_finite_input_subtraction_overflow_is_rejected():
    matrix = {"a": {"m0": 1e308, "m1": -1e308},
              "b": {"m0": -1e308, "m1": 1e308}}
    with pytest.raises(ValueError, match="outside the finite chip range"):
        solve_mixed_minimax_regret(matrix)


def test_tiny_strict_improvement_and_dominated_candidate_are_preserved():
    tiny = solve_mixed_minimax_regret({"best": {"m": 0.0}, "worse": {"m": -1e-12}})
    assert tiny["candidate_weights"] == {"best": 1.0, "worse": 0.0}
    dominated = solve_mixed_minimax_regret({
        "best": {"m0": 1e-12, "m1": 1e-12},
        "worse": {"m0": 0.0, "m1": 0.0},
    })
    assert dominated["candidate_weights"] == {"best": 1.0, "worse": 0.0}
    assert dominated["support"] == ["best"]


def test_rejects_missing_models_nonfinite_and_oversized_matrix():
    with pytest.raises(ValueError, match="exactly the declared"):
        solve_mixed_minimax_regret({"a": {"m0": 1.0}, "b": {"m0": 2.0, "m1": 3.0}})
    with pytest.raises(ValueError, match="finite"):
        solve_mixed_minimax_regret({"a": {"m0": float("nan")}})
    too_many = {f"c{i}": {"m0": float(i)} for i in range(13)}
    with pytest.raises(ValueError, match="bounded"):
        solve_mixed_minimax_regret(too_many)


def test_column_shifts_duplicate_models_negative_values_and_simplex_feasibility():
    matrix = {
        "a": {"m0": -4.0, "m1": 1.0},
        "b": {"m0": 0.0, "m1": -2.0},
        "dominated": {"m0": -5.0, "m1": -3.0},
    }
    base = solve_mixed_minimax_regret(matrix)
    shifted = {candidate: {"m0": value["m0"] + 100.0,
                           "m1": value["m1"] - 31.0}
               for candidate, value in matrix.items()}
    result = solve_mixed_minimax_regret(shifted)
    assert result["candidate_weights"] == pytest.approx(base["candidate_weights"])
    assert sum(result["candidate_weights"].values()) == pytest.approx(1.0)
    assert all(weight >= 0.0 for weight in result["candidate_weights"].values())
    assert result["candidate_weights"]["dominated"] == 0.0
    duplicated_model = {candidate: {"m0": row["m0"], "m0-copy": row["m0"],
                                    "m1": row["m1"]}
                        for candidate, row in matrix.items()}
    duplicate_result = solve_mixed_minimax_regret(duplicated_model)
    assert duplicate_result["worst_case_expected_regret_chips"] == pytest.approx(
        base["worst_case_expected_regret_chips"]
    )


def test_candidate_expansion_recomputes_each_model_reference_envelope():
    small = {"a": {"m0": 0.0, "m1": 10.0},
             "b": {"m0": 10.0, "m1": 0.0}}
    expanded = {**small, "c": {"m0": 12.0, "m1": 12.0}}
    old = solve_mixed_minimax_regret(small)
    new = solve_mixed_minimax_regret(expanded)
    assert old["per_model_best_candidate_ev_chips"] != new["per_model_best_candidate_ev_chips"]
    assert new["worst_case_expected_regret_chips"] == pytest.approx(0.0)
