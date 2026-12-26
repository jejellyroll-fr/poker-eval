from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from economic_break_even import (
    analyze_two_model_envelope,
    load_robustness_artifact,
    pairwise_threshold,
    write_report,
)

ARTIFACT = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
SOLVER = "target_solver_seat0"
PASSIVE = "check_call_passive_seat0"


def _fixture():
    return load_robustness_artifact(ARTIFACT, SOLVER, PASSIVE)[0]


def test_checked_in_artifact_reproduces_transfer_argmax_break_even():
    result = analyze_two_model_envelope(_fixture(), SOLVER, PASSIVE)
    crossing = next(
        row for row in result["pairwise"]
        if {row["candidate_a"], row["candidate_b"]}
        == {"certified_transfer", "target_category_argmax"}
    )
    assert crossing["status"] == "UNIQUE_CROSSING"
    assert crossing["crossing_probability_model_b"] == pytest.approx(
        0.576691851511854, abs=1e-14
    )
    assert crossing["difference_at_model_a_chips"] == pytest.approx(-2.114685186667371)
    assert crossing["difference_at_model_b_chips"] == pytest.approx(1.5522388059701484)
    samples = {row["p_model_b"]: row["candidate_ev_chips"] for row in result["sampled_curve"]}
    assert samples[0.5]["certified_transfer"] - samples[0.5]["target_category_argmax"] == pytest.approx(
        -0.2812231903486122, abs=1e-12
    )
    assert samples[0.25]["certified_transfer"] - samples[0.25]["target_category_argmax"] == pytest.approx(
        -1.197954188507989, abs=1e-12
    )
    assert samples[0.75]["certified_transfer"] - samples[0.75]["target_category_argmax"] == pytest.approx(
        0.6355078078107681, abs=1e-12
    )


def test_direct_endpoint_evaluations_match_linear_mixture():
    matrix = _fixture()
    p = 0.576691851511854
    transfer = (1 - p) * matrix["certified_transfer"][SOLVER] + p * matrix["certified_transfer"][PASSIVE]
    argmax = (1 - p) * matrix["target_category_argmax"][SOLVER] + p * matrix["target_category_argmax"][PASSIVE]
    assert transfer == pytest.approx(argmax, abs=1e-13)
    for p, expected in ((0.0, -2.1146851867), (0.25, -1.1979541885),
                        (0.5, -0.2812231903), (0.75, 0.6355078078), (1.0, 1.5522388060)):
        delta = ((1 - p) * (matrix["certified_transfer"][SOLVER] - matrix["target_category_argmax"][SOLVER])
                 + p * (matrix["certified_transfer"][PASSIVE] - matrix["target_category_argmax"][PASSIVE]))
        assert delta == pytest.approx(expected, abs=5e-11)


def test_candidate_envelope_has_supported_regions_and_regret():
    result = analyze_two_model_envelope(_fixture(), SOLVER, PASSIVE)
    assert result["optimal_candidate_envelope"][0]["best_candidates"] == ["target_category_argmax"]
    assert result["optimal_candidate_envelope"][-1]["best_candidates"] == ["certified_transfer"]
    assert len(result["optimal_candidate_envelope"]) == 2
    assert result["optimal_candidate_envelope"][1]["p_interval"] == pytest.approx(
        [0.576691851511854, 1.0], abs=1e-14
    )
    assert result["candidate_summary"]["target_solver"]["worst_case_ev_chips"] == pytest.approx(
        min(9.313839388977703, 22.11131190627383)
    )
    assert all(row["maximum_regret_chips"] >= 0 for row in result["candidate_summary"].values())


def test_worst_case_ev_respects_bounded_probability_domain():
    result = analyze_two_model_envelope(
        {"candidate": {"model_a": 0.0, "model_b": 100.0}},
        "model_a", "model_b", domain=(0.25, 0.75),
    )
    assert result["candidate_summary"]["candidate"]["worst_case_ev_chips"] == pytest.approx(25.0)


def test_single_candidate_still_validates_probability_domain():
    with pytest.raises(ValueError, match="probability domain"):
        analyze_two_model_envelope(
            {"candidate": {"model_a": 0.0, "model_b": 10.0}},
            "model_a", "model_b", domain=(-1.0, 2.0),
        )


