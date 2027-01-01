from __future__ import annotations

import itertools
import random
import re
import sys
import xml.etree.ElementTree as ET
from fractions import Fraction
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
    results = ROOT / "research/strategy_generalization/results"
    current_artifact = results / "opponent-robustness-v1.json"
    historical_artifact = results / (
        "opponent-robustness-v1-historical-"
        "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json"
    )
    artifact = historical_artifact if historical_artifact.exists() else current_artifact
    result, source_sha = load_historical_matrix(artifact)
    assert source_sha == result["source_artifact"]["sha256"]
    assert result["matrix_revision"] == "historical-opponent-robustness-v1"
    assert result["candidate_weights"]["target_solver"] == 0.0
    assert result["candidate_weights"]["target_category_argmax"] == pytest.approx(0.6166706833270913, abs=1e-12)
    assert result["candidate_weights"]["certified_transfer"] == pytest.approx(0.3833293166729087, abs=1e-12)
    assert result["worst_case_expected_regret_chips"] == pytest.approx(0.9572201651644398, abs=1e-12)
    assert result["regret_improvement_vs_best_pure_fraction"] == pytest.approx(0.3833293166729087, abs=1e-12)
    assert max(result["expected_regret_by_model_chips"].values()) == pytest.approx(result["worst_case_expected_regret_chips"])
    assert result["historical_ranking_diagnostics"]["strict_reversals_across_declared_model_ids"] == 12
    assert result["historical_ranking_diagnostics"]["strict_reversals_after_excluding_duplicate_model_id"] == 11
    assert result["source_artifact"]["path"] == artifact.relative_to(ROOT).as_posix()
    assert result["source_artifact"]["path_scope"] == "repository"


def test_historical_loader_rejects_changed_artifact_bytes(tmp_path):
    artifact = ROOT / (
        "research/strategy_generalization/results/opponent-robustness-v1-historical-"
        "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8.json"
    )
    changed = tmp_path / "changed.json"
    changed.write_bytes(artifact.read_bytes() + b" ")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_historical_matrix(changed)


def test_generated_svg_and_markdown_escape_and_label_artifact_ids(tmp_path):
    result = solve_mixed_minimax_regret({
        "<candidate|one>": {"m|<script>alert(1)</script>": 1.0},
        "other": {"m|<script>alert(1)</script>": 0.0},
    })
    write_outputs(result, tmp_path)
    svg = (tmp_path / "mixed-minimax-regret-v2.svg").read_text(encoding="utf-8")
    markdown = (tmp_path / "mixed-minimax-regret-v2.md").read_text(encoding="utf-8")
    assert "&lt;candidate|one&gt;" in svg
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in svg
    assert "<script>alert(1)</script>" not in svg
    assert "&lt;candidate\\|one&gt;" in markdown
    assert "m\\|&lt;script&gt;alert(1)&lt;/script&gt;" in markdown


def test_svg_legend_distinguishes_more_than_four_candidates(tmp_path):
    result = solve_mixed_minimax_regret({
        f"candidate-{index}": {"m0": float(index)} for index in range(7)
    })
    write_outputs(result, tmp_path)
    svg = (tmp_path / "mixed-minimax-regret-v2.svg").read_text(encoding="utf-8")
    legend_colors = re.findall(
        r'<rect x="[^"]+" y="[^"]+" width="10" height="10" fill="(#[0-9a-f]{6})"/>', svg
    )
    assert len(legend_colors) == 8
    assert len(set(legend_colors)) == 8
    assert all(f"candidate-{index}" in svg for index in range(7))
    assert ">mixed policy</text>" in svg


def test_insertion_order_and_candidate_renaming_do_not_change_objective():
    matrix = {"a": {"m0": 0.0, "m1": 10.0}, "b": {"m0": 10.0, "m1": 0.0}}
    first = solve_mixed_minimax_regret(matrix)
    reversed_input = {"renamed-b": dict(reversed(list(matrix["b"].items()))),
                      "renamed-a": dict(reversed(list(matrix["a"].items())))}
    second = solve_mixed_minimax_regret(reversed_input)
    assert first["worst_case_expected_regret_chips"] == pytest.approx(5.0)
    assert second["worst_case_expected_regret_chips"] == pytest.approx(first["worst_case_expected_regret_chips"])
    assert sorted(first["candidate_weights"].values()) == pytest.approx(sorted(second["candidate_weights"].values()))
    permuted_models = solve_mixed_minimax_regret(
        {candidate: dict(reversed(list(row.items())))
         for candidate, row in reversed(list(matrix.items()))}
    )
    assert permuted_models["candidate_weights"] == pytest.approx(first["candidate_weights"])


