import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from safety_constrained_economics import optimize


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
