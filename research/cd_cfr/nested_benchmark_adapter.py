"""Benchmark protocol adapter for bounded PLO4 nested replacement (#352)."""
import argparse
import json
import os
from pathlib import Path
import random
import sys

# The benchmark declares one numerical-library thread.
for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[name] = "1"

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.node_lock_wave1.plo4_modes import Game, LOCK_HISTORY
from research.cd_cfr.plo4_nested_boundary import checkpoint, game_identity, resolve, restore, whole_game_metrics

MANIFEST = Path(__file__).with_name("plo4_nested_game.json")
MODES = ("baseline", "outer", "nested", "relaxed")


def write(path, obj):
    Path(path).write_text(json.dumps(obj, sort_keys=True, allow_nan=False) + "\n")


def initial(game):
    rng = random.Random(12)  # nosec B311
    result = []
    for seat in (0, 1):
        policy = {}
        for key, (_, actions, _) in game.infos[seat].items():
            values = [rng.random() for _ in actions]
            policy[key] = tuple(x / sum(values) for x in values)
        result.append(policy)
    return tuple(result)


def solve(mode, game):
    if mode not in MODES:
        raise ValueError("invalid mode")
    policy = initial(game)
    stages = [checkpoint(game, policy)]
    if mode != "baseline":
        history = LOCK_HISTORY if mode == "relaxed" else ("check",) * 4
        result = resolve(game, policy, history, "2d", "3d", slack=1. if mode == "relaxed" else 0.)
        policy = result["policies"]
        stages.append(checkpoint(game, policy, stages[-1]["sha256"]))
    if mode == "nested":
        policy = resolve(game, policy, LOCK_HISTORY, "2d", "3d")["policies"]
        stages.append(checkpoint(game, policy, stages[-1]["sha256"]))
    return {"schema": "plo4-nested-benchmark/v1", "mode": mode,
            "game": game_identity(game), "stages": stages}


def verify(game, artifact, expected_mode=None):
    if (artifact.get("schema") != "plo4-nested-benchmark/v1" or artifact.get("mode") not in MODES or
            artifact.get("game") != game_identity(game)):
        raise ValueError("benchmark identity mismatch")
    mode, stages = artifact["mode"], artifact["stages"]
    if expected_mode is not None and mode != expected_mode:
        raise ValueError("benchmark mode differs from requested mode")
    if len(stages) != {"baseline": 1, "outer": 2, "nested": 3, "relaxed": 2}[mode]:
        raise ValueError("invalid stage count")
    policies = [restore(game, stage) for stage in stages]
    if stages[0]["body"]["parent"] is not None or policies[0] != initial(game):
        raise ValueError("invalid baseline")
    metrics = [whole_game_metrics(game, p) for p in policies]
    for i in range(1, len(stages)):
        if stages[i]["body"]["parent"] != stages[i-1]["sha256"]:
            raise ValueError("broken checkpoint chain")
        history = LOCK_HISTORY if mode == "relaxed" or i == 2 else ("check",) * 4
        if policies[i][1] != policies[i-1][1]:
            raise ValueError("opponent policy changed")
        for key in game.infos[0]:
            inside = key[3:] == ("2d", "3d") and key[2][:len(history)] == history
            if not inside and policies[i][0][key] != policies[i-1][0][key]:
                raise ValueError("policy changed outside boundary")
        if mode != "relaxed" and (metrics[i]["br1"] > metrics[i-1]["br1"] + 1e-8 or
                                    abs(metrics[i]["br0"] - metrics[i-1]["br0"]) > 1e-8):
            raise ValueError("whole-game safety check failed")
    return {"status": "verified", "exploitability": metrics[-1]["nashconv"],
            "whole_game_stages": metrics, "safety_checked": mode != "relaxed",
            "limitations": ["restricted finite PLO4 game", "numerical LP tolerance 1e-8"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("solve", "verify"))
    parser.add_argument("--game-manifest", type=Path, required=True)
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--solver-output", type=Path, required=True)
    parser.add_argument("--strategy-artifact", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.game_manifest.read_bytes() != MANIFEST.read_bytes():
        parser.error("unexpected game manifest")
    game = Game()
    if json.loads(MANIFEST.read_text())["abstraction"]["sha256"] != game_identity(game):
        parser.error("game identity differs from manifest")
    if args.operation == "solve":
        if args.mode is None:
            parser.error("solve requires --mode")
        write(args.strategy_artifact, solve(args.mode, game))
        write(args.solver_output, {"quality_estimate_source": "verifier",
              "quality": {"metric": "whole_game_nashconv", "direction": "lower_is_better",
                          "estimate": None, "method": "independent full-game sequence-form BR", "target": .01}})
    else:
        if args.output is None or args.mode is None:
            parser.error("verify requires --output and --mode")
        write(args.output, verify(game, json.loads(args.strategy_artifact.read_text()), args.mode))


if __name__ == "__main__":
    main()