def test_boundary_winners_include_exact_interior_and_endpoint_ties():
    result = analyze_two_model_envelope(
        {"left": {"a": 1.0, "b": 0.0}, "right": {"a": 0.0, "b": 1.0}},
        "a", "b",
    )
    boundaries = {row["p_model_b"]: row["best_candidates"]
                  for row in result["boundary_best_candidates"]}
    assert boundaries[0.0] == ["left"]
    assert boundaries[0.5] == ["left", "right"]
    assert boundaries[1.0] == ["right"]

    endpoint = analyze_two_model_envelope(
        {"tie": {"a": 1.0, "b": 2.0}, "other": {"a": 1.0, "b": 1.0}},
        "a", "b",
    )
    assert endpoint["boundary_best_candidates"][0]["best_candidates"] == ["other", "tie"]


def test_duplicate_model_identifiers_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="two distinct"):
        analyze_two_model_envelope({"candidate": {"a": 1.0}}, "a", "a")
    artifact = tmp_path / "duplicate-models.json"
    artifact.write_text(json.dumps({
        "schema": "pe-finite-opponent-robustness/v1",
        "candidate_ev_by_model_chips": {"candidate": {"a": 1.0}},
    }))
    with pytest.raises(ValueError, match="two distinct"):
        load_robustness_artifact(artifact, "a", "a")


def test_incomplete_candidate_rows_are_rejected(tmp_path):
    artifact = tmp_path / "incomplete.json"
    artifact.write_text(json.dumps({
        "schema": "pe-finite-opponent-robustness/v1",
        "candidate_ev_by_model_chips": {
            "complete": {SOLVER: 1.0, PASSIVE: 2.0},
            "incomplete": {SOLVER: 3.0},
        },
    }))
    with pytest.raises(ValueError, match="incomplete.*missing"):
        load_robustness_artifact(artifact, SOLVER, PASSIVE)


def test_report_escapes_untrusted_names_for_svg_and_markdown(tmp_path):
    attack = "candidate</text><script>alert(1)</script>|row"
    matrix = {attack: {"model_a": 1.0, "model_b": 2.0}}
    result = analyze_two_model_envelope(matrix, "model_a", "model_b")
    write_report(result, matrix, tmp_path, Path("input.json"), "0" * 64)
    svg = (tmp_path / "economic-break-even-v1.svg").read_text()
    markdown = (tmp_path / "economic-break-even-v1.md").read_text()
    assert "<script>" not in svg
    assert "<script>" not in markdown
    assert "&#124;row" in markdown
    assert "&lt;script&gt;" in svg


def test_merged_envelope_recomputes_midpoint_ev_for_final_interval():
    matrix = _fixture()
    result = analyze_two_model_envelope(matrix, SOLVER, PASSIVE)
    region = next(
        row for row in result["optimal_candidate_envelope"]
        if row["best_candidates"] == ["certified_transfer"]
    )
    midpoint = sum(region["p_interval"]) / 2
    expected = ((1 - midpoint) * matrix["certified_transfer"][SOLVER]
                + midpoint * matrix["certified_transfer"][PASSIVE])
    assert region["midpoint_ev_chips"]["certified_transfer"] == pytest.approx(expected)


def test_threshold_classifies_equal_slopes_equivalence_and_no_crossing():
    assert pairwise_threshold(1, 2, 1, 2)["status"] == "EQUIVALENT"
    assert pairwise_threshold(2, 3, 1, 2)["status"] == "ALWAYS_A_BETTER"
    assert pairwise_threshold(1, 2, 2, 3)["status"] == "ALWAYS_B_BETTER"
    endpoint = pairwise_threshold(1, 2, 1, 1, domain=(0, 1))
    assert endpoint["status"] == "ENDPOINT_TIE"
    assert endpoint["crossing_probability_model_b"] == pytest.approx(0.0)


def test_threshold_respects_probability_domain_and_rejects_nonfinite_inputs():
    result = pairwise_threshold(0, 10, 5, 0, domain=(0.2, 0.3))
    assert result["status"] == "ALWAYS_B_BETTER"
    with pytest.raises(ValueError, match="probability domain"):
        pairwise_threshold(1, 2, 2, 1, domain=(-0.1, 1.0))
    with pytest.raises(ValueError, match="finite"):
        pairwise_threshold(math.nan, 2, 3, 4)


def test_equal_endpoint_values_do_not_create_spurious_crossing():
    outcome = pairwise_threshold(4, 8, 4, 2)
    assert outcome["status"] == "ENDPOINT_TIE"
    assert outcome["crossing_probability_model_b"] == pytest.approx(0.0)
    assert pairwise_threshold(None, 1.0, 0.0, 1.0)["status"] == "UNSUPPORTED"


