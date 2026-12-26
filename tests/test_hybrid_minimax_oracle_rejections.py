"""Every rejection branch of the independent minimax oracle fails closed (#555)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
sys.path.insert(0, str(ROOT / "tests"))

from test_verify_hybrid_minimax_oracle import fixture
from verify_hybrid_minimax_oracle import OracleError, require_matrix_binding, verify

NAN = float("nan")


def _matrix(mutate):
    return lambda matrix, solution: mutate(matrix["candidate_ev_by_model_chips"])


def _solution(**values):
    return lambda matrix, solution: solution.update(values)


@pytest.mark.parametrize("message,mutate", [
    ("EV matrix is missing", lambda m, s: m.clear()),
    ("dimensions differ", _matrix(lambda v: v["B"].pop("passive"))),
    ("nonfinite values", _matrix(lambda v: v["B"].update(passive=NAN))),
    ("opponent identity set differs", _solution(opponent_model_ids=["passive"])),
    ("solution matrix dimensions differ",
     lambda m, s: s["candidate_ev_by_model_chips"]["A"].pop("passive")),
    ("regret differs",
     lambda m, s: s["regret_by_pure_candidate_and_model_chips"]["A"].update(passive=1.0)),
    ("primal candidate support identity differs", _solution(candidate_weights={"A": 1.0})),
    ("primal mixture is infeasible", _solution(candidate_weights={"A": 1.5, "B": -0.5})),
    ("primal mixture does not sum to one",
     _solution(candidate_weights={"A": 0.5, "B": 0.4})),
    ("reported objective is invalid", _solution(worst_case_expected_regret_chips=NAN)),
])
def test_altered_input_is_rejected_for_its_own_reason(message, mutate):
    matrix, solution = fixture()
    mutate(matrix, solution)
    with pytest.raises(OracleError, match=re.escape(message)):
        verify(matrix, solution)


def test_unrepresentable_integer_ev_is_not_silently_rounded():
    matrix, solution = fixture()
    matrix["candidate_ev_by_model_chips"]["A"]["passive"] = 2 ** 53 + 1
    with pytest.raises(OracleError, match="not exactly representable as binary64"):
        verify(matrix, solution)


@pytest.mark.parametrize("field", [
    "candidate_ev_by_model_chips",
    "regret_by_pure_candidate_and_model_chips",
])
def test_extra_solution_candidate_is_rejected(field):
    matrix, solution = fixture()
    solution[field]["extra"] = dict(solution[field]["A"])
    with pytest.raises(OracleError, match="candidate identity differs"):
        verify(matrix, solution)


@pytest.mark.parametrize("witness,message", [
    ({"passive": 1.0}, "dual witness model identity differs"),
    ({"passive": 1.5, "overfold": -0.5}, "supplied dual witness is infeasible"),
    ({"passive": 0.5, "overfold": 0.4}, "supplied dual witness does not sum to one"),
    ({"passive": 1.0, "overfold": 0.0}, "primal-dual objective gap"),
])
def test_wrong_dual_witness_is_rejected(witness, message):
    matrix, solution = fixture()
    with pytest.raises(OracleError, match=re.escape(message)):
        verify(matrix, solution, dual_witness=witness)


@pytest.mark.parametrize("artifact,message", [
    (None, "missing matrix artifact binding"),
    ({}, "missing matrix SHA-256 binding"),
    ({"sha256": ""}, "missing matrix SHA-256 binding"),
    ({"sha256": "b" * 64}, "different full matrix generation"),
])
def test_unbound_solution_is_rejected(artifact, message):
    with pytest.raises(OracleError, match=re.escape(message)):
        require_matrix_binding({"matrix_artifact": artifact}, "a" * 64)


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_oracle_exact_rejects_nonfinite_inputs(value):
    from verify_hybrid_minimax_oracle import _exact

    with pytest.raises(OracleError, match="not a finite number"):
        _exact(value, "EV")