def test_degenerate_equivalent_candidates_have_deterministic_solution():
    matrix = {"z": {"m0": 1.0, "m1": 2.0}, "a": {"m0": 1.0, "m1": 2.0}}
    result = solve_mixed_minimax_regret(matrix)
    assert result["worst_case_expected_regret_chips"] == 0.0
    assert result["candidate_weights"] == {"a": 0.0, "z": 1.0}
    assert result["finite_ev_equivalence_classes"] == [["a", "z"]]
    assert result["equivalent_candidate_groups"] == [["a", "z"]]
    assert result["support"] == ["z"]


def test_positive_scaling_preserves_weights_and_scales_regret():
    matrix = {"a": {"m0": 2.0, "m1": -1.0}, "b": {"m0": 0.0, "m1": 3.0}, "c": {"m0": 1.0, "m1": 1.0}}
    base = solve_mixed_minimax_regret(matrix)
    scaled = solve_mixed_minimax_regret({c: {m: value * 7.0 for m, value in row.items()} for c, row in matrix.items()})
    assert scaled["candidate_weights"] == pytest.approx(base["candidate_weights"])
    assert scaled["worst_case_expected_regret_chips"] == pytest.approx(7.0 * base["worst_case_expected_regret_chips"])


def test_reviewed_two_million_chip_crossing_game_keeps_mixed_vertex():
    result = solve_mixed_minimax_regret({
        "a": {"x": 0.0, "y": 2_000_000.0},
        "b": {"x": 2_000_000.0, "y": 0.0},
    })
    assert result["candidate_weights"] == pytest.approx({"a": 0.5, "b": 0.5})
    assert result["worst_case_expected_regret_chips"] == pytest.approx(1_000_000.0)
    assert result["active_worst_case_models"] == ["x", "y"]


def test_scale_aware_solution_preserves_mixture_for_tiny_and_large_chip_units():
    matrix = {
        "a": {"m0": 2.0, "m1": -1.0},
        "b": {"m0": -1.0, "m1": 2.0},
        "c": {"m0": 0.0, "m1": 0.0},
    }
    base = solve_mixed_minimax_regret(matrix)
    assert base["candidate_weights"] == pytest.approx({"a": 0.5, "b": 0.5, "c": 0.0})
    for scale in (1e-14, 1e-300, 1e15, 1e300):
        scaled = solve_mixed_minimax_regret({
            candidate: {model: value * scale for model, value in row.items()}
            for candidate, row in matrix.items()
        })
        assert scaled["candidate_weights"] == pytest.approx(base["candidate_weights"])
        assert scaled["worst_case_expected_regret_chips"] == pytest.approx(
            scale * base["worst_case_expected_regret_chips"], rel=1e-12, abs=0.0
        )


def test_dominated_near_tie_is_excluded_and_support_matches_positive_weights():
    result = solve_mixed_minimax_regret({
        "a_good": {"m0": 1e-12, "m1": 1e-12},
        "z_bad": {"m0": 0.0, "m1": 0.0},
    })
    assert result["candidate_weights"] == {"a_good": 1.0, "z_bad": 0.0}
    assert result["support"] == ["a_good"]
    assert result["strictly_dominated_candidates_excluded"] == ["z_bad"]


def test_weak_dominance_with_tied_model_is_not_reported_as_strict():
    result = solve_mixed_minimax_regret({
        "best": {"m0": 2.0, "m1": 1.0},
        "weak": {"m0": 1.0, "m1": 1.0},
        "strict": {"m0": 0.0, "m1": 0.0},
    })
    assert result["weakly_dominated_candidates_excluded"] == ["strict", "weak"]
    assert result["strictly_dominated_candidates_excluded"] == ["strict"]
    assert result["candidate_weights"] == {"best": 1.0, "strict": 0.0, "weak": 0.0}


def test_duplicate_columns_and_constant_column_shifts_preserve_solution():
    matrix = {
        "a": {"m0": -2.0, "m1": 1.0},
        "b": {"m0": 1.0, "m1": -2.0},
        "c": {"m0": 0.0, "m1": 0.0},
    }
    baseline = solve_mixed_minimax_regret(matrix)
    duplicate = solve_mixed_minimax_regret({
        candidate: {**row, "m2": row["m0"]} for candidate, row in matrix.items()
    })
    shifted = solve_mixed_minimax_regret({
        candidate: {"m0": row["m0"] + 1000.0, "m1": row["m1"] - 2000.0}
        for candidate, row in matrix.items()
    })
    assert duplicate["candidate_weights"] == pytest.approx(baseline["candidate_weights"])
    assert shifted["candidate_weights"] == pytest.approx(baseline["candidate_weights"])
    assert shifted["worst_case_expected_regret_chips"] == pytest.approx(
        baseline["worst_case_expected_regret_chips"]
    )


