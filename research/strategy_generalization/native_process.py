"""Bounded native process execution and strict JSON decoding for research tools."""

from __future__ import annotations

import asyncio
import json
import math
import os
import signal
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_OUTPUT_BYTES = 16 * 1024 * 1024


class NativeProcessError(ValueError):
    """The native operation failed without exposing its output."""


class NativeTimeoutError(NativeProcessError):
    """The native operation exceeded its deadline."""


@dataclass(frozen=True)
class NativeResult:
    stdout: str
    returncode: int


def strict_json(data: str) -> dict[str, Any]:
    """Decode a JSON object without duplicate keys or nonfinite numbers."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise NativeProcessError("duplicate JSON key")
            result[key] = value
        return result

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
            # Preserve stable repository-relative certificate arguments when the
            # executable is one of the two supported builds. Other native tools
            # run beside the executable so loader-relative libraries remain valid.
            if os.name != "nt" and directory / "build/release/tools/pe-plo4-certify" == executable:
                process = await asyncio.create_subprocess_exec(
                    "./build/release/tools/pe-plo4-certify", *arguments, cwd=str(directory),
                    env=env, shell=False, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, start_new_session=(os.name == "posix"))
            elif os.name != "nt" and directory / "build-economic/tools/pe-plo4-certify" == executable:
                process = await asyncio.create_subprocess_exec(
                    "./build-economic/tools/pe-plo4-certify", *arguments, cwd=str(directory),
                    env=env, shell=False, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, start_new_session=(os.name == "posix"))
            elif os.name == "nt":
                # CreateProcess does not resolve its executable relative to cwd.
                if executable == directory / "build/release/tools/pe-plo4-certify.exe":
                    process = await asyncio.create_subprocess_exec(
                        "./build/release/tools/pe-plo4-certify.exe", *arguments,
                        executable=str(executable), cwd=str(directory), env=env, shell=False,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                elif executable == directory / "build-economic/tools/pe-plo4-certify.exe":
                    process = await asyncio.create_subprocess_exec(
                        "./build-economic/tools/pe-plo4-certify.exe", *arguments,
                        executable=str(executable), cwd=str(directory), env=env, shell=False,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                elif executable.name == "pe-plo4-lane-a.exe":
                    process = await asyncio.create_subprocess_exec(
                        "./pe-plo4-lane-a.exe", *arguments, executable=str(executable),
                        cwd=str(executable.parent), env=env, shell=False,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                else:
                    process = await asyncio.create_subprocess_exec(
                        "./pe-plo4-certify.exe", *arguments, executable=str(executable),
                        cwd=str(executable.parent), env=env, shell=False,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            elif executable.name == "pe-plo4-lane-a":
                process = await asyncio.create_subprocess_exec(
                    "./pe-plo4-lane-a", *arguments, cwd=str(executable.parent),
                    env=env, shell=False, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, start_new_session=True)
            else:
                process = await asyncio.create_subprocess_exec(
                    "./pe-plo4-certify", *arguments, cwd=str(executable.parent),
                    env=env, shell=False, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, start_new_session=True)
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
                    asyncio.gather(_discard(process.stdout), _discard(process.stderr), process.wait()),
                    timeout=5,
                )
            except TimeoutError:
                # A detached descendant may still hold a pipe open.
                process._transport.close()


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
        allowed_names = ({"pe-plo4-lane-a.exe", "pe-plo4-certify.exe"} if os.name == "nt"
                         else {"pe-plo4-lane-a", "pe-plo4-certify"})
        if not directory.is_dir() or not executable.is_file() or executable.name not in allowed_names:
            raise NativeProcessError("invalid native executable or directory")

        arguments = list(command[1:])
        # Resolve only native file options against the caller's working directory.
        stable_build = executable in {
            directory / "build/release/tools/pe-plo4-certify",
            directory / "build-economic/tools/pe-plo4-certify",
            directory / "build/release/tools/pe-plo4-certify.exe",
            directory / "build-economic/tools/pe-plo4-certify.exe",
        }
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
