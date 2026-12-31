"""Bounded Kuhn CFR pilot using the existing CD-CFR reference traversal."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.rlcd.manifest_identity import validate_manifest
from research.cd_cfr.kuhn_campaign import KEYS, counterfactual, global_gap


def solve(algorithm, seconds, replay_iterations=None):
    if algorithm not in ("cfr", "cfr_plus") or seconds <= 0:
        raise ValueError("unsupported algorithm or budget")
    regrets = {key: [0.0, 0.0] for key in KEYS}
    averages = {key: [0.0, 0.0] for key in KEYS}
    start = time.perf_counter()
    iteration = 0
    while (iteration < replay_iterations if replay_iterations is not None
           else time.perf_counter() - start < seconds):
        iteration += 1
        current = {}
        for key, row in regrets.items():
            positive = [max(0.0, x) for x in row]
            total = sum(positive)
            current[key] = Fraction.from_float(positive[1] / total) if total else Fraction(1, 2)
        delta, reach = counterfactual(current)
        weight = iteration if algorithm == "cfr_plus" else 1
        for key in KEYS:
            bet = float(current[key])
            own = float(reach[key]) * weight
            averages[key][0] += own * (1.0 - bet)
            averages[key][1] += own * bet
            for action in (0, 1):
                updated = regrets[key][action] + float(delta[key][action])
                regrets[key][action] = max(0.0, updated) if algorithm == "cfr_plus" else updated
    elapsed = time.perf_counter() - start
    frozen = {key: Fraction.from_float(row[1] / sum(row)) if sum(row) else Fraction(1, 2)
              for key, row in averages.items()}
    return frozen, iteration, elapsed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game-manifest", type=Path, required=True)
    parser.add_argument("--algorithm", choices=("cfr", "cfr_plus"), required=True)
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--solver-output", type=Path, required=True)
    parser.add_argument("--strategy-artifact", type=Path, required=True)
    parser.add_argument("--replay-iterations", type=int)
    args = parser.parse_args()
    import math
    if not math.isfinite(args.seconds) or args.seconds <= 0 or (args.replay_iterations is not None and args.replay_iterations < 0):
        parser.error("budget and replay iteration count must be positive")
    validate_manifest(args.game_manifest)
    frozen, iterations, elapsed = solve(args.algorithm, args.seconds, args.replay_iterations)
    rows = [{"player": p, "card": c, "history": h, "bet": float(frozen[p, c, h])}
            for p, c, h in KEYS]
    # The independent verifier reads these serialized probabilities.
    serialized = {(r["player"], r["card"], r["history"]): Fraction.from_float(r["bet"]) for r in rows}
    quality_start = time.perf_counter()
    exploitability = float(global_gap(serialized)) / 2.0
    quality_seconds = time.perf_counter() - quality_start
    args.strategy_artifact.write_text(json.dumps(rows, sort_keys=True, allow_nan=False) + "\n")
    args.solver_output.write_text(json.dumps({
        "algorithm": args.algorithm, "iterations": iterations, "solve_seconds": elapsed,
        "br_seconds": quality_seconds,
        "quality": {"metric": "exploitability", "direction": "lower_is_better",
                    "estimate": exploitability, "method": "exhaustive Kuhn pure best response",
                    "target": 0.05}}, sort_keys=True, allow_nan=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
