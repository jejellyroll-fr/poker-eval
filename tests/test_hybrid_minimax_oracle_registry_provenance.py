"""Regression tests for versioned registry identities and declared provenance."""

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

RESEARCH = Path(__file__).resolve().parents[1] / "research/strategy_generalization"
RESULTS = RESEARCH / "results"
ORACLE = RESEARCH / "verify_hybrid_minimax_oracle.py"
sys.path.insert(0, str(RESEARCH))
import verify_hybrid_minimax_oracle as oracle

FAMILIES = {
    "canonical": ("hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json",
                  "expanded-minimax-v4/canonical/mixed-minimax-v4.json"),
    "registry": ("hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json",
                 "expanded-minimax-v4/registry-v2/mixed-minimax-v4-registry-v2.json"),
}
DERIVED = {"native_certificates", "delta_vs_argmax_chips", "absolute_delta_vs_argmax_chips",
           "delta_semantics", "weak_dominance", "finite_model_ev_equivalence_classes",
           "report_correction"}


def encoded(document):
    return (json.dumps(document, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def documents(family="registry"):
    matrix, solution = FAMILIES[family]
    return json.loads((RESULTS / matrix).read_bytes()), json.loads((RESULTS / solution).read_bytes())


def rebind(matrix, solution):
    solution["matrix_artifact"]["sha256"] = sha(encoded(matrix))


def reject_in_api_and_cli(tmp_path, matrix, solution):
    """Reach business checks with a valid byte binding and preserve all inputs."""
    rebind(matrix, solution)
    matrix_bytes, solution_bytes = encoded(matrix), encoded(solution)
    matrix_path, solution_path, output = (tmp_path / name for name in ("matrix.json", "solution.json", "report.json"))
    matrix_path.write_bytes(matrix_bytes)
    solution_path.write_bytes(solution_bytes)
    output.write_bytes(b"previous certificate")
    with pytest.raises(ValueError):
        oracle.verify(matrix, solution)
    flags = ["-" + "O" * sys.flags.optimize] if sys.flags.optimize else []
    result = subprocess.run([sys.executable, *flags, str(ORACLE), "--matrix", str(matrix_path),
                             "--solution", str(solution_path), "--output", str(output)],
                            capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "VERIFIED" not in result.stdout
    assert output.read_bytes() == b"previous certificate"
    assert matrix_path.read_bytes() == matrix_bytes
    assert solution_path.read_bytes() == solution_bytes
    assert set(tmp_path.iterdir()) == {matrix_path, solution_path, output}
    output.unlink()
    result = subprocess.run([sys.executable, *flags, str(ORACLE), "--matrix", str(matrix_path),
                             "--solution", str(solution_path), "--output", str(output)],
                            capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "VERIFIED" not in result.stdout
    assert not output.exists()
    assert set(tmp_path.iterdir()) == {matrix_path, solution_path}


@pytest.mark.parametrize("family", FAMILIES)
def test_authentic_v4_documents_accepted(family, tmp_path):
    matrix, solution = documents(family)
    assert oracle.verify(matrix, solution)["verdict"] == "VERIFIED"
    matrix_path, solution_path = (tmp_path / name for name in ("matrix.json", "solution.json"))
    matrix_path.write_bytes((RESULTS / FAMILIES[family][0]).read_bytes())
    solution_path.write_bytes((RESULTS / FAMILIES[family][1]).read_bytes())
    flags = ["-" + "O" * sys.flags.optimize] if sys.flags.optimize else []
    output = tmp_path / "report.json"
    result = subprocess.run([sys.executable, *flags, str(ORACLE), "--matrix", str(matrix_path),
                             "--solution", str(solution_path), "--output", str(output)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_bytes())["verdict"] == "VERIFIED"


def test_m37_duplicate_registry_reference(tmp_path):
    matrix, solution = documents()
    record = matrix["opponent_registry_records"]["same_aggregate_different_combo_seat0"]
    record["revision"] = record["registry_ref"]["revision"] = "v2"
    source = {key: value for key, value in matrix.items() if key not in DERIVED}
    raw = json.dumps(source, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                     allow_nan=False).encode()
    matrix["native_certificates"]["source_matrix_sha256"] = sha(raw)
    reject_in_api_and_cli(tmp_path, matrix, solution)


def test_loader_rejects_registry_markers_removed_from_versioned_models(tmp_path):
    from expanded_minimax_analysis import load_matrix

    matrix, _ = documents()
    for field in ("registry_revision", "registry_source_matrix_sha256", "opponent_registry_records"):
        del matrix[field]
    matrix["artifact_generation"] = "hybrid-policy-discovery-v4"
    source = {key: value for key, value in matrix.items() if key not in DERIVED}
    matrix["native_certificates"]["source_matrix_sha256"] = sha(json.dumps(
        source, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode())
    path = tmp_path / "matrix.json"
    path.write_bytes(encoded(matrix))
    with pytest.raises(ValueError, match="unexpected matrix registry metadata or versioned identity"):
        load_matrix(path)


@pytest.mark.parametrize("mutation, message", [
    ("duplicate", "duplicate matrix registry reference"),
    ("alias", "matrix registry model key differs"),
    ("reference", "matrix registry record revision differs"),
    ("record-type", "matrix registry model identity differs"),
    ("policy", "matrix registry policy binding differs"),
    ("record-hash", "invalid matrix registry policy or record hash"),
    ("behavior-hash", "invalid matrix registry policy or record hash"),
    ("seat", "invalid matrix registry seat"),
    ("source-digest", "invalid matrix registry source digest"),
    ("missing-record", "matrix registry identities differ"),
    ("generation", "matrix generation conflicts with schema"),
])
def test_loader_rejects_invalid_registry_contract(tmp_path, mutation, message):
    from expanded_minimax_analysis import load_matrix

    matrix, _ = documents()
    key = "same_aggregate_different_combo_seat0"
    record = matrix["opponent_registry_records"][key]
    if mutation == "duplicate":
        record["revision"] = record["registry_ref"]["revision"] = "v2"
    elif mutation == "alias":
        record["model_id"] = record["registry_ref"]["model_id"] = "different_identity"
    elif mutation == "reference":
        record["registry_ref"]["revision"] = "v2"
    elif mutation == "record-type":
        matrix["opponent_registry_records"][key] = None
    elif mutation == "policy":
        record["full_policy_artifact_hash"] = "sha256:" + "0" * 64
    elif mutation == "record-hash":
        record["record_hash"] = "invalid"
    elif mutation == "behavior-hash":
        record["behavioral_policy_hash"] = "invalid"
    elif mutation == "seat":
        record["seat"] = False
    elif mutation == "source-digest":
        matrix["registry_source_matrix_sha256"] = "invalid"
    elif mutation == "missing-record":
        del matrix["opponent_registry_records"][key]
    else:
        matrix["artifact_generation"] = "unknown"
    source = {key: value for key, value in matrix.items() if key not in DERIVED}
    matrix["native_certificates"]["source_matrix_sha256"] = sha(json.dumps(
        source, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode())
    path = tmp_path / "matrix.json"
    path.write_bytes(encoded(matrix))
    with pytest.raises(ValueError, match=message):
        load_matrix(path)


@pytest.mark.parametrize("family", FAMILIES)
def test_loader_accepts_authentic_registry_contract(family):
    from expanded_minimax_analysis import load_matrix

    matrix, provenance = load_matrix(RESULTS / FAMILIES[family][0])
    assert matrix and provenance["native_count"] > 0


@pytest.mark.parametrize("field,value", [
    ("semantic_sha256", "0" * 64),  # M38
    ("native_count", 0),            # M39
    ("model_policy_hashes", {}),     # M40
    ("candidate_policy_hashes", {}),  # M41
], ids=["m38-semantic", "m39-count", "m40-models", "m41-candidates"])
def test_declared_provenance_mutations(tmp_path, field, value):
    matrix, solution = documents()
    solution["matrix_artifact"][field] = value
    reject_in_api_and_cli(tmp_path, matrix, solution)


@pytest.mark.parametrize("value", [None, False, True, "", "72", 72.0, -1, [], {}])
def test_native_count_requires_exact_nonnegative_integer(tmp_path, value):
    matrix, solution = documents()
    solution["matrix_artifact"]["native_count"] = value
    reject_in_api_and_cli(tmp_path, matrix, solution)


@pytest.mark.parametrize("field", ["semantic_sha256", "native_count", "model_policy_hashes",
                                    "candidate_policy_hashes", "native_certificate_scope", "source_policy_rows"])
def test_required_v4_provenance_field_cannot_be_removed(tmp_path, field):
    matrix, solution = documents()
    del solution["matrix_artifact"][field]
    reject_in_api_and_cli(tmp_path, matrix, solution)


@pytest.mark.parametrize("mutation", ["short-hash", "substitute-model", "swap-candidates", "extra-model",
                                      "overlapping-policy-rows", "duplicate-ledger-pair", "ledger-count-bool",
                                      "alias", "conflicting-revision", "scope-and-revision"])
def test_additional_provenance_and_registry_inconsistencies(tmp_path, mutation):
    matrix, solution = documents()
    artifact = solution["matrix_artifact"]
    models = list(artifact["model_policy_hashes"])
    candidates = list(artifact["candidate_policy_hashes"])
    if mutation == "short-hash":
        artifact["model_policy_hashes"][models[0]] = "sha256:abc"
    elif mutation == "substitute-model":
        artifact["model_policy_hashes"][models[0]] = artifact["model_policy_hashes"][models[1]]
    elif mutation == "swap-candidates":
        hashes = artifact["candidate_policy_hashes"]
        hashes[candidates[0]], hashes[candidates[1]] = hashes[candidates[1]], hashes[candidates[0]]
    elif mutation == "extra-model":
        artifact["model_policy_hashes"]["extra"] = artifact["model_policy_hashes"][models[0]]
    elif mutation == "overlapping-policy-rows":
        matrix["source_policy_hashes"][next(iter(matrix["candidate_policy_hashes"]))] = "sha256:" + "0" * 64
    elif mutation == "duplicate-ledger-pair":
        records = matrix["native_certificates"]["certificates"]
        records[1] = copy.deepcopy(records[0])
    elif mutation == "ledger-count-bool":
        matrix["native_certificates"]["native_certificate_count"] = True
    elif mutation == "alias":
        record = matrix["opponent_registry_records"]["same_aggregate_different_combo_seat0"]
        record["registry_ref"]["model_id"] += "@v1"
    elif mutation == "conflicting-revision":
        record = matrix["opponent_registry_records"]["same_aggregate_different_combo_seat0"]
        record["registry_ref"]["revision"] = "v2"
    else:
        del artifact["native_certificate_scope"]
        del solution["matrix_revision"]
    reject_in_api_and_cli(tmp_path, matrix, solution)
