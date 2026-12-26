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

from expanded_minimax_analysis import load_matrix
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


@pytest.mark.parametrize("mutation, message", [
    ("matrix", "source matrix digest differs"),
    ("policy", "policy or EV binding differs"),
    ("python_ev", "policy or EV binding differs"),
    ("native_ev", "EV delta differs"),
    ("path", "certificate path differs"),
    ("certificate", "certificate digest differs"),
])
def test_v4_rejects_mutated_native_evidence(tmp_path, mutation, message):
    import json

    source = RESULTS / "hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json"
    report = json.loads(source.read_text())
    record = report["native_certificates"]["certificates"][0]
    if mutation == "matrix":
        report["candidate_ev_by_model_chips"][record["candidate"]][record["model"]] += 1
    elif mutation == "policy":
        record["policy_sha256"] = "sha256:wrong"
    elif mutation == "python_ev":
        record["python_ev_chips"] += 1
    elif mutation == "native_ev":
        record["native_ev_chips"] += 1
    elif mutation == "path":
        record["certificate_path"] = "../outside.json"
    elif mutation == "certificate":
        certificate = tmp_path / record["certificate_path"]
        certificate.parent.mkdir(parents=True)
        certificate.write_text("{}")
    path = tmp_path / source.name
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match=message):
        load_matrix(path)
