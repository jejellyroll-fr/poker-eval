"""Independent probes for otherwise masked contract mutations."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import verify_hybrid_minimax_oracle as oracle

BASE = ROOT / "research/strategy_generalization/results"


def family(registry=False):
    name = "v4-registry-v2" if registry else "v4"
    folder = "registry-v2" if registry else "canonical"
    suffix = "v4-registry-v2" if registry else "v4"
    matrix = json.loads((BASE / ("hybrid-policy-discovery-" + name) /
                         "hybrid-policy-ev-matrix-v4.json").read_bytes())
    solution = json.loads((BASE / "expanded-minimax-v4" / folder /
                           ("mixed-minimax-" + suffix + ".json")).read_bytes())
    return matrix, solution

@pytest.mark.parametrize("objective", [True, "1"])
def test_objective_must_be_a_number(objective):
    matrix = {"candidate_ev_by_model_chips": {"A": {"x": 2, "y": 0}, "B": {"x": 0, "y": 2}}}
    solution = {"candidate_ids": ["A", "B"], "opponent_model_ids": ["x", "y"],
                "candidate_ev_by_model_chips": copy.deepcopy(matrix["candidate_ev_by_model_chips"]),
                "candidate_weights": {"A": 0.5, "B": 0.5},
                "regret_by_pure_candidate_and_model_chips": {"A": {"x": 0, "y": 2}, "B": {"x": 2, "y": 0}},
                "worst_case_expected_regret_chips": objective, "active_worst_case_models": ["x", "y"]}
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)

@pytest.mark.parametrize("registry", [False, True])
@pytest.mark.parametrize("schema", ["pe-mixed-minimax-regret/v1", "unknown", None, True])
def test_valid_payload_cannot_change_schema(registry, schema):
    matrix, solution = family(registry)
    solution["schema"] = schema
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)

@pytest.mark.parametrize("registry", [False, True])
def test_artifact_schema_must_match_source(registry):
    matrix, solution = family(registry)
    solution["matrix_artifact"]["schema"] = "pe-hybrid-policy-ev-matrix/v1"
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)

@pytest.mark.parametrize("bad", [None, "", "hybrid-policy-discovery-v999", 4])
def test_canonical_generation_must_be_known(bad):
    matrix, solution = family()
    matrix["artifact_generation"] = bad
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)

def test_registry_record_reference_revision_must_agree():
    matrix, solution = family(True)
    model = matrix["model_set"][0]
    matrix["opponent_registry_records"][model]["registry_ref"]["revision"] = "v999"
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)

def test_canonical_cannot_use_registry_model_identity():
    matrix, _ = family()
    old = matrix["model_set"][0]
    new = old + "@v2"
    matrix["model_set"][0] = new
    matrix["model_policy_hashes"][new] = matrix["model_policy_hashes"].pop(old)
    for row in matrix["candidate_ev_by_model_chips"].values():
        row[new] = row.pop(old)
    with pytest.raises(oracle.OracleError):
        oracle._source_revision(matrix)
