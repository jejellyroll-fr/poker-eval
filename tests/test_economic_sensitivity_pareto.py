from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from economic_sensitivity_pareto import analyze_sensitivity, write_report
from mixed_minimax_regret import solve_mixed_minimax_regret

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


def test_rejects_minimax_weights_mutated_under_valid_matrix_binding(tmp_path):
    changed = json.loads(MINIMAX.read_text(encoding="utf-8"))
    changed["candidate_weights"] = {candidate: float(candidate == "certified_transfer")
                                    for candidate in changed["candidate_ids"]}
    path = tmp_path / "mutated-weights.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="regret certificate"):
        analyze_sensitivity(MATRIX, path, SCENARIOS)


def test_rejects_matrix_rows_with_extra_model_ids(tmp_path):
    changed = json.loads(MATRIX.read_text(encoding="utf-8"))
    first = next(iter(changed["candidate_ev_by_model_chips"]))
    changed["candidate_ev_by_model_chips"][first]["unregistered_model"] = 1.0
    path = tmp_path / "extra-model.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="exact supported model IDs"):
        analyze_sensitivity(path, MINIMAX, SCENARIOS)


def test_labels_break_even_hash_as_unverified_scenario_declaration():
    report = analyze_sensitivity(MATRIX, MINIMAX, SCENARIOS)
    assert "break_even_report_sha256_declared_unverified" in report["source_artifacts"]
    assert "break_even_report_sha256" not in report["source_artifacts"]


def test_svg_uses_numeric_scenario_weights_and_excludes_named_priors(tmp_path):
    report = analyze_sensitivity(MATRIX, MINIMAX, SCENARIOS)
    report["opponent_model_priors"]["custom_solver_passive_p_0.9"] = {
        model: (0.1 if model == report["two_model_crossing"]["solver_model_id"] else
                0.9 if model == report["two_model_crossing"]["passive_model_id"] else 0.0)
        for model in report["opponent_model_priors"]["uniform_declared_model_ids"]
    }
    report["expected_ev_chips_by_prior_and_policy_mixture"]["custom_solver_passive_p_0.9"] = {
        policy: 0.0 for policy in report["candidate_policy_mixtures"]
    }
    report["best_mixtures_and_regret_by_prior"]["custom_solver_passive_p_0.9"] = {
        "best_ev_chips": 0.0, "best_mixtures": [],
        "regret_from_best_by_mixture_chips": {policy: 0.0 for policy in report["candidate_policy_mixtures"]},
    }
    write_report(report, tmp_path)
    svg = (tmp_path / "economic-sensitivity-pareto-v1.svg").read_text(encoding="utf-8")
    polyline = re.search(r'<polyline points="([^"]+)"', svg)
    assert polyline is not None
    x_values = [float(point.split(",")[0]) for point in polyline.group(1).split()]
    plot_left, plot_right = 65.0, 900.0 - 65.0 - 245.0
    expected = [plot_left + p * (plot_right - plot_left) for p in
                (0.0, 0.25, 0.5, 0.576691851511854, 0.75, 1.0)]
    assert x_values == pytest.approx(expected, abs=0.01)
    assert "p=0.25" in svg and "p=0.50" in svg and "p=0.75" in svg
    assert "custom_solver_passive_p_0.9" not in svg
    assert "— historical_mixed_minimax_regret" in svg


def test_rejects_nonfinite_or_bad_prior_scenario(tmp_path):
    changed = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    changed["opponent_priors"]["uniform_declared_model_ids"]["target_solver_seat0"] = float("nan")
    path = tmp_path / "scenarios.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="finite"):
        analyze_sensitivity(MATRIX, MINIMAX, path)


