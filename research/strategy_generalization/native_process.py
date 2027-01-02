"""Bounded native process execution and strict JSON decoding for research tools."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import signal
import tempfile
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_OUTPUT_BYTES = 16 * 1024 * 1024
MAX_JSON_DEPTH = 64


class NativeProcessError(ValueError):
    """The native operation failed without exposing its output."""


class NativeTimeoutError(NativeProcessError):
    """The native operation exceeded its deadline."""


@dataclass(frozen=True)
class NativeResult:
    stdout: str
    returncode: int


def native_certifier_name(*, platform: str | None = None) -> str:
    """Return the certifier filename for the target operating system."""
    platform = os.name if platform is None else platform
    if platform not in {"nt", "posix"}:
        raise ValueError("unsupported native platform")
    return "pe-plo4-certify.exe" if platform == "nt" else "pe-plo4-certify"


def native_certifier_paths(root: Path, *, platform: str | None = None) -> tuple[Path, Path]:
    """Return the two supported certifier locations, without resolving them."""
    name = native_certifier_name(platform=platform)
    return (root / "build/release/tools" / name, root / "build-economic/tools" / name)


_CERTIFIER_OPTIONS = ("--tree-manifest", "--frozen-strategy", "--range0", "--range1",
                      "--max-iterations")
_LANE_OPTIONS = ("--board", "--pot", "--stack", "--invested", "--big-blind",
                 "--bet-fractions", "--raise-fractions", "--min-raise", "--combos",
                 "--iterations", "--exploitability-interval", "--algorithm", "--seed",
                 "--range0", "--range1", "--tree-manifest", "--frozen-strategy")


def _validate_native_arguments(executable: Path, directory: Path, arguments: list[str]) -> None:
    """Validate the complete option sequence produced by the native callers."""
    lane_name = "pe-plo4-lane-a.exe" if os.name == "nt" else "pe-plo4-lane-a"
    options = _LANE_OPTIONS if executable.name == lane_name else _CERTIFIER_OPTIONS
    if executable.name == lane_name and "--training-priors" in arguments[::2]:
        index = options.index("--seed")
        options = options[:index] + ("--training-priors",) + options[index:]
    if len(arguments) != 2 * len(options) or tuple(arguments[::2]) != options:
        raise NativeProcessError("unsupported native invocation argument structure")
    values = dict(zip(options, arguments[1::2]))
    if any(not value or value.startswith("--") for value in values.values()):
        raise NativeProcessError("invalid native argument value")
    if executable.name == lane_name:
        if values.get("--training-priors", "weighted") not in ("weighted", "legacy-unweighted"):
            raise NativeProcessError("invalid native training priors")
        board = values["--board"]
        cards = [board[index:index + 2] for index in range(0, len(board), 2)]
        if (len(board) != 10 or len(set(cards)) != 5
                or any(card[0] not in "23456789TJQKA" or card[1] not in "cdhs"
                       for card in cards)):
            raise NativeProcessError("invalid native board")
    for option in ("--tree-manifest", "--frozen-strategy"):
        path = Path(values[option])
        if ".." in path.parts or path.suffix.lower() != ".json":
            raise NativeProcessError("invalid native JSON path")
        path = path if path.is_absolute() else directory / path
        if not path.parent.is_dir() or path.is_symlink():
            raise NativeProcessError("invalid native JSON path")
        if executable.name != lane_name and not path.is_file():
            raise NativeProcessError("native input JSON file is missing")


def _validate_json_depth(data: str) -> None:
    """Bound container nesting before the JSON decoder allocates nested objects."""
    depth = 0
    in_string = False
    escaped = False
    for character in data:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise NativeProcessError("native JSON nesting limit exceeded")
        elif character in "]}":
            depth -= 1


def strict_json(
    data: str, *, object_pairs_hook: Callable[[list[tuple[str, Any]]], Any] | None = None,
) -> dict[str, Any]:
    """Decode an object strictly before applying an optional object hook."""
    _validate_json_depth(data)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise NativeProcessError("duplicate JSON key")
            result[key] = value
        return result if object_pairs_hook is None else object_pairs_hook(pairs)

    def finite(value):
        raise NativeProcessError("nonfinite JSON value")

    try:
        def finite_float(value):
            number = float(value)
            if not math.isfinite(number):
                finite(value)
            return number

        result = json.loads(data, object_pairs_hook=unique, parse_constant=finite,
                            parse_float=finite_float)
    except NativeProcessError:
        raise
    except (ValueError, RecursionError) as error:
        raise NativeProcessError("invalid native JSON") from error
    if not isinstance(result, dict):
        raise NativeProcessError("native JSON must be an object")
    return result


async def _read_limited(stream: asyncio.StreamReader) -> bytes:
    data = bytearray()
    while chunk := await stream.read(65536):
        data.extend(chunk)
        if len(data) > MAX_OUTPUT_BYTES:
            raise NativeProcessError("native output limit exceeded")
    return bytes(data)


async def _discard(stream: asyncio.StreamReader) -> None:
    while await stream.read(65536):
        pass


async def _execute(executable: Path, directory: Path, arguments: list[str],
                   env: Mapping[str, str] | None, timeout: float) -> NativeResult:
    process = None
    readers = []
    finished = False
    try:
        async with asyncio.timeout(timeout):
            if not arguments or arguments[0] not in {"--board", "--tree-manifest"}:
                raise NativeProcessError("unsupported native invocation")
            stable_build = executable in native_certifier_paths(directory)
            working_directory = directory if stable_build else executable.parent
            # Pass the validated native option explicitly and launch the resolved
            # executable directly, with no shell or path search.
            if arguments[0] == "--board":
                process = await asyncio.create_subprocess_exec(
                    str(executable), "--board", *arguments[1:], cwd=str(working_directory),
                    env=env, shell=False, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    start_new_session=os.name == "posix")
            else:
                process = await asyncio.create_subprocess_exec(
                    str(executable), "--tree-manifest", *arguments[1:], cwd=str(working_directory),
                    env=env, shell=False, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    start_new_session=os.name == "posix")
            if process.stdout is None or process.stderr is None:
                raise NativeProcessError("native output pipes unavailable")
            readers = [asyncio.create_task(_read_limited(process.stdout)),
                       asyncio.create_task(_read_limited(process.stderr))]
            stdout, _ = await asyncio.gather(*readers)
            code = await process.wait()
        finished = True
        if code:
            raise NativeProcessError(f"native process exited with code {code}")
        try:
            return NativeResult(stdout.decode("utf-8"), code)
        except UnicodeDecodeError as error:
            raise NativeProcessError("native output is not UTF-8") from error
    except TimeoutError as error:
        raise NativeTimeoutError("native process timed out") from error
    finally:
        for reader in readers:
            if not reader.done():
                reader.cancel()
        if readers:
            await asyncio.gather(*readers, return_exceptions=True)
        if process is not None and not finished:
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                elif process.returncode is None:
                    process.kill()
            except ProcessLookupError:
                pass
            # Drain the pipes after cancellation so a paused pipe cannot
            # prevent process.wait() from completing on output overflow.
            try:
                await asyncio.wait_for(
                    asyncio.gather(*(_discard(stream) for stream in (process.stdout, process.stderr)
                                     if stream is not None), process.wait()),
                    timeout=5,
                )
            except TimeoutError:
                # A detached descendant may still hold a pipe open.
                transport = getattr(process, "_transport", None)
                if transport is not None:
                    transport.close()


def run_native_process(command: Sequence[str], *, timeout: float,
                       cwd: Path | None = None,
                       env: Mapping[str, str] | None = None) -> NativeResult:
    """Run an explicit executable without a shell and with bounded output."""
    if (isinstance(command, (str, bytes)) or not command or
            not command[0] or any(not isinstance(arg, str) or "\0" in arg for arg in command)):
        raise NativeProcessError("invalid native argument sequence")
    if isinstance(timeout, bool) or not isinstance(timeout, (float, int)) or not (
            math.isfinite(timeout) and timeout > 0):
        raise NativeProcessError("native timeout must be positive and finite")
    try:
        directory = (cwd or Path.cwd()).resolve(strict=True)
        executable = Path(command[0])
        if not executable.is_absolute():
            executable = directory / executable
        executable = executable.resolve(strict=True)
        allowed_names = {"pe-plo4-lane-a.exe" if os.name == "nt" else "pe-plo4-lane-a",
                         native_certifier_name()}
        if not directory.is_dir() or not executable.is_file() or executable.name not in allowed_names:
            raise NativeProcessError("invalid native executable or directory")

        arguments = list(command[1:])
        _validate_native_arguments(executable, directory, arguments)
        # Resolve only native file options against the caller's working directory.
        stable_build = executable in native_certifier_paths(directory)
        for index in range(len(arguments) - 1):
            if not stable_build and arguments[index] in {"--tree-manifest", "--frozen-strategy", "--output"}:
                path = Path(arguments[index + 1])
                if not path.is_absolute():
                    arguments[index + 1] = str(directory / path)

        def execute():
            return asyncio.run(_execute(executable, directory, arguments, env, timeout))

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return execute()
        with ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(execute).result()
    except NativeProcessError:
        raise
    except (OSError, ValueError) as error:
        raise NativeProcessError("native process could not be started") from error


def run_native_json(command: Sequence[str], *, timeout: float,
                    cwd: Path | None = None) -> dict[str, Any]:
    return strict_json(run_native_process(command, timeout=timeout, cwd=cwd).stdout)


_REFERENCE_OPTIONS = (
    "--board", "--range0", "--range1", "--pot", "--stack", "--invested",
    "--big-blind", "--min-raise", "--first-to-act", "--bet-fractions",
    "--raise-fractions", "--iterations", "--exploitability-interval",
    "--seed", "--algorithm", "--tree-manifest", "--frozen-strategy", "--output",
)


@contextmanager
def verified_reference_lane(binary: bytes, expected_sha256: str):
    """Keep one private executable snapshot and verify it around every invocation."""
    def digest(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    if not isinstance(binary, bytes) or digest(binary) != expected_sha256:
        raise NativeProcessError("reference executable identity mismatch")
    with tempfile.TemporaryDirectory(prefix="verified-reference-lane-") as directory:
        private = Path(directory).resolve()
        executable = private / ("pe-plo4-lane-a.exe" if os.name == "nt" else "pe-plo4-lane-a")
        executable.write_bytes(binary)
        executable.chmod(0o700)

        def metadata(path: Path) -> tuple[int, int, int, int, int]:
            stat = path.stat()
            return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns

        executable_metadata = metadata(executable)
        directory_metadata = metadata(private)

        def verify() -> None:
            try:
                unchanged = (not executable.is_symlink() and executable.is_file()
                             and metadata(executable) == executable_metadata
                             and metadata(private) == directory_metadata
                             and digest(executable.read_bytes()) == expected_sha256
                             and metadata(executable) == executable_metadata
                             and metadata(private) == directory_metadata)
            except OSError as error:
                raise NativeProcessError("reference executable changed") from error
            if not unchanged:
                raise NativeProcessError("reference executable changed")

        def invoke(arguments: Sequence[str], *, output_dir: Path, timeout: float) -> NativeResult:
            if (isinstance(arguments, (str, bytes))
                    or len(arguments) != 2 * len(_REFERENCE_OPTIONS)
                    or tuple(arguments[::2]) != _REFERENCE_OPTIONS
                    or any(not isinstance(v, str) or not v or chr(0) in v
                           for v in arguments)
                    or any(v.startswith("-") for v in arguments[1::2])):
                raise NativeProcessError("invalid reference arguments")
            board = arguments[1]
            cards = [board[i:i + 2] for i in range(0, len(board), 2)]
            if (len(board) != 10 or len(set(cards)) != 5
                    or any(c[0] not in "23456789TJQKA" or c[1] not in "cdhs" for c in cards)):
                raise NativeProcessError("invalid reference board")
            if not isinstance(timeout, (float, int)) or not math.isfinite(timeout) or timeout <= 0:
                raise NativeProcessError("invalid reference timeout")
            root = output_dir.resolve(strict=True)
            for value in arguments[-5::2]:
                path = Path(value)
                if (not path.is_absolute() or path.parent != root or path.is_symlink()
                        or path.exists() or path.suffix != ".json"):
                    raise NativeProcessError("invalid reference output path")
            verify()
            try:
                return asyncio.run(_execute(executable, root, list(arguments),
                                            {"LANG": "C", "LC_ALL": "C"}, timeout))
            finally:
                verify()

        verify()
        try:
            yield invoke
        finally:
            verify()
