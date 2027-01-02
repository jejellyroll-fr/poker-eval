"""Run bounded nested replacements through benchmark protocol v1."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess  # nosec B404
import sys

from .nested_benchmark_adapter import MANIFEST, MODES, write

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "benchmarks/protocol/v1/run.py"


def source_commit():
    # The report identifies the source by commit. Do not attribute local
    # modifications or untracked source files to that commit.
    # nosemgrep
    status = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=normal"],
                                     cwd=ROOT, text=True)  # nosec B603 B607
    if status.strip():
        raise ValueError("benchmark source tree must be clean")
    # nosemgrep
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()  # nosec B603 B607


def collect(output, cpu):
    commit = source_commit()
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    environment = {"cpu": cpu, "os": platform.platform(), "python": platform.python_version(),
                   "threads": 1, "source_commit": commit}
    env_hash = hashlib.sha256(json.dumps(environment, sort_keys=True).encode()).hexdigest()
    reports = {}
    for mode in MODES:
        directory = output / mode
        directory.mkdir()
        paths = ["--game-manifest", "{game_manifest}", "--solver-output", "{solver_output}",
                 "--strategy-artifact", "{strategy_artifact}"]
        common = ["{python}", "{repo_root}/research/cd_cfr/nested_benchmark_adapter.py"]
        spec = {"schema": "pe-benchmark-command/v1", "run_id": "plo4-nested-" + mode,
                "game_manifest": os.path.relpath(MANIFEST, directory),
                "solver": {"name": mode, "version": "nested-boundary-v1", "commit": commit},
                "conditions": {"hardware": {"cpu": cpu, "gpu": None, "memory_bytes": None},
                               "threads": 1, "precision": "f64", "seed": 12,
                               "temperature": "cold", "environment_sha256": env_hash},
                "command": common + ["solve", "--mode", mode] + paths,
                "solver_output": "solver-output.json", "strategy_artifact": "strategy.json",
                "verifier_command": common + ["verify", "--mode", mode] + paths + ["--output", "{verifier_output}"],
                "verifier_output": "verification.json", "stop_cause": "fixed_work_completed",
                "timeout_seconds": 600}
        write(directory / "command.json", spec)
        # nosemgrep
        process = subprocess.run([sys.executable, str(RUNNER), str(directory / "command.json"),
                        "--run-dir", str(directory), "--output", str(directory / "benchmark.json")],
                       cwd=ROOT, capture_output=True, text=True)  # nosec B603
        if process.returncode:
            raise RuntimeError(f"benchmark {mode} failed: {process.stderr.strip()}")
        report = json.loads((directory / "benchmark.json").read_text())
        verification = json.loads((directory / "verification.json").read_text())
        reports[mode] = {"game_sha256": report["game_sha256"], "quality": report["quality"],
                         "resources": report["resources"], "verification": verification}
    return {"schema": "plo4-nested-protocol-summary/v1", "environment": environment, "modes": reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cpu-model", required=True)
    args = parser.parse_args()
    print(json.dumps(collect(args.output, args.cpu_model), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
