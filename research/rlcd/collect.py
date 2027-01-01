"""Collect paired Kuhn pilot runs through benchmark protocol v1."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import random
import shutil
import subprocess  # nosec B404
import sys
from .guard import FEATURE_SCHEMA, SCHEMA

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "benchmarks/protocol/v1"
HERE = Path(__file__).resolve().parent
MANIFEST = PROTOCOL / "examples/kuhn-track-a.json"
ACTIONS = ("cfr", "cfr_plus")
EXPLORATORY_IMPROVEMENT = 0.10
SOURCE_FILES = (HERE / "kuhn_adapter.py", HERE / "verify_kuhn.py", HERE / "collect.py", HERE / "guard.py", HERE / "manifest_identity.py",
                ROOT / "research/cd_cfr/kuhn_campaign.py", PROTOCOL / "run.py",
                PROTOCOL / "validate.py", MANIFEST, ROOT / "research/fixtures/kuhn_poker_v1.json")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def identity(cpu):
    return {"cpu": cpu, "os": platform.platform(), "python": platform.python_version(),
            "threads": 1, "source_files": {str(p.relative_to(ROOT)): digest(p) for p in SOURCE_FILES}}


def canonical_hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def command_spec(action, seconds, seed, repeat, commit, cpu, environment):
    return {
        "schema": "pe-benchmark-command/v1", "run_id": f"rlcd-kuhn-{repeat}-{action}",
        "game_manifest": str(MANIFEST),
        "solver": {"name": action, "version": "kuhn-pilot-v1", "commit": commit,
                   "algorithm": action, "parameters": {"traversal_seconds": seconds}},
        "conditions": {"hardware": {"cpu": cpu, "os": platform.platform(), "gpu": None,
                                    "memory_bytes": None}, "threads": 1, "precision": "f64",
                       "seed": seed, "temperature": "warm",
                       "environment_sha256": canonical_hash(environment)},
        "command": [sys.executable, str(HERE / "kuhn_adapter.py"), "--algorithm", action,
                    "--seconds", str(seconds), "--game-manifest", str(MANIFEST), "--solver-output", "{solver_output}",
                    "--strategy-artifact", "{strategy_artifact}"],
        "solver_output": "solver-output.json", "strategy_artifact": "strategy.json",
        "verifier_command": [sys.executable, str(HERE / "verify_kuhn.py"),
                             "--game-manifest", str(MANIFEST), "--solver-output", "{solver_output}", "--strategy-artifact",
                             "{strategy_artifact}", "--output", "{verifier_output}"],
        "verifier_output": "verification.json", "stop_cause": "traversal_time_horizon",
        "timeout_seconds": max(60, seconds * 4),
    }


def label_pair(baseline, candidate, improvement=EXPLORATORY_IMPROVEMENT, horizon=None):
    """Fixed traversal-time quality label. Missing verification is unknown."""
    if baseline.get("status") != "verified" or candidate.get("status") != "verified":
        return {"status": "unknown", "success": None}
    if horizon is not None:
        times = [r.get("resources", {}).get("solve_seconds") for r in (baseline, candidate)]
        if (any(type(t) not in (int, float) or not math.isfinite(t) or abs(t-horizon) > .05*horizon for t in times)
            or abs(times[0]-times[1]) > .05*horizon):
            return {"status": "unknown", "success": None, "reason": "unmatched_solve_time"}
    try:
        base, value = baseline["exploitability"], candidate["exploitability"]
        if not all(type(x) in (float, int) and math.isfinite(x) and x >= 0 for x in (base, value)):
            return {"status": "unknown", "success": None}
    except (KeyError, OverflowError):
        return {"status": "unknown", "success": None}
    return {"status": "observed", "success": value <= base * (1.0 - improvement) if base > 0 else False,
            "baseline_exploitability": base, "candidate_exploitability": value}


def collect(output, seconds, repeats, seed, cpu, commit, memory_budget):
    git = shutil.which("git")
    if not git:
        raise ValueError("git is required for source identity")
    # nosemgrep
    clean = not subprocess.check_output([str(Path(git).resolve()), "status", "--porcelain", "--untracked-files=normal"], cwd=ROOT, text=True).strip()  # nosec B603
    output.mkdir(parents=True, exist_ok=False)
    env = identity(cpu)
    observation = {"schema": SCHEMA, "feature_schema": FEATURE_SCHEMA,
                   "features": {"players": 2, "information_sets": 12,
                                "traversal_seconds": seconds, "memory_budget_bytes": memory_budget}}
    observation["snapshot_sha256"] = canonical_hash(
        {"observation": observation, "game_sha256": digest(MANIFEST), "environment": canonical_hash(env)})
    # nosemgrep
    rng = random.Random(seed)  # nosec B311
    records, pairs = [], []
    for repeat in range(repeats):
        order = list(ACTIONS)
        rng.shuffle(order)
        pair = {}
        for action in order:
            directory = output / f"repeat-{repeat:03d}-{action}"
            directory.mkdir()
            spec = directory / "command.json"
            write_json(spec, command_spec(action, seconds, seed + repeat, repeat, commit, cpu, env))
            report = directory / "benchmark.json"
            cmd = [sys.executable, str(PROTOCOL / "run.py"), str(spec), "--run-dir", str(directory),
                   "--output", str(report), "--source-commit", commit]
            # nosemgrep
            process = subprocess.run(cmd, capture_output=True, text=True, check=False)  # nosec B603
            (directory / "collector.log").write_text(process.stdout + process.stderr)
            row = {"repeat": repeat, "action": action, "order": order.index(action),
                   "status": ("timeout" if "timed out" in process.stderr.lower() else
                              "verification_failed" if (directory / "verifier.log").exists() else
                              "solver_failed"), "report_sha256": None}
            if process.returncode == 0 and report.is_file():
                data = json.loads(report.read_text())
                raw = json.loads((directory / "solver-output.json").read_text())
                # Replay the exact iteration count outside the measured run.
                replay = directory / "replay"
                replay.mkdir()
                replay_cmd = [sys.executable, str(HERE / "kuhn_adapter.py"), "--algorithm", action,
                              "--seconds", str(seconds), "--game-manifest", str(MANIFEST), "--replay-iterations", str(raw["iterations"]),
                              "--solver-output", str(replay / "solver-output.json"),
                              "--strategy-artifact", str(replay / "strategy.json")]
                # nosemgrep
                replay_result = subprocess.run(replay_cmd, capture_output=True, text=True, check=False)  # nosec B603
                (replay / "replay.log").write_text(replay_result.stdout + replay_result.stderr)
                match = (replay_result.returncode == 0 and (replay / "strategy.json").is_file()
                         and digest(replay / "strategy.json") == data["strategy_artifact_sha256"])
                verification = json.loads((directory / "verification.json").read_text())
                measured = verification["exploitability"]
                if verification["status"] != "verified" or not math.isfinite(measured):
                    match = False
                within_budget = data["resources"]["peak_memory_bytes"] <= memory_budget
                row.update(status=("verified" if within_budget else "budget_exceeded") if match else "replay_failed",
                           report_sha256=digest(report), replay_matches=match,
                           exploitability=measured,
                           target_reached=measured <= data["quality"]["target"],
                           iterations=raw["iterations"], resources=data["resources"],
                           strategy_sha256=data["strategy_artifact_sha256"],
                           verification_sha256=data["verification"]["report_sha256"])
            records.append(row)
            pair[action] = row
        pairs.append({"repeat": repeat, "label": label_pair(pair["cfr"], pair["cfr_plus"], horizon=seconds)})
    result = {"schema": "pe-rlcd-kuhn-corpus/v1", "source_commit": commit, "source_tree_clean": clean,
              "environment": env, "environment_sha256": canonical_hash(env),
              "horizon": {"kind": "traversal_wall_seconds", "seconds": seconds,
                          "label": "at least 10% lower verified exploitability vs CFR"},
              "order_seed": seed, "observation": observation, "records": records, "pairs": pairs}
    write_json(output / "corpus.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new directory")
    parser.add_argument("--seconds", type=float, default=0.5)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261130)
    parser.add_argument("--cpu-model", required=True)
    parser.add_argument("--memory-budget-bytes", type=int, default=1 << 30)
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or not 0 < args.seconds <= 30 or not 1 <= args.repeats <= 100 or args.memory_budget_bytes <= 0:
        parser.error("seconds must be in (0,30] and repeats in [1,100]")
    git = shutil.which("git")
    if not git:
        parser.error("git is required")
    # nosemgrep
    commit = subprocess.check_output([str(Path(git).resolve()), "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()  # nosec B603
    result = collect(args.output.resolve(), args.seconds, args.repeats, args.seed, args.cpu_model, commit,
                     args.memory_budget_bytes)
    print(json.dumps({"runs": len(result["records"]), "pairs": result["pairs"]}, sort_keys=True))
    return int(any(r["status"] != "verified" for r in result["records"]))


if __name__ == "__main__":
    raise SystemExit(main())
