"""Strict JSON rejection tests using synthetic oracle documents only."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from minimax_json import decode_json_object
from test_hybrid_minimax_oracle_input_integrity import run_oracle, synthetic_inputs


@pytest.mark.parametrize("raw", [
    b'{"a": 1, "a": 1}',
    b'{"a": 1, "a": 2}',
    b'{"nested": {"a": 1, "a": 2}}',
    b'{"a": 1, "\\u0061": 2}',
    b'{"nested": [{"\\u00e9": 1, "\xc3\xa9": 2}]}',
    b'{"v": NaN}',
    b'{"v": Infinity}',
    b'{"v": -Infinity}',
    b'{"v": 1e9999}',
    b'{"v": -1e9999}',
    b'',
    b'  \n',
    b'{"v": "\xff"}',
    b'{"v":',
    b'{"v": 1} {}',
    b'[]',
    b'null',
    b'"text"',
    b'42',
    b'true',
])
def test_strict_decoder_rejects_ambiguous_or_invalid_documents(raw):
    with pytest.raises(ValueError):
        decode_json_object(raw)


def test_strict_decoder_accepts_finite_unicode_document():
    assert decode_json_object('{"é": [1, 0.25, null, true]}'.encode()) == {
        "é": [1, 0.25, None, True]
    }


@pytest.mark.parametrize("target,field", [
    ("matrix", "candidate_ev_by_model_chips"),
    ("solution", "candidate_weights"),
    ("solution", "regret_by_pure_candidate_and_model_chips"),
    ("solution", "matrix_artifact"),
    ("solution", "matrix_revision"),
    ("witness", "m0"),
])
def test_cli_rejects_duplicate_fields_without_replacing_existing_report(
    tmp_path, monkeypatch, capsys, target, field
):
    paths = synthetic_inputs(tmp_path)
    raw = paths[target].read_bytes()
    # Add an identical duplicate at the first occurrence of this field.
    document = json.loads(raw)
    value = document[field]
    duplicate = (json.dumps(field) + ": " + json.dumps(value)).encode()
    raw = b"{" + duplicate + b"," + raw.lstrip()[1:]
    paths[target].write_bytes(raw)
    if target == "matrix":
        solution = json.loads(paths["solution"].read_bytes())
        import hashlib
        solution["matrix_artifact"]["sha256"] = hashlib.sha256(raw).hexdigest()
        paths["solution"].write_text(json.dumps(solution))
    output = tmp_path / "report.json"
    output.write_bytes(b"previous VERIFIED report")
    # main may propagate ValueError or return a nonzero exit status.
    try:
        status = run_oracle(monkeypatch, paths, output)
    except ValueError:
        pass
    else:
        assert status != 0
    assert output.read_bytes() == b"previous VERIFIED report"
    assert '"verdict": "VERIFIED"' not in capsys.readouterr().out


@pytest.mark.parametrize("field", ["candidate_ids", "opponent_model_ids"])
def test_cli_rejects_duplicate_identity_in_arrays(tmp_path, monkeypatch, field):
    paths = synthetic_inputs(tmp_path)
    solution = json.loads(paths["solution"].read_bytes())
    solution[field].append(solution[field][0])
    paths["solution"].write_text(json.dumps(solution))
    output = tmp_path / "report.json"
    with pytest.raises(ValueError):
        run_oracle(monkeypatch, paths, output)
    assert not output.exists()


@pytest.mark.parametrize("target,field,key,forged", [
    ("matrix", "candidate_ev_by_model_chips", "A", {"m0": 999, "m1": 999}),
    ("solution", "candidate_weights", "A", 0.95),
    ("solution", "regret_by_pure_candidate_and_model_chips", "A", {"m0": 999, "m1": 999}),
    ("solution", "matrix_artifact", "sha256", "forged"),
])
def test_cli_rejects_conflicting_nested_keys_even_when_last_value_is_valid(
    tmp_path, monkeypatch, target, field, key, forged
):
    import hashlib

    paths = synthetic_inputs(tmp_path)
    document = json.loads(paths[target].read_bytes())
    original_table = json.dumps(document[field])
    needle = json.dumps(key) + ": "
    replacement = needle + json.dumps(forged) + ", " + needle
    assert needle in original_table
    altered_table = original_table.replace(needle, replacement, 1)
    raw = json.dumps(document).replace(original_table, altered_table, 1).encode()
    paths[target].write_bytes(raw)
    if target == "matrix":
        solution = json.loads(paths["solution"].read_bytes())
        solution["matrix_artifact"]["sha256"] = hashlib.sha256(raw).hexdigest()
        paths["solution"].write_text(json.dumps(solution))
    output = tmp_path / "report.json"
    with pytest.raises(ValueError):
        run_oracle(monkeypatch, paths, output)
    assert not output.exists()


@pytest.mark.parametrize("target", ["matrix", "solution", "witness"])
@pytest.mark.parametrize("bad", [
    b'{"a": 1, "a": 2}', b'{"a": NaN}', b'{"a": 1e9999}', b'{"a": "\xff"}',
])
def test_cli_exits_nonzero_for_invalid_input(tmp_path, target, bad):
    import subprocess

    paths = synthetic_inputs(tmp_path)
    paths[target].write_bytes(bad)
    output = tmp_path / "report.json"
    output.write_bytes(b"previous VERIFIED report")
    command = [
        sys.executable, str(ROOT / "research/strategy_generalization/verify_hybrid_minimax_oracle.py"),
        "--matrix", str(paths["matrix"]), "--solution", str(paths["solution"]),
        "--dual-witness", str(paths["witness"]), "--output", str(output),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    assert completed.returncode != 0
    assert '"verdict": "VERIFIED"' not in completed.stdout
    assert output.read_bytes() == b"previous VERIFIED report"


@pytest.mark.parametrize("field", ["support", "active_worst_case_models"])
def test_oracle_rejects_duplicate_declared_support_and_active_models(field):
    from mixed_minimax_regret import solve_mixed_minimax_regret
    from verify_hybrid_minimax_oracle import verify

    ev = {"A": {"x": 2.0, "y": 0.0}, "B": {"x": 0.0, "y": 2.0}}
    solution = solve_mixed_minimax_regret(ev)
    solution[field].append(solution[field][0])
    with pytest.raises(ValueError, match="duplicate identities"):
        verify({"candidate_ev_by_model_chips": ev}, solution)


@pytest.mark.parametrize("value", [True, "1", None, float("inf")])
def test_oracle_rejects_non_numeric_objective(value):
    from mixed_minimax_regret import solve_mixed_minimax_regret
    from verify_hybrid_minimax_oracle import verify

    ev = {"A": {"x": 2.0, "y": 0.0}, "B": {"x": 0.0, "y": 2.0}}
    solution = solve_mixed_minimax_regret(ev)
    solution["worst_case_expected_regret_chips"] = value
    with pytest.raises(ValueError, match="reported objective"):
        verify({"candidate_ev_by_model_chips": ev}, solution)


def test_oracle_rejects_forged_reference_envelope():
    from mixed_minimax_regret import solve_mixed_minimax_regret
    from verify_hybrid_minimax_oracle import verify

    ev = {"A": {"x": 2.0, "y": 0.0}, "B": {"x": 0.0, "y": 2.0}}
    solution = solve_mixed_minimax_regret(ev)
    solution["per_model_best_candidate_ev_chips"]["x"] = -999
    with pytest.raises(ValueError, match="reference envelope differs"):
        verify({"candidate_ev_by_model_chips": ev}, solution)
