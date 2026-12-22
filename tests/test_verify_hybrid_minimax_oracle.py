import sys
from copy import deepcopy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from verify_hybrid_minimax_oracle import OracleError, verify


def fixture():
    matrix = {
        "candidate_ev_by_model_chips": {
            "A": {"passive": 10.0, "overfold": 0.0},
            "B": {"passive": 0.0, "overfold": 10.0},
        }
    }
    solution = {
        "candidate_ids": ["A", "B"],
        "opponent_model_ids": ["overfold", "passive"],
        "candidate_ev_by_model_chips": deepcopy(matrix["candidate_ev_by_model_chips"]),
        "candidate_weights": {"A": 0.5, "B": 0.5},
        "regret_by_pure_candidate_and_model_chips": {
            "A": {"passive": 0.0, "overfold": 10.0},
            "B": {"passive": 10.0, "overfold": 0.0},
        },
        "worst_case_expected_regret_chips": 5.0,
        "active_worst_case_models": ["passive", "overfold"],
    }
    return matrix, solution


def test_independent_primal_dual_oracle_verifies_exact_small_game():
    matrix, solution = fixture()
    result = verify(matrix, solution)
    assert result["verdict"] == "VERIFIED"
    assert result["primal_objective_chips"] == pytest.approx(5.0)
    assert result["dual_lower_bound_chips"] == pytest.approx(5.0)
    assert result["primal_dual_gap_chips"] == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("mutation, message", [
    ("ev", "solution EV changed"),
    ("candidate", "candidate identity set differs"),
    ("active", "active constraint set differs"),
    ("weights", "reported objective does not bound"),
    ("objective", "reported objective does not bound"),
])
def test_oracle_rejects_deliberate_primal_and_identity_mutations(mutation, message):
    matrix, solution = fixture()
    broken = deepcopy(solution)
    if mutation == "ev":
        broken["candidate_ev_by_model_chips"]["A"]["passive"] += 1.0
    elif mutation == "candidate":
        broken["candidate_ids"].append("forged")
    elif mutation == "active":
        broken["active_worst_case_models"] = ["passive"]
    elif mutation == "weights":
        broken["candidate_weights"] = {"A": 0.8, "B": 0.2}
    elif mutation == "objective":
        broken["worst_case_expected_regret_chips"] = 6.0
    with pytest.raises(OracleError, match=message):
        verify(matrix, broken)


@pytest.mark.parametrize("witness", [
    {"passive": 1.2, "overfold": -0.2},
    {"passive": 0.7, "overfold": 0.3},
])
def test_oracle_rejects_invalid_or_weak_dual_witness(witness):
    matrix, solution = fixture()
    with pytest.raises(OracleError):
        verify(matrix, solution, dual_witness=witness)
