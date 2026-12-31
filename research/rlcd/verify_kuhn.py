"""Independent exhaustive normal-form verifier for the finite Kuhn pilot."""
import argparse
import itertools
import json
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.rlcd.manifest_identity import validate_manifest

# This evaluator deliberately does not import the training traversal.
STATES = ((0, 0, ""), (0, 1, ""), (0, 2, ""),
          (0, 0, "pb"), (0, 1, "pb"), (0, 2, "pb"),
          (1, 0, "p"), (1, 1, "p"), (1, 2, "p"),
          (1, 0, "b"), (1, 1, "b"), (1, 2, "b"))
DEALS = tuple(itertools.permutations(range(3), 2))


def read_policy(rows):
    if not isinstance(rows, list) or len(rows) != len(STATES):
        raise ValueError("incomplete policy")
    result = {}
    for row in rows:
        key = (row["player"], row["card"], row["history"])
        value = row["bet"]
        if key not in STATES or key in result or type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError("invalid policy row")
        result[key] = value
    return result


def value(profile):
    total = 0.0
    for a, b in DEALS:
        root = profile[0, a, ""]
        after_check = profile[1, b, "p"]
        after_bet = profile[1, b, "b"]
        after_check_bet = profile[0, a, "pb"]
        showdown = 1 if a > b else -1
        check_branch = (1 - after_check) * showdown + after_check * (
            -(1 - after_check_bet) + after_check_bet * 2 * showdown)
        bet_branch = (1 - after_bet) + after_bet * 2 * showdown
        total += (1 - root) * check_branch + root * bet_branch
    return total / len(DEALS)


def exploitability(profile):
    extrema = []
    for player in (0, 1):
        keys = [key for key in STATES if key[0] == player]
        values = []
        for pure in itertools.product((0.0, 1.0), repeat=len(keys)):
            candidate = dict(profile)
            candidate.update(zip(keys, pure))
            values.append(value(candidate))
        extrema.append(max(values) if player == 0 else min(values))
    return max(0.0, (extrema[0] - extrema[1]) / 2.0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game-manifest", type=Path, required=True)
    parser.add_argument("--solver-output", type=Path, required=True)
    parser.add_argument("--strategy-artifact", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    validate_manifest(args.game_manifest)
    measured = exploitability(read_policy(json.loads(args.strategy_artifact.read_text())))
    declared = json.loads(args.solver_output.read_text())["quality"]["estimate"]
    if not math.isclose(measured, declared, rel_tol=1e-10, abs_tol=1e-10):
        raise ValueError("declared quality does not match frozen policy")
    args.output.write_text(json.dumps({"status": "verified",
        "verifier": "independent exhaustive Kuhn normal-form best responses",
        "exploitability": measured, "limitations": ["finite two-player Kuhn only"]},
        sort_keys=True, allow_nan=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