def _synthetic_inputs(tmp_path, matrix, *, weights=None, scenario_overrides=None):
    """Matrix, v1-schema minimax report and scenario bound to each other."""
    matrix_path = tmp_path / "matrix.json"
    matrix_path.write_text(json.dumps({"schema": "pe-finite-opponent-robustness/v1",
                                       "candidate_ev_by_model_chips": matrix}), encoding="utf-8")
    report = solve_mixed_minimax_regret(matrix)
    report["schema"] = "pe-mixed-minimax-regret/v1"
    report["source_artifact"] = {"sha256": hashlib.sha256(matrix_path.read_bytes()).hexdigest()}
    if weights is not None:
        models = report["opponent_model_ids"]
        best = {m: max(row[m] for row in matrix.values()) for m in models}
        regrets = {m: best[m] - sum(weights[c] * matrix[c][m] for c in matrix) for m in models}
        report.update(candidate_weights=weights, expected_regret_by_model_chips=regrets,
                      worst_case_expected_regret_chips=max(regrets.values()))
    minimax_path = tmp_path / "minimax.json"
    minimax_path.write_text(json.dumps(report), encoding="utf-8")
    a = matrix["certified_transfer"]
    b = matrix["target_category_argmax"]
    d0 = a["s"] - b["s"]
    scenario = {"schema": "pe-economic-sensitivity-scenarios/v1",
                "opponent_priors": {"uniform": {m: 1 / len(a) for m in a}},
                "two_model_passive_weights": [0.0, 1.0],
                "solver_model_id": "s", "passive_model_id": "p",
                "break_even_reference": {"passive_weight": -d0 / ((a["p"] - b["p"]) - d0),
                                         "report_sha256": "0" * 64}}
    scenario.update(scenario_overrides or {})
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
    return matrix_path, minimax_path, scenario_path


def _two_candidates(shared=0.0, solver_gap=3.0):
    return {"certified_transfer": {"s": 0.0, "p": 10.0, "t": shared},
            "target_category_argmax": {"s": solver_gap, "p": 0.0, "t": shared}}


def test_rejects_self_consistent_but_suboptimal_minimax_weights(tmp_path):
    inputs = _synthetic_inputs(
        tmp_path, _two_candidates(),
        weights={"certified_transfer": 1.0, "target_category_argmax": 0.0},
    )
    with pytest.raises(ValueError, match="not a minimax-regret optimum"):
        analyze_sensitivity(*inputs)


def test_mixture_dominance_ignores_weight_rounding_noise(tmp_path):
    # Both mixed candidates have the same value under model t; a float convex
    # combination lands 1.2e-7 chips below it and used to hide the dominance.
    shared = 987654321.987
    matrix = _two_candidates(shared, solver_gap=13.0)
    matrix["lesser"] = {"s": 0.5, "p": 1.0, "t": shared}
    report = analyze_sensitivity(*_synthetic_inputs(tmp_path, matrix))
    assert "lesser" not in report["pareto_frontier_mixtures"]
    assert report["dominated_by"]["lesser"] == ["historical_mixed_minimax_regret"]
    assert report["per_model_ev_vectors_chips"]["historical_mixed_minimax_regret"]["t"] == shared


def test_scenario_prior_cannot_be_overwritten_by_a_generated_name(tmp_path):
    inputs = _synthetic_inputs(tmp_path, _two_candidates(), scenario_overrides={
        "opponent_priors": {"solver_passive_p_1": {"s": 1.0, "p": 0.0, "t": 0.0}},
    })
    with pytest.raises(ValueError, match="collides"):
        analyze_sensitivity(*inputs)


def test_report_escapes_untrusted_policy_and_prior_names(tmp_path):
    matrix = _two_candidates()
    matrix["<script>x|y</script>"] = {"s": -1.0, "p": -1.0, "t": -1.0}
    inputs = _synthetic_inputs(tmp_path, matrix, scenario_overrides={
        "opponent_priors": {"<b>|prior</b>": {"s": 1.0, "p": 0.0, "t": 0.0}},
    })
    write_report(analyze_sensitivity(*inputs), tmp_path / "out")
    svg = (tmp_path / "out/economic-sensitivity-pareto-v1.svg").read_text(encoding="utf-8")
    markdown = (tmp_path / "out/economic-sensitivity-pareto-v1.md").read_text(encoding="utf-8")
    ElementTree.fromstring(svg)
    assert "<script>" not in svg and "&lt;script&gt;" in svg
    assert "<script>" not in markdown and "<b>" not in markdown
    assert "&lt;b&gt;\\|prior&lt;/b&gt;" in markdown


def test_distinct_sensitivity_points_get_collision_free_ids(tmp_path):
    changed = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    changed["two_model_passive_weights"] = [0.1, 0.10000000000001]
    path = tmp_path / "colliding-scenario-names.json"
    path.write_text(json.dumps(changed), encoding="utf-8")

    report = analyze_sensitivity(MATRIX, MINIMAX, path)
    generated = report["two_model_sensitivity_prior_ids"]
    assert len(generated) == 2
    assert generated[0] != generated[1]
    assert all(name in report["opponent_model_priors"] for name in generated)


