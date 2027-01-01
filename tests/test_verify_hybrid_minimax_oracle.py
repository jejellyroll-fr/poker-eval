import hashlib
import json
import sys
from copy import deepcopy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from expanded_minimax_analysis import load_matrix
from mixed_minimax_regret import solve_mixed_minimax_regret
from verify_hybrid_minimax_oracle import OracleError, require_matrix_binding, verify
from verify_hybrid_minimax_oracle import main as oracle_main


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


def test_oracle_rejects_negative_mass_and_duplicate_identities():
    matrix, solution = fixture()
    broken = deepcopy(solution)
    broken["candidate_ids"].append("A")
    with pytest.raises(OracleError, match="candidate identity"):
        verify(matrix, broken)
    broken = deepcopy(solution)
    broken["opponent_model_ids"].append("passive")
    with pytest.raises(OracleError, match="opponent identity"):
        verify(matrix, broken)
    broken = deepcopy(solution)
    broken["candidate_weights"] = {"A": 1.0 + 1e-12, "B": -1e-12}
    with pytest.raises(OracleError, match="primal mixture is infeasible"):
        verify(matrix, broken)
    with pytest.raises(OracleError, match="dual witness is infeasible"):
        verify(matrix, solution, dual_witness={"passive": 1.0 + 1e-12, "overfold": -1e-12})


def test_oracle_rejects_nonunit_mass_before_normalization():
    matrix, solution = fixture()
    solution["candidate_weights"] = {"A": 0.4, "B": 0.4}
    with pytest.raises(OracleError, match="primal mixture does not sum to one"):
        verify(matrix, solution)
    with pytest.raises(OracleError, match="dual witness does not sum to one"):
        verify(matrix, solution=fixture()[1], dual_witness={"passive": 0.4, "overfold": 0.4})


def test_oracle_rejects_corrupted_reported_model_regret():
    matrix = {"A": {"m0": 10.0, "m1": 0.0}, "B": {"m0": 0.0, "m1": 10.0}}
    solution = solve_mixed_minimax_regret(matrix)
    solution["expected_regret_by_model_chips"]["m0"] += 1
    with pytest.raises(OracleError, match="reported mixture regret differs"):
        verify({"candidate_ev_by_model_chips": matrix}, solution)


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
    matrix = {
        "A": {"m0": 10.0, "m1": 0.0},
        "A-copy": {"m0": 10.0, "m1": 0.0},
        "B": {"m0": 0.0, "m1": 10.0},
    }
    solution = solve_mixed_minimax_regret(matrix)
    assert solution["equivalent_candidate_groups"] == [["A", "A-copy"]]
    solution["candidate_weights"] = {"A": 0.25, "A-copy": 0.25, "B": 0.5}
    solution["support"] = ["A", "A-copy", "B"]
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
    v4_source = RESULTS / "hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json"
    _, original_v4 = load_matrix(v4_source)
    v4_dir = tmp_path / "v4"
    v4_dir.mkdir()
    (v4_dir / "native-certificates").symlink_to(v4_source.parent / "native-certificates", target_is_directory=True)
    v4_copy = v4_dir / v4_source.name
    v4_copy.write_text(json.dumps(json.loads(v4_source.read_text()), indent=1), encoding="utf-8")
    _, v4_provenance = load_matrix(v4_copy)
    assert v4_provenance["semantic_sha256"] == original_v4["semantic_sha256"]
    assert v4_provenance["sha256"] != original_v4["sha256"]

    report["native_certificates"]["native_certificate_count"] = 2
    artifact.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="native certification incomplete"):
        load_matrix(artifact)

    report["native_certificates"]["native_certificate_count"] = 1
    report["native_certificates"]["certificates"] = []
    artifact.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="native certification incomplete"):
        load_matrix(artifact)


@pytest.mark.parametrize("scale", [1e-12, 1.0, 1e12])
def test_oracle_rejects_a_suboptimal_mixture_at_every_chip_scale(scale):
    matrix = {"A": {"m0": scale, "m1": 0.0}, "B": {"m0": 0.0, "m1": scale}}
    solution = solve_mixed_minimax_regret(matrix)
    assert verify({"candidate_ev_by_model_chips": matrix}, solution)["verdict"] == "VERIFIED"
    solution["candidate_weights"] = {"A": 0.8, "B": 0.2}
    solution["worst_case_expected_regret_chips"] = 0.8 * scale
    solution["active_worst_case_models"] = ["m0", "m1"]
    with pytest.raises(OracleError):
        verify({"candidate_ev_by_model_chips": matrix}, solution,
               dual_witness={"m0": 0.5, "m1": 0.5})


def test_oracle_does_not_report_a_near_tie_as_binding_at_large_payoffs():
    matrix = {"a": {"x": 0.0, "y": 1e7, "z": 9999999.9998},
              "b": {"x": 1e7, "y": 0.0, "z": 0.0}}
    solution = solve_mixed_minimax_regret(matrix)
    result = verify({"candidate_ev_by_model_chips": matrix}, solution)
    assert result["active_opponent_models"] == ["x", "y"]
    assert result["dual_model_weights"]["z"] == 0.0


def test_oracle_command_accepts_a_dual_witness_file(tmp_path, monkeypatch):
    models = ("m0", "m1", "m2")
    matrix = {f"c{i}": {m: (0.0 if m == f"m{i}" else -1.0) for m in models} for i in range(3)}
    solution = solve_mixed_minimax_regret(matrix)
    matrix_path, solution_path, witness_path, output = (
        tmp_path / name for name in ("matrix.json", "solution.json", "dual.json", "out.json"))
    matrix_path.write_text(json.dumps({"candidate_ev_by_model_chips": matrix}), encoding="utf-8")
    solution["matrix_artifact"] = {"sha256": hashlib.sha256(matrix_path.read_bytes()).hexdigest()}
    solution["matrix_revision"] = "test"
    solution_path.write_text(json.dumps(solution), encoding="utf-8")
    witness_path.write_text(json.dumps(dict.fromkeys(models, 1.0 / 3.0)), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "verify", "--matrix", str(matrix_path), "--solution", str(solution_path),
        "--dual-witness", str(witness_path), "--output", str(output)])
    assert oracle_main() == 0
    assert json.loads(output.read_text(encoding="utf-8"))["verdict"] == "VERIFIED"


RESULTS = ROOT / "research/strategy_generalization/results"
COMMITTED_SOLUTIONS = sorted(RESULTS.glob("expanded-minimax-v*/**/mixed-minimax-v*.json"))


@pytest.mark.parametrize("solution_path", COMMITTED_SOLUTIONS, ids=lambda path: path.stem)
def test_every_committed_solution_verifies_against_the_matrix_it_binds(solution_path):
    solution = json.loads(solution_path.read_text(encoding="utf-8"))
    bound = solution["matrix_artifact"]["sha256"]
    matrices = [path for path in RESULTS.glob("hybrid-policy-discovery-*/*matrix*.json")
                if hashlib.sha256(path.read_bytes()).hexdigest() == bound]
    assert matrices, f"no committed matrix has SHA-256 {bound}"
    require_matrix_binding(solution, bound)
    matrix = json.loads(matrices[0].read_text(encoding="utf-8"))
    assert verify(matrix, solution)["verdict"] == "VERIFIED"


def test_all_expanded_generations_are_covered():
    assert len(COMMITTED_SOLUTIONS) == 4
