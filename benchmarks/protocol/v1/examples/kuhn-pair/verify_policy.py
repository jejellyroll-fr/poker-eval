#!/usr/bin/env python3
"""Independently replay a Kuhn policy and verify its reported exploitability."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import pyspiel
from open_spiel.python import policy
from open_spiel.python.algorithms import exploitability


class Profile(policy.Policy):
    def __init__(self, game, rows):
        super().__init__(game, [0, 1])
        self.rows = rows

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        key = state.information_state_string(player)
        if key not in self.rows[player]:
            raise ValueError(f"policy omits player {player} information state {key!r}")
        return self.rows[player][key]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver-output", type=Path, required=True)
    parser.add_argument("--strategy-artifact", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parents[5]
    fixture_path = repo_root / "research" / "fixtures" / "kuhn_poker_v1.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    if fixture.get("fixture_id") != "kuhn_poker_v1":
        raise ValueError("unexpected fixture identity")
    game = pyspiel.load_game(fixture["game"]["open_spiel_name"])
    serialized = json.loads(args.strategy_artifact.read_text(encoding="utf-8"))
    rows: list[dict[str, dict[int, float]]] = [{}, {}]
    for row in serialized:
        player = row["player"]
        if player not in (0, 1):
            raise ValueError("only two-player policies are supported")
        info = row["information_state"]
        if info in rows[player]:
            raise ValueError("duplicate policy information state")
        probabilities = {int(action): float(probability)
                         for action, probability in row["actions"].items()}
        if any(not math.isfinite(probability) or probability < 0.0
               for probability in probabilities.values()) or not math.isclose(
                   sum(probabilities.values()), 1.0, abs_tol=1e-9, rel_tol=0.0):
            raise ValueError("policy row is not a finite probability distribution")
        rows[player][info] = probabilities
    measured = float(exploitability.exploitability(game, Profile(game, rows)))
    declared = json.loads(args.solver_output.read_text(encoding="utf-8"))["quality"]["estimate"]
    if not math.isclose(measured, declared, rel_tol=1e-10, abs_tol=1e-10):
        raise ValueError(f"reported exploitability {declared} != independently measured {measured}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "status": "verified",
        "verifier": "OpenSpiel v1.2 exact best response, independent policy replay",
        "exploitability": measured,
        "limitations": ["two-player zero-sum Kuhn poker fixture only"],
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": "verified", "exploitability": measured}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
