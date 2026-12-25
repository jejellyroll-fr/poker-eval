import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from safety_constrained_economics import analyze, optimize, write_report


def matrix():
    return {
        "schema": "pe-hybrid-policy-ev-matrix/v1",
        "intervention_count": {"reference": 0, "safe": 1, "risky": 2},
        "candidate_ev_by_model_chips": {
            "reference": {"solver": 10.0, "passive": 2.0},
            "safe": {"solver": 9.0, "passive": 4.0},
            "risky": {"solver": 20.0, "passive": -20.0},
        },
    }


def test_nominal_optimizer_returns_complete_policy_mixture_with_slack():
    report_input = matrix()
    report_input["coverage"] = {candidate: 1.0 for candidate in report_input["candidate_ev_by_model_chips"]}
    report = optimize(
        report_input, nominal_prior={"solver": 0.5, "passive": 0.5},
        reference_candidate="reference",
        safety={"frozen_solver_model_id": "solver", "min_frozen_solver_ev_chips": 9.0,
                "max_regret_chips": 12.0, "max_downside_vs_reference_by_model_chips": {"solver": 1.0},
                "minimum_coverage": 1.0, "max_interventions": 1.0},
    )
    assert report["status"] == "FEASIBLE"
    assert sum(report["candidate_weights"].values()) == pytest.approx(1.0)
    assert report["candidate_weights"]["risky"] == 0.0
    assert report["expected_ev_chips"] >= 0.0
    assert all(row["slack"] >= -1e-9 for row in report["constraint_slack"])


def test_infeasible_constraints_are_reported_without_a_fake_policy():
    report = optimize(
        matrix(), nominal_prior={"solver": 1.0, "passive": 0.0},
        reference_candidate="reference",
        safety={"minimum_ev_by_model_chips": {"solver": 50.0}},
    )
    assert report["status"] == "INFEASIBLE"
    assert "candidate_weights" not in report


def test_invalid_prior_and_missing_matrix_cells_fail_closed():
    with pytest.raises(ValueError, match="distribution"):
        optimize(matrix(), nominal_prior={"solver": 0.2, "passive": 0.2},
                 reference_candidate="reference", safety={})


def test_minimum_coverage_rejects_missing_candidate_metadata():
    report = matrix()
    report["intervention_provenance"] = {"reference": {"full_policy_document": {}}}
    with pytest.raises(ValueError, match="explicit coverage metadata"):
        optimize(report, nominal_prior={"solver": 0.5, "passive": 0.5},
                 reference_candidate="reference", safety={"minimum_coverage": 1.0})


def test_unknown_coverage_is_not_reported_as_complete():
    report = optimize(matrix(), nominal_prior={"solver": 0.5, "passive": 0.5},
                      reference_candidate="reference", safety={})
    assert report["coverage"] is None
    assert report["coverage_status"] == "UNKNOWN"


def test_coverage_outside_declared_range_is_rejected():
    invalid = matrix()
    invalid["coverage"] = {candidate: 1.1 for candidate in invalid["candidate_ev_by_model_chips"]}
    with pytest.raises(ValueError, match="coverage must be in \\[0,1\\]"):
        optimize(invalid, nominal_prior={"solver": 0.5, "passive": 0.5},
                 reference_candidate="reference", safety={"minimum_coverage": 1.0})
    invalid = matrix()
    del invalid["candidate_ev_by_model_chips"]["safe"]["passive"]
    with pytest.raises(ValueError, match="dimensions"):
        optimize(invalid, nominal_prior={"solver": 0.5, "passive": 0.5},
                 reference_candidate="reference", safety={})