def test_finite_input_range_overflow_fails_explicitly_without_inf_or_nan():
    matrix = {
        "a": {"m0": 1e308, "m1": -1e308},
        "b": {"m0": -1e308, "m1": 1e308},
    }
    with pytest.raises(ValueError, match="outside the finite chip range"):
        solve_mixed_minimax_regret(matrix)


def test_vertex_budget_supports_eleven_candidates_and_nine_models():
    models = [f"m{i}" for i in range(9)]
    matrix = {candidate: {model: 0.0 for model in models}
              for candidate in ("a", "b", "c")}
    for candidate, model in zip(("a", "b", "c"), models[:3]):
        matrix[candidate][model] = 1.0
    matrix.update({f"dominated-{i}": {model: -1.0 for model in models}
                   for i in range(8)})
    result = solve_mixed_minimax_regret(matrix)
    assert len(result["candidate_ids"]) == 11
    assert len(result["opponent_model_ids"]) == 9
    assert [result["candidate_weights"][candidate] for candidate in ("a", "b", "c")] == pytest.approx(
        [1.0 / 3.0] * 3
    )
    assert result["support"] == ["a", "b", "c"]
    assert len(result["strictly_dominated_candidates_excluded"]) == 8
    assert result["enumerated_vertex_systems"] == 195
    assert result["worst_case_expected_regret_chips"] == pytest.approx(2.0 / 3.0)


def test_rejects_missing_models_nonfinite_and_enumeration_over_budget():
    with pytest.raises(ValueError, match="exactly the declared"):
        solve_mixed_minimax_regret({"a": {"m0": 1.0}, "b": {"m0": 2.0, "m1": 3.0}})
    with pytest.raises(ValueError, match="finite"):
        solve_mixed_minimax_regret({"a": {"m0": float("nan")}})
    over_budget = {f"c{i:02d}": {f"m{j:02d}": float(i == j) for j in range(12)} for i in range(12)}
    with pytest.raises(ValueError, match="measured work budget"):
        solve_mixed_minimax_regret(over_budget)
    with pytest.raises(ValueError, match="bounded"):
        solve_mixed_minimax_regret({f"c{i}": {"m0": float(i)} for i in range(13)})
    with pytest.raises(ValueError, match="finite float range"):
        solve_mixed_minimax_regret({"a": {"m0": 10**400}})


def _exact_solve(rows, rhs):
    n = len(rhs)
    table = [[Fraction(v) for v in row] + [Fraction(rhs[i])] for i, row in enumerate(rows)]
    for column in range(n):
        pivot = next((r for r in range(column, n) if table[r][column]), None)
        if pivot is None:
            return None
        table[column], table[pivot] = table[pivot], table[column]
        table[column] = [v / table[column][column] for v in table[column]]
        for r in range(n):
            if r != column and table[r][column]:
                table[r] = [a - table[r][column] * b for a, b in zip(table[r], table[column])]
    return [table[r][n] for r in range(n)]


def _exact_regrets(matrix):
    models = sorted(next(iter(matrix.values())))
    best = {m: max(Fraction(row[m]) for row in matrix.values()) for m in models}
    return models, {c: {m: best[m] - Fraction(row[m]) for m in models} for c, row in matrix.items()}


def _exact_dual_optimum(matrix):
    """max over model mixtures of the best response regret, by exact enumeration.

    Independent of the solver: any feasible model mixture bounds the minimax
    value from below, and the best vertex attains it.
    """
    models, regret = _exact_regrets(matrix)
    candidates = sorted(matrix)
    best = None
    for k in range(1, min(len(models), len(candidates)) + 1):
        for support in itertools.combinations(models, k):
            for tight in itertools.combinations(candidates, k):
                rows = [[regret[c][m] for m in support] + [-1] for c in tight]
                rows.append([1] * k + [0])
                solution = _exact_solve(rows, [0] * k + [1])
                if solution is None or any(w < 0 for w in solution[:-1]):
                    continue
                value = min(sum(w * regret[c][m] for w, m in zip(solution, support))
                            for c in candidates)
                best = value if best is None else max(best, value)
    return best


def _assert_exactly_optimal(matrix, result):
    optimum = _exact_dual_optimum(matrix)
    assert result["worst_case_expected_regret_chips"] == float(optimum)
    weights = {c: Fraction(w) for c, w in result["candidate_weights"].items()}
    assert all(w >= 0 for w in weights.values())
    total = sum(weights.values())
    assert float(total) == pytest.approx(1.0, abs=1e-12)
    models, regret = _exact_regrets(matrix)
    achieved = max(sum(weights[c] * regret[c][m] for c in matrix) for m in models) / total
    assert float(achieved) == pytest.approx(float(optimum), rel=1e-12, abs=1e-12)


