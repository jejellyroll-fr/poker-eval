"""Contract tests for the shared native JSON runner and hybrid execution."""
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/strategy_generalization"))
from certify_hybrid_policy_discovery import _unique_object
from solver_profiles import SolverProfileError, _run_json


def test_legacy_signature_and_structured_arguments():
    value = "literal ; $HOME *"
    result = _run_json(
        [sys.executable, "-c", "import json,sys; print(json.dumps({'arg':sys.argv[1]}))", value],
        10, "test",
    )
    assert result == {"arg": value}


@pytest.mark.parametrize("name", ["space directory", "échec 日本"])
def test_explicit_cwd_is_independent_of_caller(tmp_path, name):
    directory = tmp_path / name
    directory.mkdir()
    result = _run_json(
        [sys.executable, "-c", "import os,json; print(json.dumps({'cwd':os.getcwd()}))"],
        10, "test", cwd=directory,
    )
    assert Path(result["cwd"]).resolve() == directory.resolve()


def test_shell_is_disabled():
    completed = SimpleNamespace(returncode=0, stdout='{"ok":true}')
    with patch("solver_profiles.subprocess.run", return_value=completed) as run:
        assert _run_json(["tool", "a; b"], 1, "test") == {"ok": True}
        assert run.call_args.args[0] == ["tool", "a; b"]
        assert run.call_args.kwargs["shell"] is False
        assert run.call_args.kwargs["timeout"] == 1


@pytest.mark.parametrize("command", ["tool", [], [""], ["tool", 1], ["tool", "bad" + chr(0) + "arg"]])
def test_invalid_command_rejected_before_launch(command):
    with patch("solver_profiles.subprocess.run") as run:
        with pytest.raises(SolverProfileError, match="argument list"):
            _run_json(command, 1, "test")
    run.assert_not_called()


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True])
def test_invalid_timeout_rejected_before_launch(timeout):
    with patch("solver_profiles.subprocess.run") as run:
        with pytest.raises(SolverProfileError, match="positive and finite"):
            _run_json(["tool"], timeout, "test")
    run.assert_not_called()


@pytest.mark.parametrize(("output", "message"), [
    ("", "empty JSON"), ("{", "invalid JSON"), ("[]", "JSON object"),
    ('{"a":1,"a":2}', "duplicate JSON key"),
])
def test_invalid_responses(output, message):
    with patch("solver_profiles.subprocess.run",
               return_value=SimpleNamespace(returncode=0, stdout=output)):
        with pytest.raises(SolverProfileError, match=message):
            _run_json(["tool"], 1, "test", object_pairs_hook=_unique_object)


def test_exit_error_does_not_expose_output():
    with patch("solver_profiles.subprocess.run",
               return_value=SimpleNamespace(returncode=7, stdout="sensitive", stderr="sensitive")):
        with pytest.raises(SolverProfileError, match="exit code 7") as error:
            _run_json(["tool"], 1, "test")
    assert "sensitive" not in str(error.value)


@pytest.mark.parametrize("error", [OSError("launch failed"), UnicodeDecodeError("utf8", b"x", 0, 1, "bad")])
def test_system_and_decoding_errors_preserve_cause(error):
    with patch("solver_profiles.subprocess.run", side_effect=error):
        with pytest.raises(SolverProfileError) as caught:
            _run_json(["tool"], 1, "test")
    assert caught.value.__cause__ is error


def test_real_process_timeout():
    with pytest.raises(SolverProfileError, match="timed out") as caught:
        _run_json([sys.executable, "-c", "import time; time.sleep(10)"], 0.1, "test")
    assert caught.value.__cause__ is not None