def test_svg_escapes_untrusted_policy_ids(tmp_path):
    report = analyze_sensitivity(MATRIX, MINIMAX, SCENARIOS)
    policy_id = "</text><script>alert(1)</script><text>"
    report["candidate_policy_mixtures"][policy_id] = next(iter(report["candidate_policy_mixtures"].values()))
    for prior, values in report["expected_ev_chips_by_prior_and_policy_mixture"].items():
        values[policy_id] = 0.0
        ranking = report["best_mixtures_and_regret_by_prior"][prior]
        ranking["regret_from_best_by_mixture_chips"][policy_id] = ranking["best_ev_chips"]
    write_report(report, tmp_path)
    svg = (tmp_path / "economic-sensitivity-pareto-v1.svg").read_text(encoding="utf-8")
    assert "<script>" not in svg
    assert "&lt;/text&gt;&lt;script&gt;alert(1)&lt;/script&gt;&lt;text&gt;" in svg


@pytest.mark.parametrize("reserved", [
    "historical_mixed_minimax_regret",
    "global_safety_optimum",
    "restricted_two_policy_optimum",
])
def test_rejects_pure_policy_ids_reserved_for_computed_policies(tmp_path, reserved):
    # The third pure policy is the actual solver optimum. Previously the
    # historical mixed-policy key could overwrite it and report 10 instead of 12.
    matrix = {
        "certified_transfer": {"s": 0.0, "p": 10.0},
        "target_category_argmax": {"s": 10.0, "p": 0.0},
        reserved: {"s": 12.0, "p": -2.0},
    }
    inputs = _synthetic_inputs(tmp_path, matrix)
    with pytest.raises(ValueError, match="collide with reserved derived policy IDs"):
        analyze_sensitivity(*inputs)


def test_pure_optimum_and_regret_envelope_are_preserved_with_nonreserved_id(tmp_path):
    matrix = {
        "certified_transfer": {"s": 0.0, "p": 10.0},
        "target_category_argmax": {"s": 10.0, "p": 0.0},
        "third_pure_policy": {"s": 12.0, "p": -2.0},
    }
    report = analyze_sensitivity(*_synthetic_inputs(tmp_path, matrix))
    assert set(report["candidate_policy_mixtures"]) == set(matrix) | {"historical_mixed_minimax_regret"}
    solver = report["best_mixtures_and_regret_by_prior"]["solver_passive_p_0"]
    assert solver["best_ev_chips"] == 12.0
    assert "third_pure_policy" in solver["best_mixtures"]
    assert solver["regret_from_best_by_mixture_chips"]["target_category_argmax"] == 2.0
    assert "third_pure_policy" in report["pareto_frontier_mixtures"]
    for prior, values in report["expected_ev_chips_by_prior_and_policy_mixture"].items():
        best = report["best_mixtures_and_regret_by_prior"][prior]["best_ev_chips"]
        assert best == pytest.approx(max(values.values()))
        for policy, value in values.items():
            assert report["best_mixtures_and_regret_by_prior"][prior]["regret_from_best_by_mixture_chips"][policy] == pytest.approx(best - value)


def test_duplicate_json_keys_are_rejected_before_policy_or_model_loss(tmp_path):
    inputs = _synthetic_inputs(tmp_path, _two_candidates())
    path = inputs[0]
    raw = path.read_text(encoding="utf-8")
    raw = raw.replace('"certified_transfer": {', '"certified_transfer": {"s": 99}, "certified_transfer": {', 1)
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON key.*certified_transfer"):
        analyze_sensitivity(*inputs)


