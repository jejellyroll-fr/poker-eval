from __future__ import annotations

import re
import sys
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
    assert result["source_artifact"]["path"] == str(artifact)


def test_historical_loader_rejects_changed_artifact_bytes(tmp_path):
    artifact = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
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
    assert ">mixed</text>" in svg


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
    too_many = {
        f"c{i}": {f"m{j}": 1.0 for j in range(12)}
        for i in range(13)
    }
    with pytest.raises(ValueError, match="limit is"):
        solve_mixed_minimax_regret(too_many)
    with pytest.raises(ValueError, match="finite float range"):
        solve_mixed_minimax_regret({"a": {"m0": 10**400}})
