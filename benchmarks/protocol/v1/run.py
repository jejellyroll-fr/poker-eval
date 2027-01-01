#!/usr/bin/env python3
"""Execute solver and verifier commands and emit one protocol v1 run record.

Commands are argument arrays (never shell strings). The runner measures the
solver subprocess, hashes the game manifest and strategy artifact, and accepts
quality only from the solver output JSON after an independent verifier exits
successfully and writes a verified report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from job_identity import compute_job_id
from validate import (
    canonical_hash,
    load,
    validate_document,
    validate_manifest,
    validate_report_for_manifest,
)

try:
    import resource
except ImportError:  # Windows has no resource module.
    resource = None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def peak_rss_bytes() -> int:
    """Return maximum resident set size for children launched by this process."""
    if resource is None or not (sys.platform == "darwin" or sys.platform.startswith("linux")):
        raise RuntimeError("peak-RSS collection currently supports Linux and macOS")
    value = int(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    # macOS reports bytes; Linux reports KiB.
    return value if sys.platform == "darwin" else value * 1024


def windows_peak_rss_bytes(process: subprocess.Popen) -> int:
    """Return the peak working set of a Windows child process, in bytes."""
    import ctypes
    from ctypes import wintypes

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ProcessMemoryCounters),
        wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    if not psapi.GetProcessMemoryInfo(process._handle, ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return int(counters.PeakWorkingSetSize)


def expand_command(command: list[str], values: dict[str, str]) -> list[str]:
    return [part.format_map(values) for part in command]


def run_command(
    command: list[str], cwd: Path, log_path: Path, timeout: float
) -> tuple[float, int | None]:
    started = time.perf_counter()
    windows_peak: int | None = None
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            stdout=log,
            stderr=subprocess.STDOUT,
            shell=False,
            start_new_session=(os.name != "nt"),
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        try:
            return_code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    shell=False,
                )
            else:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    process.kill()
            if os.name != "nt":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif process.poll() is None:
                process.kill()
            process.wait()
            raise
        if return_code != 0:
            raise subprocess.CalledProcessError(return_code, command)
        if os.name == "nt":
            windows_peak = windows_peak_rss_bytes(process)
    return time.perf_counter() - started, windows_peak


def run_path(run_dir: Path, name: str) -> Path:
    path = (run_dir / name).resolve()
    try:
        path.relative_to(run_dir)
    except ValueError as error:
        raise ValueError(f"run output path escapes --run-dir: {name!r}") from error
    return path


def require_fresh_outputs(paths: tuple[Path, ...]) -> None:
    existing = [str(path) for path in paths if path.exists() or path.is_symlink()]
    if existing:
        raise ValueError(
            "refusing to overwrite benchmark evidence; choose a fresh run directory: "
            + ", ".join(existing)
        )


def normalize_abstraction_model(model: dict, payload: dict) -> dict:
    """Normalize pe_abstraction_model_info() metadata for the v1 report."""
    result = dict(model)
    if "bucket_distribution" not in result and isinstance(
        payload.get("abstraction_bucket_distribution"), list
    ):
        result["bucket_distribution"] = payload["abstraction_bucket_distribution"]

    fingerprint = result.get("fingerprint_fnv1a64")
    if isinstance(fingerprint, int) and not isinstance(fingerprint, bool):
        if fingerprint < 0 or fingerprint >= 1 << 64:
            raise ValueError("abstraction_model fingerprint must fit in uint64")
        result["fingerprint_fnv1a64"] = f"{fingerprint:016x}"

    for field in ("preprocessing_timing_available", "lossy", "provenance_available"):
        value = result.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and value in (0, 1):
            result[field] = bool(value)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path, help="pe-benchmark-command/v1 JSON")
    parser.add_argument("--output", type=Path, required=True,
                        help="destination pe-benchmark-run/v1 JSON")
    parser.add_argument("--run-dir", type=Path, required=True,
                        help="directory for raw outputs and command logs")
    parser.add_argument("--cpu-model", help="exact host CPU model for provenance")
    parser.add_argument("--source-commit", help="immutable source commit for solver metadata")
    parser.add_argument("--working-directory", type=Path,
                        help="working directory for commands (defaults to the spec directory)")
    parser.add_argument("--expected-job-id", help="require the admitted semantic job identity")
    args = parser.parse_args()
    try:
        spec_path = args.spec.resolve()
        command_dir = args.working_directory.resolve() if args.working_directory else spec_path.parent
        spec = load(spec_path)
        errors = validate_document(spec, "command-run-spec.schema.json")
        if errors:
            raise ValueError("invalid command spec: " + "; ".join(errors))
        manifest_path = (spec_path.parent / spec["game_manifest"]).resolve()
        manifest = load(manifest_path)
        errors = validate_manifest(manifest, manifest_path)
        if errors:
            raise ValueError("invalid game manifest: " + "; ".join(errors))
        if args.expected_job_id and compute_job_id(spec, canonical_hash(manifest)) != args.expected_job_id:
            raise ValueError("command spec or game manifest differs from the admitted job_id")
        if spec["conditions"]["precision"] != manifest["precision"]:
            raise ValueError("command precision does not match the game manifest")
        if spec["solver"].get("commit") in {"", "unknown", "working-tree"}:
            if not args.source_commit:
                raise ValueError("solver.commit must identify an immutable source revision")
        if args.source_commit:
            spec["solver"]["commit"] = args.source_commit
        if args.cpu_model:
            spec["conditions"]["hardware"]["cpu"] = args.cpu_model

        run_dir = args.run_dir.resolve()
        run_dir.mkdir(parents=True, exist_ok=True)
        output_path = args.output.resolve()
        solver_output = run_path(run_dir, spec["solver_output"])
        artifact_path = run_path(run_dir, spec["strategy_artifact"])
        verifier_output = run_path(run_dir, spec["verifier_output"])
        solver_log = run_path(run_dir, "solver.log")
        verifier_log = run_path(run_dir, "verifier.log")
        run_outputs = (output_path, solver_output, artifact_path, verifier_output,
                       solver_log, verifier_log)
        if len(set(run_outputs)) != len(run_outputs):
            raise ValueError("report, raw outputs, and command logs must use distinct paths")
        require_fresh_outputs(run_outputs)
        tree_artifact = (manifest_path.parent /
                         manifest["action_tree"]["artifact"]).resolve()
        inputs = {spec_path, manifest_path, tree_artifact}
        if inputs.intersection(run_outputs):
            raise ValueError(
                "report, raw outputs, and command logs must not overwrite the spec, "
                "game manifest, or action-tree artifact"
            )
        for path in run_outputs:
            path.parent.mkdir(parents=True, exist_ok=True)
        values = {
            "game_manifest": str(manifest_path),
            "solver_output": str(solver_output),
            "strategy_artifact": str(artifact_path),
            "verifier_output": str(verifier_output),
            "run_dir": str(run_dir),
            "python": sys.executable,
            "repo_root": str(Path(__file__).resolve().parents[3]),
        }
        timeout = float(spec.get("timeout_seconds", 86400))
        solver_command = expand_command(spec["command"], values)
        solver_process_seconds, windows_peak = run_command(
            solver_command, command_dir, solver_log, timeout
        )
        solver_peak = windows_peak if windows_peak is not None else peak_rss_bytes()
        payload = load(solver_output)
        if not isinstance(payload, dict) or not isinstance(payload.get("quality"), dict):
            raise ValueError("solver output must contain a quality object")
        if not artifact_path.is_file():
            raise ValueError("solver did not write the declared strategy artifact")
        verifier_command = expand_command(spec["verifier_command"], values)
        verification_seconds, _ = run_command(
            verifier_command, command_dir, verifier_log, timeout
        )
        verifier = load(verifier_output)
        if not isinstance(verifier, dict) or verifier.get("status") != "verified":
            raise ValueError("independent verifier did not return status=verified")
        if payload.get("quality_estimate_source") == "verifier":
            measured = verifier.get("exploitability")
            if type(measured) not in (int, float) or not math.isfinite(measured) or measured < 0:
                raise ValueError("invalid verified quality estimate")
            payload["quality"]["estimate"] = measured
        abstraction_model = payload.get("abstraction_model")
        if abstraction_model is not None and not isinstance(abstraction_model, dict):
            raise ValueError("solver output abstraction_model must be an object")
        if abstraction_model is None and isinstance(payload.get("abstraction"), dict):
            # Accept the legacy solver-payload name for the same metadata.
            abstraction_model = payload["abstraction"]
        if abstraction_model is not None:
            abstraction_model = normalize_abstraction_model(abstraction_model, payload)
        report = {
            "schema": "pe-benchmark-run/v1",
            "run_id": spec["run_id"],
            "track": manifest["track"],
            "game_sha256": canonical_hash(manifest),
            "strategy_artifact_sha256": sha256_file(artifact_path),
            "solver": spec["solver"],
            "conditions": spec["conditions"],
            "quality": payload["quality"],
            "resources": {
                "wall_seconds": solver_process_seconds + verification_seconds,
                "solver_process_seconds": solver_process_seconds,
                "verification_seconds": verification_seconds,
                "peak_memory_bytes": solver_peak,
                "disk_bytes": artifact_path.stat().st_size,
            },
            "stop_cause": spec["stop_cause"],
            "verification": {
                "status": "verified",
                "verifier": verifier.get("verifier", "independent verifier"),
                "report_sha256": sha256_file(verifier_output),
                "limitations": verifier.get("limitations", []),
            },
        }
        if abstraction_model is not None:
            report["abstraction_model"] = abstraction_model
        for field in ("solve_seconds", "preprocess_seconds", "br_seconds", "load_seconds"):
            if field in payload:
                report["resources"][field] = payload[field]
        errors = validate_report_for_manifest(report, manifest, manifest_path)
        if errors:
            raise ValueError("invalid resulting run report: " + "; ".join(errors))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
        print(json.dumps({"run_id": report["run_id"], "report": str(output_path),
                          "game_sha256": report["game_sha256"],
                          "wall_seconds": report["resources"]["wall_seconds"],
                          "solver_process_seconds": solver_process_seconds,
                          "verification_seconds": verification_seconds,
                          "peak_memory_bytes": solver_peak}, sort_keys=True))
        return 0
    except (OSError, KeyError, ValueError, json.JSONDecodeError,
            subprocess.SubprocessError, TypeError) as error:
        print(f"benchmark run failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