def test_input_permutations_preserve_policy_prior_and_export_identities(tmp_path):
    import csv

    matrix = {
        "certified_transfer": {"s": 0.0, "p": 10.0, "t": 1.0},
        "target_category_argmax": {"s": 10.0, "p": 0.0, "t": 1.0},
        "third_pure_policy": {"s": 12.0, "p": -2.0, "t": 1.0},
    }
    priors = {"named_z": {"s": 0.5, "p": 0.5, "t": 0.0},
              "named_a": {"s": 1.0, "p": 0.0, "t": 0.0}}
    points = [0.1, 0.10000000000001, 1.0, 0.0]
    first_dir, second_dir = tmp_path / "first", tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first = analyze_sensitivity(*_synthetic_inputs(first_dir, matrix, scenario_overrides={
        "opponent_priors": priors, "two_model_passive_weights": points,
    }))
    reverse_matrix = {k: dict(reversed(list(v.items()))) for k, v in reversed(list(matrix.items()))}
    second = analyze_sensitivity(*_synthetic_inputs(second_dir, reverse_matrix, scenario_overrides={
        "opponent_priors": dict(reversed(list(priors.items()))),
        "two_model_passive_weights": list(reversed(points)),
    }))
    # Source byte hashes and paths intentionally differ after reordering.
    assert {k: v for k, v in first.items() if k != "source_artifacts"} == {
        k: v for k, v in second.items() if k != "source_artifacts"}
    outputs = []
    for result, directory in ((first, first_dir), (second, second_dir)):
        out = directory / "out"
        write_report(result, out)
        with (out / "economic-sensitivity-pareto-v1.csv").open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        assert {row["hero_policy_mixture"] for row in rows} == set(result["candidate_policy_mixtures"])
        assert {row["opponent_prior"] for row in rows} == set(result["opponent_model_priors"])
        outputs.append((rows, (out / "economic-sensitivity-pareto-v1.svg").read_text(encoding="utf-8")))
    assert outputs[0] == outputs[1]


def test_outside_domain_reference_is_not_a_feasible_probability(tmp_path):
    matrix = {
        "certified_transfer": {"s": 0.0, "p": 2.0},
        "target_category_argmax": {"s": 2.0, "p": 3.0},
    }
    inputs = _synthetic_inputs(tmp_path, matrix)
    with pytest.raises(ValueError, match="feasible crossing"):
        analyze_sensitivity(*inputs)


@pytest.mark.parametrize(("matrix", "probability", "status"), [
    ({"certified_transfer": {"s": 0.0, "p": 3.0},
      "target_category_argmax": {"s": 0.0, "p": 0.0}}, 0.0, "AT_ZERO"),
    ({"certified_transfer": {"s": 0.0, "p": 0.0},
      "target_category_argmax": {"s": 3.0, "p": 0.0}}, 1.0, "AT_ONE"),
])
def test_feasible_endpoint_reference_is_reported(tmp_path, matrix, probability, status):
    report = analyze_sensitivity(*_synthetic_inputs(tmp_path, matrix))
    assert report["two_model_crossing"]["passive_weight"] == probability
    assert report["two_model_crossing"]["feasible_probability_crossing"] == probability
    assert report["two_model_crossing"]["crossing_status"] == status


def test_equal_pure_vectors_remain_distinct_pareto_candidates(tmp_path):
    matrix = _two_candidates()
    matrix["equal_to_transfer"] = dict(matrix["certified_transfer"])
    report = analyze_sensitivity(*_synthetic_inputs(tmp_path, matrix))
    assert {"certified_transfer", "equal_to_transfer"} <= set(report["pareto_frontier_mixtures"])
    assert "equal_to_transfer" not in report["dominated_by"]
    assert "certified_transfer" not in report["dominated_by"]


def test_csv_preserves_exact_regret_when_ev_rounds_to_same_float(tmp_path):
    import csv

    matrix = {
        "certified_transfer": {"s": 1e16, "p": 1e16 + 2},
        "target_category_argmax": {"s": 1e16 + 2, "p": 1e16},
    }
    result = analyze_sensitivity(*_synthetic_inputs(tmp_path, matrix))
    write_report(result, tmp_path / "out")
    with (tmp_path / "out/economic-sensitivity-pareto-v1.csv").open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    row = next(r for r in rows if r["opponent_prior"] == "solver_passive_p_0"
               and r["hero_policy_mixture"] == "historical_mixed_minimax_regret")
    assert float(row["regret_from_best_chips"]) == pytest.approx(1.0)


def test_source_references_do_not_capture_checkout_paths(tmp_path):
    report = analyze_sensitivity(MATRIX, MINIMAX, SCENARIOS)
    for name in ("opponent_matrix", "mixed_minimax_report", "scenario_file"):
        reference = report["source_artifacts"][name]
        assert not Path(reference["path"]).is_absolute()
        assert reference["path_scope"] in {"repository_relative", "external_filename_only"}
    from economic_sensitivity_pareto import _source_reference
    external = _source_reference(tmp_path / "input.json", b"example")
    assert external["path"] == "input.json"
    assert external["path_scope"] == "external_filename_only"
