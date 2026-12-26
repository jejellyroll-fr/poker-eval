"""Synthetic tests for the shared native process boundary."""

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/strategy_generalization"))
from native_process import (
    NativeProcessError,
    NativeTimeoutError,
    run_native_json,
    run_native_process,
    strict_json,
)
from native_test_tools import native_script


def test_native_json_preserves_arguments_and_cwd(tmp_path):
    tool = native_script(tmp_path, "import json,os,sys; print(json.dumps([os.getcwd(),sys.argv[2]]))")
    result = run_native_process([str(tool), "--board", "space ü ; $HOME"], timeout=5, cwd=tmp_path)
    import json
    assert json.loads(result.stdout) == [str(tmp_path.resolve()), "space ü ; $HOME"]


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True])
def test_invalid_timeout_is_rejected(timeout):
    with pytest.raises(NativeProcessError, match="timeout"):
        run_native_process([sys.executable, "-c", "print(1)"], timeout=timeout)


def test_timeout_and_failure_are_bounded(tmp_path):
    tool = native_script(tmp_path, "import time; time.sleep(20)")
    start = time.monotonic()
    with pytest.raises(NativeTimeoutError):
        run_native_process([str(tool), "--board"], timeout=0.15, cwd=tmp_path)
    assert time.monotonic() - start < 5
    tool = native_script(tmp_path, "import sys; print('private'); sys.exit(7)")
    with pytest.raises(NativeProcessError, match="code 7") as error:
        run_native_process([str(tool), "--board"], timeout=5)
    assert "private" not in str(error.value)
    with pytest.raises(NativeProcessError):
        run_native_process([str(tmp_path / "missing")], timeout=5)


@pytest.mark.parametrize("payload", ['{"x":1,"x":2}', '{"x":NaN}', '{"x":Infinity}', '[]', ''])
def test_strict_json_rejects_invalid_documents(payload):
    with pytest.raises(NativeProcessError):
        strict_json(payload)


def test_sync_adapter_inside_event_loop(tmp_path):
    tool = native_script(tmp_path, "print('{}')")
    async def invoke():
        return run_native_json([str(tool), "--board"], timeout=5)
    assert asyncio.run(invoke()) == {}


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_output_limit_does_not_deadlock(monkeypatch, stream, tmp_path):
    import native_process

    monkeypatch.setattr(native_process, "MAX_OUTPUT_BYTES", 4096)
    tool = native_script(tmp_path, f"import sys; sys.{stream}.buffer.write(b'x' * 4000000)")
    start = time.monotonic()
    with pytest.raises(NativeProcessError, match="output limit"):
        run_native_process(
            [str(tool), "--board"],
            timeout=2,
        )
    assert time.monotonic() - start < 7
