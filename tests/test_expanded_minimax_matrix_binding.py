"""Committed minimax solutions must bind the committed matrices and the
committed solver output must pass the committed independent oracle (#555)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "research/strategy_generalization/results"
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from mixed_minimax_regret import solve_mixed_minimax_regret
from verify_hybrid_minimax_oracle import require_matrix_binding, verify

SOLUTIONS = sorted(RESULTS.glob("expanded-minimax-v*/**/mixed-minimax-*.json"))
MATRICES = sorted(RESULTS.glob("hybrid-policy-discovery-v*/hybrid-policy-ev-matrix-*.json"))


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_the_inventory_is_not_empty():
    assert SOLUTIONS and MATRICES


@pytest.mark.parametrize("path", SOLUTIONS, ids=lambda p: str(p.relative_to(RESULTS)))
def test_each_committed_solution_binds_a_committed_matrix_and_verifies(path):
    solution = json.loads(path.read_text())
    bound = solution["matrix_artifact"]["sha256"]
    matches = [matrix for matrix in MATRICES if _sha(matrix) == bound]
    assert matches, "no committed matrix has SHA-256 " + bound
    require_matrix_binding(solution, bound)
    assert verify(json.loads(matches[0].read_text()), solution)["verdict"] == "VERIFIED"


def test_current_solver_output_passes_the_current_oracle():
    matrix = {"a": {"x": 10.0, "y": 0.0}, "b": {"x": 0.0, "y": 10.0}}
    report = {"candidate_ev_by_model_chips": matrix}
    assert verify(report, solve_mixed_minimax_regret(matrix))["verdict"] == "VERIFIED"
