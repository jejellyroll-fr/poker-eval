"""Native JSON integrity is mandatory for every object and every hook."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/strategy_generalization"))
from native_process import MAX_JSON_DEPTH, NativeProcessError, strict_json
from solver_profiles import SolverProfileError, _run_json

DUPLICATES = [
    pytest.param('{"a":1,"a":2}', id="root"),
    pytest.param('{"nested":{"a":1,"a":2}}', id="nested"),
    pytest.param('{"items":[{"x":1,"x":2}]}', id="array"),
    pytest.param(r'{"a":1,"\u0061":2}', id="escaped-unicode"),
    pytest.param('{"a":1,"a":1}', id="same-value"),
    pytest.param('{"outer":[{"inner":{"a":1,"a":2}}]}', id="deep"),
]


def _strict_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SolverProfileError("duplicate key")
        result[key] = value
    return result


@pytest.mark.parametrize("output", DUPLICATES)
@pytest.mark.parametrize("hook_mode", ["omitted", "none", "permissive", "strict"])
def test_duplicate_keys_are_always_rejected(output, hook_mode):
    hooks = {
        "omitted": {},
        "none": {"object_pairs_hook": None},
        "permissive": {"object_pairs_hook": dict},
        "strict": {"object_pairs_hook": _strict_pairs},
    }
    completed = SimpleNamespace(returncode=0, stdout=output)
    with patch("solver_profiles.run_native_process", return_value=completed) as run:
        with pytest.raises(SolverProfileError) as error:
            _run_json(["synthetic-tool", "--board", "synthetic"], 1, "test", **hooks[hook_mode])
        run.assert_called_once()
    assert output not in str(error.value)
    with pytest.raises(NativeProcessError):
        strict_json(output)


@pytest.mark.parametrize("output", [
    "NaN", '{"a":NaN}', '{"a":Infinity}', '{"a":-Infinity}',
    '{"a":1e9999}', '{"a":-1e9999}', "", "{", '{"a":1}{"b":2}',
    "[]", "null", "[" * 2000 + "]" * 2000,
])
def test_invalid_native_json_is_a_business_error_without_payload(output):
    completed = SimpleNamespace(returncode=0, stdout=output)
    with (
        patch("solver_profiles.run_native_process", return_value=completed),
        pytest.raises(SolverProfileError) as error,
    ):
        _run_json(["synthetic-tool"], 1, "test", object_pairs_hook=dict)
    if output:
        assert output not in str(error.value)


def test_valid_unicode_and_custom_hook_are_preserved():
    output = '{"é":{"日本":2},"list":[{"x":3}]}'
    seen = []

    def annotate(pairs):
        seen.append(tuple(key for key, _ in pairs))
        return dict(pairs)

    completed = SimpleNamespace(returncode=0, stdout=output)
    with patch("solver_profiles.run_native_process", return_value=completed) as run:
        result = _run_json(["synthetic-tool"], 1, "test", object_pairs_hook=annotate)
    assert result == json.loads(output)
    assert seen == [("日本",), ("x",), ("é", "list")]
    run.assert_called_once()


def test_native_json_nesting_is_bounded_before_decoding():
    at_limit = '{"a":' * MAX_JSON_DEPTH + '0' + '}' * MAX_JSON_DEPTH
    too_deep = '{"a":' + at_limit + '}'
    assert isinstance(strict_json(at_limit), dict)
    with pytest.raises(NativeProcessError, match="nesting limit"):
        strict_json(too_deep)


def test_nesting_characters_in_strings_do_not_count():
    value = 'quoted " and backslash \\ ' + '[{' * MAX_JSON_DEPTH
    assert strict_json(json.dumps({"value": value})) == {"value": value}
