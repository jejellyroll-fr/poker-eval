import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from safety_constrained_economics import optimize, write_report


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
    report = optimize(
        matrix(), nominal_prior={"solver": 0.5, "passive": 0.5},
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
