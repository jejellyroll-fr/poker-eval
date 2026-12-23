import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from expanded_minimax_analysis import load_matrix
from verify_hybrid_minimax_oracle import OracleError, require_matrix_binding, verify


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


@pytest.mark.parametrize("witness, message", [
    ({"passive": 1.2, "overfold": -0.2}, "dual witness is infeasible"),
    ({"passive": 0.7, "overfold": 0.3}, "primal-dual objective gap exceeds tolerance"),
])
def test_oracle_rejects_invalid_or_nonoptimal_dual_witness(witness, message):
    matrix, solution = fixture()
    with pytest.raises(OracleError, match=message):
        verify(matrix, solution, dual_witness=witness)


def test_source_matrix_binding_is_required_and_must_match():
    _, solution = fixture()
    solution["matrix_artifact"] = {"sha256": "expected"}
    require_matrix_binding(solution, "expected")
    with pytest.raises(OracleError, match="missing matrix artifact binding"):
        require_matrix_binding({}, "expected")
    with pytest.raises(OracleError, match="missing matrix SHA-256 binding"):
        require_matrix_binding({"matrix_artifact": {}}, "expected")
    with pytest.raises(OracleError, match="different full matrix generation"):
        require_matrix_binding(solution, "different")


def test_oracle_verifies_three_candidate_three_model_optimum_with_dual_witness():
    candidates = ("c0", "c1", "c2")
    models = ("m0", "m1", "m2")
    ev = {candidate: {model: (0.0 if candidate[-1] == model[-1] else -1.0)
                      for model in models}
          for candidate in candidates}
    regrets = {candidate: {model: 0.0 if ev[candidate][model] == 0.0 else 1.0
                           for model in models}
               for candidate in candidates}
    solution = {
        "candidate_ids": list(candidates),
        "opponent_model_ids": list(models),
        "candidate_ev_by_model_chips": ev,
        "candidate_weights": dict.fromkeys(candidates, 1.0 / 3.0),
        "regret_by_pure_candidate_and_model_chips": regrets,
        "worst_case_expected_regret_chips": 2.0 / 3.0,
        "active_worst_case_models": list(models),
    }
    result = verify(
        {"candidate_ev_by_model_chips": ev},
        solution,
        dual_witness=dict.fromkeys(models, 1.0 / 3.0),
    )
    assert result["verdict"] == "VERIFIED"
    assert result["primal_dual_gap_chips"] == pytest.approx(0.0, abs=1e-12)
    with pytest.raises(OracleError, match="dual witness is required"):
        verify({"candidate_ev_by_model_chips": ev}, solution)


def test_oracle_accepts_primal_support_spanning_equivalent_candidates():
    from mixed_minimax_regret import solve_mixed_minimax_regret

    matrix = {
        "A": {"m0": 10.0, "m1": 0.0},
        "A-copy": {"m0": 10.0, "m1": 0.0},
        "B": {"m0": 0.0, "m1": 10.0},
    }
    solution = solve_mixed_minimax_regret(matrix)
    assert solution["equivalent_candidate_groups"] == [["A", "A-copy"]]
    solution["candidate_weights"] = {"A": 0.25, "A-copy": 0.25, "B": 0.5}
    result = verify({"candidate_ev_by_model_chips": matrix}, solution)
    assert result["verdict"] == "VERIFIED"
    assert result["primal_dual_gap_chips"] == pytest.approx(0.0, abs=1e-12)


def test_expanded_matrix_certificate_count_tracks_hybrid_candidates_and_models(tmp_path):
    report = {
        "schema": "pe-hybrid-policy-ev-matrix/v1",
        "candidate_ev_by_model_chips": {
            "hybrid-A": {"m0": 1.0},
            "source": {"m0": 0.0},
        },
        "model_set": ["m0"],
        "candidate_policy_hashes": {"hybrid-A": "hybrid-hash"},
        "source_policy_hashes": {"source": "source-hash"},
        "native_certificates": {
            "all_certified": True,
            "native_certificate_count": 1,
            "max_abs_python_vs_native_root_delta_chips": 0.0,
            "certificates": [{"candidate": "hybrid-A", "model": "m0",
                              "verdict": "certified"}],
        },
    }
    artifact = tmp_path / "matrix.json"
    artifact.write_text(json.dumps(report), encoding="utf-8")
    matrix, provenance = load_matrix(artifact)
    assert set(matrix) == {"hybrid-A", "source"}
    assert provenance["native_count"] == 1
    assert provenance["native_certificate_scope"] == ["hybrid-A"]
    assert provenance["source_policy_rows"] == ["source"]
    assert provenance["path_scope"] == "external"
    assert provenance["path"] == "matrix.json"
    assert len(provenance["sha256"]) == 64
    assert len(provenance["semantic_sha256"]) == 64

    # v4 keeps the same semantic identity when JSON whitespace/key order changes,
    # while the full byte digest remains bound to the exact input file.
    report["schema"] = "pe-hybrid-policy-ev-matrix/v4"
    artifact.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _, v4_provenance = load_matrix(artifact)
    assert v4_provenance["semantic_sha256"] == provenance["semantic_sha256"]
    assert v4_provenance["sha256"] != provenance["sha256"]

    report["native_certificates"]["native_certificate_count"] = 2
    artifact.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="native certification incomplete"):
        load_matrix(artifact)

    report["native_certificates"]["native_certificate_count"] = 1
    report["native_certificates"]["certificates"] = []
    artifact.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="native certification incomplete"):
        load_matrix(artifact)
