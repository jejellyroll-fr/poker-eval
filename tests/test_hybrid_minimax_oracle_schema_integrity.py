"""Versioned solution contracts for the independent minimax oracle."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "research/strategy_generalization"
RESULTS = RESEARCH / "results"
sys.path.insert(0, str(RESEARCH))

import verify_hybrid_minimax_oracle as oracle

FAMILIES = {
    "canonical": (
        "hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json",
        "expanded-minimax-v4/canonical/mixed-minimax-v4.json",
    ),
    "registry": (
        "hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json",
        "expanded-minimax-v4/registry-v2/mixed-minimax-v4-registry-v2.json",
    ),
}
MISSING = object()


def load_family(family):
    matrix_path, solution_path = FAMILIES[family]
    return (
        json.loads((RESULTS / matrix_path).read_bytes()),
        json.loads((RESULTS / solution_path).read_bytes()),
    )


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("schema", [
    MISSING, "", None, False, 2, [], {},
    "pe-mixed-minimax-regret/v1", "pe-mixed-minimax-regret/v999", "unknown",
])
def test_v4_rejects_schema_downgrade_and_invalid_types(family, schema):
    matrix, solution = load_family(family)
    if schema is MISSING:
        solution.pop("schema")
    else:
        solution["schema"] = schema
    solution["support"] = ["A", "A"]
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("field", [
    "schema", "support", "equivalent_candidate_groups",
    "per_model_best_candidate_ev_chips", "expected_regret_by_model_chips",
    "best_pure_candidate_regret_chips",
])
def test_v4_requires_contract_fields(family, field):
    matrix, solution = load_family(family)
    del solution[field]
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("field", [
    "support", "equivalent_candidate_groups", "per_model_best_candidate_ev_chips",
    "expected_regret_by_model_chips", "best_pure_candidate_regret_chips",
    "worst_case_expected_regret_chips",
])
def test_v4_rejects_forged_business_fields(family, field):
    matrix, solution = load_family(family)
    if field == "support":
        solution[field] = ["A", "A"]
    elif field == "equivalent_candidate_groups":
        solution[field] = [["A", "B"]]
    elif isinstance(solution[field], dict):
        solution[field] = dict.fromkeys(solution[field], 999.0)
    else:
        solution[field] = -100.0
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)


@pytest.mark.parametrize("family", FAMILIES)
def test_v4_rejects_duplicate_equivalence_groups(family):
    matrix, solution = load_family(family)
    solution["equivalent_candidate_groups"].append(solution["equivalent_candidate_groups"][0])
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("support", [[], ["A"], ["unknown"], ["A", "A"]])
def test_v4_rejects_incorrect_positive_support(family, support):
    matrix, solution = load_family(family)
    solution["support"] = support
    with pytest.raises(oracle.OracleError):
        oracle.verify(matrix, solution)


@pytest.mark.parametrize("family", FAMILIES)
def test_invalid_schema_cli_preserves_existing_report(family, tmp_path):
    matrix_path, solution_path = FAMILIES[family]
    solution = json.loads((RESULTS / solution_path).read_bytes())
    solution["schema"] = "pe-mixed-minimax-regret/v999"
    solution["support"] = ["A", "A"]
    temporary_solution = tmp_path / "solution.json"
    temporary_solution.write_text(json.dumps(solution), encoding="utf-8")
    output = tmp_path / "certificate.json"
    output.write_bytes(b"previous certificate")
    result = subprocess.run(
        [sys.executable, str(RESEARCH / "verify_hybrid_minimax_oracle.py"),
         "--matrix", str(RESULTS / matrix_path), "--solution", str(temporary_solution),
         "--output", str(output)],
        capture_output=True, check=False,
    )
    assert result.returncode != 0
    assert output.read_bytes() == b"previous certificate"
    assert set(tmp_path.iterdir()) == {temporary_solution, output}