def test_source_artifact_schema_and_requested_models_are_checked(tmp_path):
    stale = tmp_path / "stale.json"
    stale.write_text(json.dumps({"schema": "unknown", "candidate_ev_by_model_chips": {}}))
    with pytest.raises(ValueError, match="unsupported"):
        load_robustness_artifact(stale, SOLVER, PASSIVE)


def test_checked_in_fixture_has_no_implicit_population_semantics():
    result = analyze_two_model_envelope(_fixture(), SOLVER, PASSIVE)
    assert result["mixture_semantics"] == "opponent_type_sampled_once_before_hand"
    assert any("Not a VPIP" in item for item in result["limitations"])


def test_report_writer_emits_json_csv_markdown_and_plot(tmp_path):
    matrix, digest = load_robustness_artifact(ARTIFACT, SOLVER, PASSIVE)
    result = analyze_two_model_envelope(matrix, SOLVER, PASSIVE)
    write_report(result, matrix, tmp_path, ARTIFACT, digest)
    assert {path.suffix for path in tmp_path.iterdir()} == {".json", ".csv", ".md", ".svg"}
    document = json.loads((tmp_path / "economic-break-even-v1.json").read_text())
    assert document["source_artifact"]["sha256"] == digest
    assert document["boundary_best_candidates"]
    assert (tmp_path / "economic-break-even-pairwise-v1.csv").exists()


def test_magnitude_at_one_endpoint_does_not_absorb_a_difference_at_the_other():
    # a is strictly better by one chip at p=0 and far worse at p=1.
    pair = pairwise_threshold(1.0, -1e15, 0.0, 0.0)
    assert pair["status"] == "UNIQUE_CROSSING"
    assert pair["crossing_probability_model_b"] == pytest.approx(1e-15, rel=1e-9)
    mirrored = pairwise_threshold(-1e15, 1.0, 0.0, 0.0)
    assert mirrored["status"] == "UNIQUE_CROSSING"
    report = analyze_two_model_envelope(
        {"a": {"x": 1.0, "y": -1e15}, "b": {"x": 0.0, "y": 0.0}}, "x", "y",
    )
    assert report["boundary_best_candidates"][0]["best_candidates"] == ["a"]
    assert report["optimal_candidate_envelope"][0]["best_candidates"] == ["a"]
    assert report["optimal_candidate_envelope"][-1]["best_candidates"] == ["b"]


def test_differences_outside_the_float_range_are_rejected_not_misclassified():
    # The exact crossing is p=0.5; float subtraction overflows to infinity.
    with pytest.raises(ValueError, match="finite chip range"):
        pairwise_threshold(1e308, -1e308, -1e308, 1e308)
    with pytest.raises(ValueError, match="finite chip range"):
        analyze_two_model_envelope(
            {"a": {"x": 1e308, "y": -1e308}, "b": {"x": -1e308, "y": 1e308}}, "x", "y",
        )
    with pytest.raises(ValueError, match="finite number"):
        pairwise_threshold(10**400, 0.0, 0.0, 0.0)


@pytest.mark.parametrize(
    'endpoints,status,location,root,feasible',
    [
        ((0, 2, 1, 0), 'UNIQUE_CROSSING', 'INTERIOR', 1/3, 1/3),
        ((0, 2, 0, 0), 'ENDPOINT_TIE', 'AT_ZERO', 0, 0),
        ((2, 0, 0, 0), 'ENDPOINT_TIE', 'AT_ONE', 1, 1),
        ((0, 2, 2, 3), 'ALWAYS_B_BETTER', 'OUTSIDE_PROBABILITY_DOMAIN', 2, None),
        ((1, 2, 0, 0), 'ALWAYS_A_BETTER', 'OUTSIDE_PROBABILITY_DOMAIN', -1, None),
        ((1, 2, 0, 1), 'ALWAYS_A_BETTER', 'PARALLEL', None, None),
        ((1, 2, 1, 2), 'EQUIVALENT', 'IDENTICAL', None, None),
        ((None, 2, 1, 0), 'UNSUPPORTED', 'UNSUPPORTED', None, None),
    ],
)
def test_crossing_classifies_algebraic_and_feasible_domains(endpoints, status, location, root, feasible):
    result = pairwise_threshold(*endpoints)
    assert result['status'] == status
    assert result['crossing_status'] == location
    if root is None:
        assert result['algebraic_crossing'] is None
    else:
        assert result['algebraic_crossing'] == pytest.approx(root)
    if feasible is None:
        assert result['feasible_probability_crossing'] is None
        assert result['crossing_probability_model_b'] is None
    else:
        assert result['feasible_probability_crossing'] == pytest.approx(feasible)
        assert result['crossing_probability_model_b'] == pytest.approx(feasible)