@pytest.mark.parametrize("tolerances", [{}, {"abs_tol": 0.0, "rel_tol": 0.0}])
def test_dominated_outlier_does_not_change_the_optimal_mixture(tolerances):
    result = solve_mixed_minimax_regret({
        "a": {"x": 0.0, "y": 1.0},
        "b": {"x": 1.0, "y": 0.0},
        "c": {"x": -1e15, "y": -1e15},
    }, **tolerances)
    assert result["candidate_weights"] == {"a": 0.5, "b": 0.5, "c": 0.0}
    assert result["worst_case_expected_regret_chips"] == 0.5


@pytest.mark.parametrize("outlier", [
    {"x": 1.5, "y": -1e15},
    {"x": 10.0, "y": -1e15},
    {"x": 1.0000000000000002, "y": -1e300},
])
def test_non_dominated_outlier_does_not_change_the_optimal_mixture(outlier):
    matrix = {"a": {"x": 0.0, "y": 1.0}, "b": {"x": 1.0, "y": 0.0}, "c": outlier}
    _assert_exactly_optimal(matrix, solve_mixed_minimax_regret(matrix))


def test_non_dominated_outlier_keeps_the_competitive_crossing():
    result = solve_mixed_minimax_regret({
        "a": {"x": 0.0, "y": 1.0}, "b": {"x": 1.0, "y": 0.0}, "c": {"x": 1.5, "y": -1e15},
    })
    assert result["candidate_weights"] == {"a": 0.25, "b": 0.75, "c": 0.0}
    assert result["worst_case_expected_regret_chips"] == 0.75
    assert result["active_worst_case_models"] == ["x", "y"]


@pytest.mark.parametrize("matrix", [
    # A large payoff scale must not turn a clearly slack model into a binding one.
    {"a": {"x": 0.0, "y": 1e7, "z": 9999999.9998}, "b": {"x": 1e7, "y": 0.0, "z": 0.0}},
    # Nor may a dominated outlier.
    {"a": {"x": 0.0, "y": 1.0, "z": 0.0}, "b": {"x": 1.0, "y": 0.0, "z": 0.0},
     "c": {"x": -1e15, "y": -1e15, "z": -1e15}},
])
def test_only_binding_models_are_reported_active(matrix):
    result = solve_mixed_minimax_regret(matrix)
    assert result["candidate_weights"]["a"] == pytest.approx(0.5)
    assert result["active_worst_case_models"] == ["x", "y"]


def _random_matrix(rng):
    models = [f"m{i}" for i in range(rng.randint(1, 4))]
    scale = rng.choice((1.0, 1.0, 0.5, 2.0 ** -40, 2.0 ** 40, 1e-3, 1e7))
    rows = {}
    for index in range(rng.randint(1, 5)):
        rows[f"c{index}"] = {m: rng.randint(-5, 5) * scale for m in models}
    for row in list(rows.values()):
        for m in models:
            if rng.random() < 0.05:
                row[m] = rng.choice((-1e15, -1e300, 1e15))
            elif rng.random() < 0.05:
                row[m] += 2.0 ** -52
    if rng.random() < 0.2:
        rows["copy"] = dict(rows["c0"])
    if rng.random() < 0.2:
        for row in rows.values():
            row["dup"] = row["m0"]
    if rng.random() < 0.3:
        shift = float(rng.randint(-1000, 1000))
        for row in rows.values():
            row["m0"] += shift
            if "dup" in row:
                row["dup"] += shift
    return rows


def test_seeded_matrices_match_an_independent_exact_dual_bound():
    rng = random.Random(555)
    for _ in range(400):
        matrix = _random_matrix(rng)
        result = solve_mixed_minimax_regret(matrix)
        _assert_exactly_optimal(matrix, result)
        for dominated in result["strictly_dominated_candidates_excluded"]:
            assert result["candidate_weights"][dominated] == 0.0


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
    svg = ET.parse(tmp_path / "mixed-minimax-regret-v2.svg").getroot()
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


def test_active_models_stay_distinct_at_large_payoffs():
    """A slack of 1e-4 chips is not binding, however large the payoffs are."""
    result = solve_mixed_minimax_regret({
        "a": {"x": 0.0, "y": 1e7, "z": 9999999.9998},
        "b": {"x": 1e7, "y": 0.0, "z": 0.0},
    })
    assert result["candidate_weights"] == {"a": 0.5, "b": 0.5}
    assert result["active_worst_case_models"] == ["x", "y"]