def test_global_optimizer_finds_three_policy_support_and_beats_restricted_search():
    report = {
        "candidate_ev_by_model_chips": {
            "a": {"m0": 1.0, "m1": 0.0, "m2": 0.0},
            "b": {"m0": 0.0, "m1": 1.0, "m2": 0.0},
            "c": {"m0": 0.0, "m1": 0.0, "m2": 1.0},
        },
    }
    result = optimize(report, nominal_prior={"m0": 1 / 3, "m1": 1 / 3, "m2": 1 / 3},
                      reference_candidate="a", safety={"max_regret_chips": 2 / 3})
    assert result["optimization_status"] == "GLOBAL_OPTIMUM_OVER_FULL_FINITE_SIMPLEX"
    assert all(result["candidate_weights"][candidate] == pytest.approx(1 / 3, abs=1e-8)
               for candidate in ("a", "b", "c"))
    restricted = result["restricted_two_policy_comparison"]["expected_ev_chips"]
    assert restricted is None or restricted < result["expected_ev_chips"]


def test_report_writes_frontier_svg(tmp_path):
    result = optimize(matrix(), nominal_prior={"solver": 0.5, "passive": 0.5},
                      reference_candidate="reference", safety={})
    write_report(result, tmp_path)
    svg = (tmp_path / "safety-constrained-economics-v1.svg").read_text()
    assert svg.startswith("<svg")
    assert "Nominal expected EV" in svg


def test_report_escapes_svg_labels_and_avoids_infeasible_optimum_claim(tmp_path):
    feasible = optimize(
        {"candidate_ev_by_model_chips": {"<bad&name>": {"m": 1.0}}},
        nominal_prior={"m": 1.0}, reference_candidate="<bad&name>", safety={},
    )
    write_report(feasible, tmp_path)
    md = (tmp_path / "safety-constrained-economics-v1.md").read_text()
    svg = (tmp_path / "safety-constrained-economics-v1.svg").read_text()
    assert "&lt;bad&amp;name&gt;" in md
    assert "<bad&name>" not in md
    assert "&lt;bad&amp;name&gt;" in svg
    assert "<bad&name>" not in svg


def test_infeasible_report_avoids_optimality_claim(tmp_path):
    report = optimize(
        {"candidate_ev_by_model_chips": {"<bad&name>": {"m": 1.0}}},
        nominal_prior={"m": 1.0}, reference_candidate="<bad&name>",
        safety={"minimum_ev_by_model_chips": {"m": 2.0}},
    )
    write_report(report, tmp_path)
    md = (tmp_path / "safety-constrained-economics-v1.md").read_text()
    assert report["status"] == "INFEASIBLE"
    assert "No feasible policy mixture was found" in md
    assert "globally optimal" not in md


def test_analyze_records_repo_relative_source_path():
    matrix_path = ROOT / "research/strategy_generalization/results/hybrid-policy-discovery-v1/hybrid-policy-ev-matrix-v1.json"
    if not matrix_path.exists():
        pytest.skip("hybrid matrix is supplied by the campaign dependency")
    source = __import__("json").loads(matrix_path.read_text())
    models = sorted(next(iter(source["candidate_ev_by_model_chips"].values())))
    report = analyze(matrix_path, {model: 1.0 / len(models) for model in models}, "target_solver", {})
    assert report["source_matrix"]["path"] == "research/strategy_generalization/results/hybrid-policy-discovery-v1/hybrid-policy-ev-matrix-v1.json"
    assert report["source_matrix"]["path_scope"] == "repository_relative"


def matrix_with_uncosted_control():
    report = matrix()
    report["candidate_ev_by_model_chips"]["uncosted"] = {"solver": 30.0, "passive": 30.0}
    return report


@pytest.mark.parametrize("cap_key", ["max_interventions", "max_complexity"])
@pytest.mark.parametrize("cap", [0.0, 1.0, 100.0])
def test_safety_cap_never_admits_a_candidate_with_unknown_cost(cap_key, cap):
    report = optimize(matrix_with_uncosted_control(),
                      nominal_prior={"solver": 0.5, "passive": 0.5},
                      reference_candidate="reference", safety={cap_key: cap})
    assert report["status"] == "FEASIBLE"
    assert report["candidate_weights"]["uncosted"] == 0.0
    restricted = report["restricted_two_policy_comparison"]["candidate_weights"]
    assert restricted["uncosted"] == 0.0
    assert report["unknown_complexity_candidates"] == ["uncosted"]
    assert report["complexity"] <= cap + 1e-9
    assert "unknown_complexity_ineligible" in report["constraints_applied"]


