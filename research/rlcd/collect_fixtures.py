"""Collect paired bounded CARS fixture runs through benchmark protocol v1."""
import argparse
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess  # nosec B404
import sys

from .collect import ROOT, HERE, PROTOCOL, canonical_hash, digest, identity, write_json, label_pair
from .fixture_registry import FIXTURES, validate_manifest

SOURCE = ("game_adapter.py", "collect_fixtures.py", "calibration.py", "fixture_registry.py")


def collect(output, fixture, seconds, repeats, seed, cpu, memory):
    if fixture not in FIXTURES or not math.isfinite(seconds) or not 0 < seconds <= 30 or not 1 <= repeats <= 100 or memory <= 0:
        raise ValueError("invalid collection parameters")
    output = Path(output).resolve()
    git = shutil.which("git")
    if not git:
        raise ValueError("git is required for source identity")
    # nosemgrep
    commit = subprocess.check_output([str(Path(git).resolve()), "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()  # nosec B603
    # nosemgrep
    clean = not subprocess.check_output([str(Path(git).resolve()), "status", "--porcelain", "--untracked-files=normal"], cwd=ROOT, text=True).strip()  # nosec B603
    output.mkdir(parents=True, exist_ok=False)
    env = identity(cpu)
    env["fixture_sources"] = {name: digest(HERE / name) for name in SOURCE}
    env["fixture_dependencies"] = {str(path.relative_to(ROOT)): digest(path) for path in
        (ROOT / "research/cd_cfr/plo_river_campaign.py", ROOT / "research/sequence_form/plo_reference.py")}
    env["fixture_sha256"] = digest(HERE / "fixtures" / (fixture + ".json"))
    manifest = HERE / "fixtures" / (fixture + "-game.json")
    validate_manifest(manifest, fixture)
    count = 936 if fixture == "leduc" else 16
    obs = {"schema": "pe-rlcd-observation/v2", "feature_schema": "pe-cars-numeric/v1",
           "features": {"players": 2, "information_sets": count, "traversal_seconds": seconds,
                        "memory_budget_bytes": memory}}
    obs["snapshot_sha256"] = canonical_hash({"observation": obs, "manifest": digest(manifest),
                                            "environment": canonical_hash(env)})
    records, pairs = [], []
    # nosemgrep
    rng = random.Random(seed)  # nosec B311
    for repeat in range(repeats):
        order = ["cfr", "cfr_plus"]
        rng.shuffle(order)
        pair = {}
        for action in order:
            directory = output / f"repeat-{repeat:03d}-{action}"
            directory.mkdir()
            common = ["{python}", "{repo_root}/research/rlcd/game_adapter.py"]
            paths = ["--solver-output", "{solver_output}", "--strategy-artifact", "{strategy_artifact}"]
            spec = {"schema": "pe-benchmark-command/v1", "run_id": f"cars-{fixture}-{repeat}-{action}",
                    "game_manifest": os.path.relpath(manifest, directory),
                    "solver": {"name": action, "version": "cars-fixture-v1", "commit": commit,
                               "algorithm": action, "parameters": {"traversal_seconds": seconds}},
                    "conditions": {"hardware": {"cpu": cpu, "os": env["os"], "gpu": None, "memory_bytes": None},
                                   "threads": 1, "precision": "f64", "seed": seed+repeat,
                                   "temperature": "warm", "environment_sha256": canonical_hash(env)},
                    "command": common + ["solve", "--fixture", fixture, "--algorithm", action,
                                         "--seconds", str(seconds), "--game-manifest", "{game_manifest}"] + paths,
                    "solver_output": "solver-output.json", "strategy_artifact": "strategy.json",
                    "verifier_command": common + ["verify", "--game-manifest", "{game_manifest}"] + paths + ["--output", "{verifier_output}"],
                    "verifier_output": "verification.json", "stop_cause": "traversal_time_horizon",
                    "timeout_seconds": max(60, seconds*4)}
            write_json(directory / "command.json", spec)
            # nosemgrep
            process = subprocess.run([sys.executable, str(PROTOCOL / "run.py"), str(directory / "command.json"),
                        "--run-dir", str(directory), "--output", str(directory / "benchmark.json"),
                        "--source-commit", commit], capture_output=True, text=True)  # nosec B603
            (directory / "collector.log").write_text(process.stdout + process.stderr)
            row = {"repeat": repeat, "action": action, "order": order.index(action),
                   "status": ("timeout" if "timed out" in process.stderr.lower() else
                              "verification_failed" if (directory / "verifier.log").exists() else
                              "solver_failed"), "report_sha256": None}
            if process.returncode == 0:
                report = json.loads((directory / "benchmark.json").read_text())
                raw = json.loads((directory / "solver-output.json").read_text())
                replay = directory / "replay"
                replay.mkdir()
                cmd = [sys.executable, str(HERE / "game_adapter.py")] + ["solve", "--fixture", fixture, "--algorithm", action, "--seconds", str(seconds),
                                "--game-manifest", str(manifest), "--replay-iterations", str(raw["iterations"]), "--solver-output",
                                str(replay / "solver-output.json"), "--strategy-artifact", str(replay / "strategy.json")]
                # nosemgrep
                again = subprocess.run(cmd, capture_output=True, text=True)  # nosec B603
                (replay / "replay.log").write_text(again.stdout + again.stderr)
                match = again.returncode == 0 and digest(replay / "strategy.json") == report["strategy_artifact_sha256"]
                verification = json.loads((directory / "verification.json").read_text())
                measured = verification["exploitability"]
                if verification["status"] != "verified" or not math.isfinite(measured):
                    match = False
                budget = report["resources"]["peak_memory_bytes"] <= memory
                row.update(status=("verified" if budget else "budget_exceeded") if match else "replay_failed",
                           report_sha256=digest(directory / "benchmark.json"), replay_matches=match,
                           exploitability=measured, iterations=raw["iterations"],
                           target_reached=measured <= report["quality"]["target"],
                           resources=report["resources"], strategy_sha256=report["strategy_artifact_sha256"],
                           verification_sha256=report["verification"]["report_sha256"])
            records.append(row)
            pair[action] = row
        pairs.append({"repeat": repeat, "label": label_pair(pair["cfr"], pair["cfr_plus"], horizon=seconds)})
    result = {"schema": "pe-cars-fixture-corpus/v1", "fixture": fixture, "source_commit": commit,
              "source_tree_clean": clean, "environment": env, "environment_sha256": canonical_hash(env),
              "horizon": {"kind": "traversal_wall_seconds", "seconds": seconds,
                          "label": "at least 10% lower verified exploitability vs CFR"},
              "order_seed": seed, "observation": obs, "records": records, "pairs": pairs}
    write_json(output / "corpus.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", choices=FIXTURES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=1.)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261130)
    parser.add_argument("--cpu-model", required=True)
    parser.add_argument("--memory-budget-bytes", type=int, default=1 << 30)
    args = parser.parse_args()
    result = collect(args.output, args.fixture, args.seconds, args.repeats, args.seed,
                     args.cpu_model, args.memory_budget_bytes)
    print(json.dumps(result["pairs"]))
    return int(any(r["status"] != "verified" for r in result["records"]))


if __name__ == "__main__":
    raise SystemExit(main())