def test_tolerance_does_not_clamp_an_outside_crossing_or_move_an_interior_root():
    outside = pairwise_threshold(1e-13, 1, 0, 0)
    assert outside['crossing_status'] == 'OUTSIDE_PROBABILITY_DOMAIN'
    assert outside['algebraic_crossing'] < 0
    assert outside['feasible_probability_crossing'] is None
    inside = pairwise_threshold(1e-13, -1, 0, 0)
    assert inside['crossing_status'] == 'INTERIOR'
    assert 0 < inside['feasible_probability_crossing'] < 1e-12


def test_restricted_domain_classifies_crossing_without_clamping():
    outside = pairwise_threshold(0, 1, 0.5, 0.5, domain=(0.6, 0.9))
    assert outside['algebraic_crossing'] == 0.5
    assert outside['crossing_status'] == 'OUTSIDE_REQUESTED_DOMAIN'
    assert outside['feasible_probability_crossing'] is None
    boundary = pairwise_threshold(0, 1, 0.5, 0.5, domain=(0.5, 0.9))
    assert boundary['crossing_status'] == 'AT_DOMAIN_BOUNDARY'
    assert boundary['feasible_probability_crossing'] == 0.5


def test_no_reported_endpoint_tie_for_a_root_outside_the_probability_domain():
    # A tiny positive endpoint gap is not a tie when both endpoints favor A.
    result = pairwise_threshold(1e-13, 1, 0, 0)
    assert result['status'] == 'ALWAYS_A_BETTER'
    assert result['crossing_probability_model_b'] is None


def test_a_root_that_rounds_to_one_is_not_an_endpoint_tie():
    result = pairwise_threshold(1e16, -0.01, 0, 0)
    assert result['crossing_status'] == 'NUMERICALLY_UNRESOLVED'
    assert result['status'] == 'INCONCLUSIVE'
    assert result['feasible_probability_crossing'] is None


@pytest.mark.parametrize('bad', [True, float('nan'), float('inf'), -float('inf'), '1'])
def test_nonfinite_or_non_numeric_endpoint_is_rejected_even_with_unsupported_endpoint(bad):
    with pytest.raises((TypeError, ValueError)):
        pairwise_threshold(None, bad, 0, 0)


@pytest.mark.parametrize('domain', [(), (0,), (0, 0.5, 1), None])
def test_malformed_probability_domain_is_rejected(domain):
    with pytest.raises(ValueError, match='probability domain'):
        pairwise_threshold(0, 1, 1, 0, domain=domain)


def test_report_does_not_disclose_external_paths(tmp_path):
    import json

    from economic_break_even import analyze_two_model_envelope, write_report

    matrix = {"a": {"solver": 0.0, "passive": 2.0},
              "b": {"solver": 2.0, "passive": 0.0}}
    result = analyze_two_model_envelope(matrix, "solver", "passive")
    source = tmp_path / "input.json"
    output = tmp_path / "reports"
    write_report(result, matrix, output, source, "a" * 64)
    data = json.loads((output / "economic-break-even-v1.json").read_text())
    assert data["source_artifact"]["path"] == "input.json"
    assert data["source_artifact"]["path_scope"] == "external_filename_only"
    assert str(tmp_path) not in (output / "economic-break-even-v1.md").read_text()


def test_interior_root_rounding_to_requested_boundary_is_unresolved():
    result = pairwise_threshold(1, -0.9999999999999999, 0, 0,
                                domain=(0.5, 0.75), abs_tol=0, rel_tol=0)
    assert result["crossing_status"] == "NUMERICALLY_UNRESOLVED"
    assert result["feasible_probability_crossing"] is None


def test_unresolved_crossing_does_not_certify_an_entire_envelope():
    result = analyze_two_model_envelope(
        {"a": {"s": 1e16, "p": -0.01}, "b": {"s": 0, "p": 0}}, "s", "p",
        abs_tol=0, rel_tol=0,
    )
    region = result["optimal_candidate_envelope"][0]
    assert region["status"] == "NUMERICALLY_UNRESOLVED"
    assert not region["best_candidates"]
    assert set(region["possible_best_candidates"]) == {"a", "b"}


def test_near_identical_candidates_follow_declared_tolerance():
    result = pairwise_threshold(1.0, 2.0, 1.0 + 2e-16, 2.0 - 2e-16)
    assert result["status"] == "EQUIVALENT"
    assert result["feasible_probability_crossing"] is None
