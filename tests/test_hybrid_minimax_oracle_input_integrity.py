"""Synthetic file replacement regressions for the independent oracle."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import verify_hybrid_minimax_oracle as oracle


def test_failed_atomic_publication_preserves_previous_report(tmp_path, monkeypatch):
    output = tmp_path / "report.json"
    output.write_bytes(b"previous report")

    def fail_replace(source, destination):
        raise OSError("simulated publication failure")

    monkeypatch.setattr(oracle.os, "replace", fail_replace)
    with pytest.raises(OSError):
        oracle._publish_report(output, "new report")
    assert output.read_bytes() == b"previous report"
    assert list(tmp_path.iterdir()) == [output]


@pytest.mark.parametrize("witness", [{"m0": 1.1, "m1": -0.1}, {"m0": 0.9, "m1": 0.1}])
def test_invalid_or_nonoptimal_dual_is_rejected(tmp_path, monkeypatch, witness):
    paths = synthetic_inputs(tmp_path)
    paths["witness"].write_text(json.dumps(witness))
    with pytest.raises(ValueError):
        run_oracle(monkeypatch, paths, tmp_path / "report.json")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def synthetic_inputs(tmp_path):
    matrix = {"metadata": "échantillon", "candidate_ev_by_model_chips": {
        "A": {"m0": 10.0, "m1": 0.0},
        "B": {"m0": 0.0, "m1": 10.0},
    }}
    paths = {name: tmp_path / (name + ".json") for name in ("matrix", "solution", "witness")}
    # Deliberately retain whitespace and a newline in the hashed representation.
    paths["matrix"].write_bytes((json.dumps(matrix, indent=3, ensure_ascii=False) + "\r\n").encode())
    solution = {
        "candidate_ids": ["A", "B"],
        "opponent_model_ids": ["m0", "m1"],
        "candidate_ev_by_model_chips": matrix["candidate_ev_by_model_chips"],
        "candidate_weights": {"A": 0.5, "B": 0.5},
        "regret_by_pure_candidate_and_model_chips": {
            "A": {"m0": 0.0, "m1": 10.0},
            "B": {"m0": 10.0, "m1": 0.0},
        },
        "worst_case_expected_regret_chips": 5.0,
        "active_worst_case_models": ["m0", "m1"],
        "matrix_artifact": {"sha256": sha(paths["matrix"].read_bytes())},
        "matrix_revision": "synthetic",
    }
    paths["solution"].write_bytes((json.dumps(solution, indent=2) + "\n").encode())
    paths["witness"].write_bytes(b'{ "m0": 0.5, "m1": 0.5 }\n')
    return paths


def run_oracle(monkeypatch, paths, output):
    monkeypatch.setattr(sys, "argv", [
        "oracle", "--matrix", str(paths["matrix"]), "--solution", str(paths["solution"]),
        "--dual-witness", str(paths["witness"]), "--output", str(output),
    ])
    return oracle.main()


@pytest.mark.parametrize("replaced", ["matrix", "solution", "witness"])
@pytest.mark.parametrize("change", ["in_place", "atomic_replace"])
def test_cli_certifies_the_same_bytes_it_hashes(tmp_path, monkeypatch, replaced, change):
    paths = synthetic_inputs(tmp_path)
    original = {key: path.read_bytes() for key, path in paths.items()}
    target = paths[replaced]
    # Replace the path immediately after its first read, using an atomic rename.
    # Both read_bytes and read_text are intercepted for pre-fix implementations.
    read_bytes, read_text = Path.read_bytes, Path.read_text
    reads = []

    def replace_after_read(path):
        if path == target:
            reads.append(path)
            if len(reads) == 1:
                if change == "atomic_replace":
                    replacement = tmp_path / "replacement.json"
                    replacement.write_bytes(b"{}")
                    replacement.replace(path)
                else:
                    path.write_bytes(b"{}")

    def intercept_bytes(path):
        data = read_bytes(path)
        replace_after_read(path)
        return data

    def intercept_text(path, *args, **kwargs):
        data = read_text(path, *args, **kwargs)
        replace_after_read(path)
        return data

    monkeypatch.setattr(Path, "read_bytes", intercept_bytes)
    monkeypatch.setattr(Path, "read_text", intercept_text)
    output = tmp_path / "result.json"
    assert run_oracle(monkeypatch, paths, output) == 0
    result = json.loads(output.read_text())
    assert result["verdict"] == "VERIFIED"
    assert result["matrix_sha256"] == sha(original["matrix"])
    assert result["solution_sha256"] == sha(original["solution"])
    assert result["dual_witness_sha256"] == sha(original["witness"])
    assert len(reads) == 1
    assert read_bytes(target) == b"{}"


def test_matrix_binding_uses_original_bytes_not_reserialized_json(tmp_path, monkeypatch):
    paths = synthetic_inputs(tmp_path)
    raw = paths["matrix"].read_bytes()
    canonical = json.dumps(json.loads(raw), sort_keys=True).encode()
    assert sha(raw) != sha(canonical)
    output = tmp_path / "result.json"
    assert run_oracle(monkeypatch, paths, output) == 0
    assert json.loads(output.read_text())["matrix_sha256"] == sha(raw)


def test_wrong_matrix_binding_never_writes_certificate(tmp_path, monkeypatch):
    paths = synthetic_inputs(tmp_path)
    solution = json.loads(paths["solution"].read_bytes())
    solution["matrix_artifact"]["sha256"] = "0" * 64
    paths["solution"].write_text(json.dumps(solution))
    output = tmp_path / "result.json"
    output.write_bytes(b"existing certificate")
    with pytest.raises(oracle.OracleError, match="different full matrix generation"):
        run_oracle(monkeypatch, paths, output)
    assert output.read_bytes() == b"existing certificate"


@pytest.mark.parametrize("source", ["matrix", "solution", "witness"])
def test_output_cannot_overwrite_an_input_via_alias(tmp_path, monkeypatch, source):
    paths = synthetic_inputs(tmp_path)
    original = paths[source].read_bytes()
    alias = tmp_path / "alias.json"
    alias.hardlink_to(paths[source])
    with pytest.raises(oracle.OracleError, match="output must differ"):
        run_oracle(monkeypatch, paths, alias)
    assert paths[source].read_bytes() == original
