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
from native_test_tools import native_lane_arguments, native_script


def test_native_json_preserves_arguments_and_cwd(tmp_path):
    tool = native_script(tmp_path, "import json,os,sys; print(json.dumps([os.getcwd(),sys.argv[sys.argv.index('--range0')+1]]))")
    result = run_native_process([str(tool), *native_lane_arguments(tmp_path, "space ü ; $HOME")], timeout=5, cwd=tmp_path)
    import json
    assert json.loads(result.stdout) == [str(tmp_path.resolve()), "space ü ; $HOME"]


def test_unsupported_invocation_never_launches(monkeypatch, tmp_path):
    import native_process

    tool = native_script(tmp_path, "print('{}')")
    async def unexpected_launch(*args, **kwargs):
        pytest.fail("unsupported invocation launched a process")

    monkeypatch.setattr(native_process.asyncio, "create_subprocess_exec", unexpected_launch)
    with pytest.raises(NativeProcessError, match="unsupported native invocation"):
        run_native_process([str(tool), "--unsupported"], timeout=5)


@pytest.mark.parametrize("defect", ["incomplete", "extra", "duplicate", "board", "path", "missing"])
def test_native_argument_structure_is_checked_before_launch(tmp_path, monkeypatch, defect):
    import os

    import native_process

    tool = tmp_path / ("pe-plo4-lane-a.exe" if os.name == "nt" else "pe-plo4-lane-a")
    tool.write_bytes(b"synthetic executable")
    tool.chmod(0o755)

    async def unexpected_launch(*args, **kwargs):
        pytest.fail("invalid arguments launched a process")

    monkeypatch.setattr(native_process, "_execute", unexpected_launch)
    arguments = native_lane_arguments(tmp_path)
    if defect == "incomplete":
        arguments.pop()
    elif defect == "extra":
        arguments.extend(["--unexpected", "value"])
    elif defect == "duplicate":
        arguments[2] = "--board"
    elif defect == "board":
        arguments[1] = "AsAsQdJcTs"
    elif defect == "path":
        arguments[arguments.index("--tree-manifest") + 1] = "../tree.json"
    else:
        arguments[arguments.index("--tree-manifest") + 1] = "--frozen-strategy"
    with pytest.raises(NativeProcessError, match="native"):
        run_native_process([str(tool), *arguments], timeout=5, cwd=tmp_path)


def test_certifier_requires_regular_input_files(tmp_path):
    import native_process

    tree = tmp_path / "tree.json"
    profile = tmp_path / "profile.json"
    tree.write_text("{}", encoding="utf-8")
    arguments = ["--tree-manifest", str(tree), "--frozen-strategy", str(profile),
                 "--range0", "AsAhKdKc:1", "--range1", "QcQdJhJd:1", "--max-iterations", "64"]
    executable = tmp_path / native_process.native_certifier_name()
    with pytest.raises(NativeProcessError, match="missing"):
        native_process._validate_native_arguments(executable, tmp_path, arguments)
    profile.write_text("{}", encoding="utf-8")
    native_process._validate_native_arguments(executable, tmp_path, arguments)


def test_launch_uses_the_resolved_executable(monkeypatch, tmp_path):
    import native_process

    tool = native_script(tmp_path / "space directory", "print('{}')")
    launch = asyncio.create_subprocess_exec
    calls = []

    async def record(*args, **kwargs):
        calls.append((args, kwargs))
        return await launch(*args, **kwargs)

    monkeypatch.setattr(native_process.asyncio, "create_subprocess_exec", record)
    assert run_native_json([str(tool), *native_lane_arguments(tmp_path)], timeout=5, cwd=tmp_path) == {}
    assert calls[0][0][0] == str(tool.resolve())
    assert calls[0][1]["shell"] is False


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan"), True])
def test_invalid_timeout_is_rejected(timeout):
    with pytest.raises(NativeProcessError, match="timeout"):
        run_native_process([sys.executable, "-c", "print(1)"], timeout=timeout)


def test_timeout_and_failure_are_bounded(tmp_path):
    tool = native_script(tmp_path, "import time; time.sleep(20)")
    start = time.monotonic()
    with pytest.raises(NativeTimeoutError):
        run_native_process([str(tool), *native_lane_arguments(tmp_path)], timeout=0.15, cwd=tmp_path)
    assert time.monotonic() - start < 5
    tool = native_script(tmp_path, "import sys; print('private'); sys.exit(7)")
    with pytest.raises(NativeProcessError, match="code 7") as error:
        run_native_process([str(tool), *native_lane_arguments(tmp_path)], timeout=5)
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
        return run_native_json([str(tool), *native_lane_arguments(tmp_path)], timeout=5)
    assert asyncio.run(invoke()) == {}


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_output_limit_does_not_deadlock(monkeypatch, stream, tmp_path):
    import native_process

    monkeypatch.setattr(native_process, "MAX_OUTPUT_BYTES", 4096)
    tool = native_script(tmp_path, f"import sys; sys.{stream}.buffer.write(b'x' * 4000000)")
    start = time.monotonic()
    with pytest.raises(NativeProcessError, match="output limit"):
        run_native_process(
            [str(tool), *native_lane_arguments(tmp_path)],
            timeout=2,
        )
    assert time.monotonic() - start < 7

def test_native_training_priors_are_bounded(tmp_path):
    import native_process

    executable = tmp_path / native_process.native_certifier_name().replace("certify", "lane-a")
    args = native_lane_arguments(tmp_path)
    index = args.index("--seed")
    args[index:index] = ["--training-priors", "legacy-unweighted"]
    native_process._validate_native_arguments(executable, tmp_path, args)
    args[index + 1] = "unknown"
    with pytest.raises(NativeProcessError, match="training priors"):
        native_process._validate_native_arguments(executable, tmp_path, args)
