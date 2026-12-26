"""Bind the oracle's revision to source metadata, independently of paths and solutions."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "research/strategy_generalization"
RESULTS = RESEARCH / "results"
ORACLE = RESEARCH / "verify_hybrid_minimax_oracle.py"
FAMILIES = {
    "canonical": (
        "hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json",
        "expanded-minimax-v4/canonical/mixed-minimax-v4.json",
        "v4",
    ),
    "registry": (
        "hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json",
        "expanded-minimax-v4/registry-v2/mixed-minimax-v4-registry-v2.json",
        "v4-registry-v2",
    ),
}
MISSING = object()


def copy_family(tmp_path, family):
    matrix_name, solution_name, revision = FAMILIES[family]
    matrix = tmp_path / "renamed-matrix.json"
    solution = tmp_path / "renamed-solution.json"
    matrix.write_bytes((RESULTS / matrix_name).read_bytes())
    solution.write_bytes((RESULTS / solution_name).read_bytes())
    return matrix, solution, revision


def update_document(path, document):
    path.write_text(json.dumps(document, allow_nan=False) + "\n", encoding="utf-8")


def run_cli(matrix, solution, output):
    optimization = ["-" + "O" * sys.flags.optimize] if sys.flags.optimize else []
    return subprocess.run(
        [sys.executable, *optimization, str(ORACLE), "--matrix", str(matrix), "--solution", str(solution),
         "--output", str(output)], capture_output=True, text=True, check=False,
    )


@pytest.mark.parametrize("family", FAMILIES)
def test_source_revision_verified_even_when_inputs_renamed(tmp_path, family):
    matrix, solution, revision = copy_family(tmp_path, family)
    output = tmp_path / "report.json"
    result = run_cli(matrix, solution, output)
    assert result.returncode == 0, result.stderr
    report = json.loads(output.read_bytes())
    assert report["matrix_revision"] == revision
    assert report["matrix_sha256"] == hashlib.sha256(matrix.read_bytes()).hexdigest()


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("bad_revision", ["opposite", MISSING, "", "v999", None, False, 4, [], {}],
                         ids=["inverted", "missing", "empty", "unknown", "null", "bool", "number", "list", "object"])
def test_declared_revision_must_match_source(tmp_path, family, bad_revision):
    matrix, solution, revision = copy_family(tmp_path, family)
    original = matrix.read_bytes()
    document = json.loads(solution.read_bytes())
    if bad_revision is MISSING:
        del document["matrix_revision"]
    else:
        document["matrix_revision"] = (
            "v4-registry-v2" if revision == "v4" else "v4"
        ) if bad_revision == "opposite" else bad_revision
    update_document(solution, document)
    output = tmp_path / "report.json"
    output.write_bytes(b"previous certificate")
    result = run_cli(matrix, solution, output)
    assert result.returncode != 0
    assert output.read_bytes() == b"previous certificate"
    assert matrix.read_bytes() == original
    assert "VERIFIED" not in result.stdout
    assert set(tmp_path.iterdir()) == {matrix, solution, output}


@pytest.mark.parametrize("field,value", [
    ("artifact_generation", "hybrid-policy-discovery-v4"),
    ("artifact_generation", "hybrid-policy-discovery-v999"),
    ("artifact_generation", MISSING),
    ("registry_revision", MISSING),
    ("registry_revision", "v999"),
    ("registry_revision", False),
    ("registry_source_matrix_sha256", MISSING),
    ("opponent_registry_records", MISSING),
    ("opponent_registry_records", {}),
], ids=["conflicting-generation", "unknown-generation", "missing-generation", "missing-revision",
        "unknown-revision", "typed-revision", "missing-source", "missing-records", "empty-records"])
def test_inconsistent_registry_source_rejected_even_with_matching_sha(tmp_path, field, value):
    matrix, solution, _ = copy_family(tmp_path, "registry")
    source = json.loads(matrix.read_bytes())
    if value is MISSING:
        del source[field]
    else:
        source[field] = value
    update_document(matrix, source)
    document = json.loads(solution.read_bytes())
    document["matrix_artifact"]["sha256"] = hashlib.sha256(matrix.read_bytes()).hexdigest()
    update_document(solution, document)
    output = tmp_path / "report.json"
    result = run_cli(matrix, solution, output)
    assert result.returncode != 0
    assert not output.exists()
    assert "VERIFIED" not in result.stdout


@pytest.mark.parametrize("mutation", ["record-id", "policy-hash", "model-set", "partial-canonical"])
def test_source_identity_and_registry_metadata_are_consistent(tmp_path, mutation):
    family = "canonical" if mutation == "partial-canonical" else "registry"
    matrix, solution, _ = copy_family(tmp_path, family)
    source = json.loads(matrix.read_bytes())
    model = source["model_set"][0]
    if mutation == "record-id":
        source["opponent_registry_records"][model]["model_id"] = "forged"
    elif mutation == "policy-hash":
        source["opponent_registry_records"][model]["full_policy_artifact_hash"] = "sha256:" + "0" * 64
    elif mutation == "model-set":
        source["model_set"][0] = "forged"
    else:
        source["registry_revision"] = "v2"
    update_document(matrix, source)
    document = json.loads(solution.read_bytes())
    document["matrix_artifact"]["sha256"] = hashlib.sha256(matrix.read_bytes()).hexdigest()
    update_document(solution, document)
    output = tmp_path / "report.json"
    result = run_cli(matrix, solution, output)
    assert result.returncode != 0
    assert not output.exists()