def test_safety_cap_is_infeasible_when_no_candidate_has_a_known_cost():
    report_input = matrix()
    del report_input["intervention_count"]
    report = optimize(report_input, nominal_prior={"solver": 0.5, "passive": 0.5},
                      reference_candidate="reference", safety={"max_interventions": 0.0})
    assert report["status"] == "INFEASIBLE"
    assert report["unknown_complexity_candidates"] == ["reference", "risky", "safe"]
    assert "candidate_weights" not in report


def test_uncapped_selection_reports_unknown_cost_instead_of_zero(tmp_path):
    report = optimize(matrix_with_uncosted_control(),
                      nominal_prior={"solver": 0.5, "passive": 0.5},
                      reference_candidate="reference", safety={})
    assert report["candidate_weights"]["uncosted"] == 1.0
    assert report["complexity"] is None
    assert report["complexity_status"] == "UNKNOWN"
    assert report["complexity_by_candidate"]["uncosted"] is None
    frontier = {point["id"]: point for point in
                report["pareto_frontier_expected_ev_regret_complexity"]}
    assert frontier["uncosted"]["complexity"] is None
    write_report(report, tmp_path)
    markdown = (tmp_path / "safety-constrained-economics-v1.md").read_text()
    assert "Expected changed-decision count: **UNKNOWN**" in markdown
    assert "c=unknown" in (tmp_path / "safety-constrained-economics-v1.svg").read_text()


def test_explicit_complexities_cost_every_candidate():
    report = optimize(matrix_with_uncosted_control(),
                      nominal_prior={"solver": 0.5, "passive": 0.5},
                      reference_candidate="reference", safety={"max_complexity": 0.0},
                      complexities={"reference": 0, "safe": 1, "risky": 2, "uncosted": 0})
    assert report["candidate_weights"]["uncosted"] == 1.0
    assert report["unknown_complexity_candidates"] == []
    assert report["complexity"] == 0.0


@pytest.mark.parametrize("value", [True, "1", None, float("nan"), -1.0])
def test_declared_intervention_cost_must_be_a_finite_nonnegative_number(value):
    report_input = matrix()
    report_input["intervention_count"]["safe"] = value
    with pytest.raises((TypeError, ValueError), match="complexity"):
        optimize(report_input, nominal_prior={"solver": 0.5, "passive": 0.5},
                 reference_candidate="reference", safety={})


def test_published_bundles_bind_a_committed_matrix_and_v4_respects_unknown_costs():
    results = ROOT / "research/strategy_generalization/results"
    bundles = sorted(results.glob("safety-constrained-economics*/safety-constrained-economics-v1.json"))
    assert len(bundles) == 6
    for path in bundles:
        report = json.loads(path.read_text(encoding="utf-8"))
        source = report["source_matrix"]
        matrix_path = ROOT / source["path"]
        superseded = matrix_path.with_name(
            f"{matrix_path.stem}-historical-{source['sha256']}.json"
        )
        bound = superseded if superseded.exists() else matrix_path
        assert hashlib.sha256(bound.read_bytes()).hexdigest() == source["sha256"], path
        if "corrected-v4" not in path.parent.name:
            continue
        assert bound == matrix_path
        declared = json.loads(matrix_path.read_text(encoding="utf-8"))["intervention_count"]
        assert report["unknown_complexity_candidates"]
        assert set(report["unknown_complexity_candidates"]).isdisjoint(declared)
        assert all(report["candidate_weights"][name] == 0.0
                   for name in report["unknown_complexity_candidates"])
