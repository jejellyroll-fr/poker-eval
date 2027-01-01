#!/usr/bin/env python3
"""Cross-check frozen neural policies with independent sequence-form BR LPs."""

import argparse
import hashlib
import itertools
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.fixture import load_game
from research.sequence_form.solve import SequenceFormOracle


class ProfileEvaluator:
    """Reuse a bounded tree enumeration across profiles of the same game."""

    def __init__(self, game, max_nodes=200000, max_flow_cells=10000000):
        self.oracle = SequenceFormOracle(game, max_nodes, 20000, 10000000, max_flow_cells)
        self.oracle._walk(game.new_initial_state(), (0, 0), 1.0)
        sizes = [len(keys) for keys in self.oracle.sequence_keys]
        rows = [1 + len(infos) for infos in self.oracle.infosets]
        if sum(n * m for n, m in zip(sizes, rows)) > max_flow_cells:
            raise ValueError("flow matrix allocation limit exceeded")
        self.flows = [self.oracle._flow_matrix(player)[:2] for player in range(2)]

    def evaluate(self, exported):
        strategies = [{}, {}]
        for row in exported:
            player, info = row["player"], row["information_state"]
            if player not in (0, 1) or info in strategies[player]:
                raise ValueError("invalid or duplicate policy information set")
            actions = row["actions"]
            probs = {a["action"]: float(a["probability"]) for a in actions}
            if len(probs) != len(actions) or not all(math.isfinite(p) and p >= 0 for p in probs.values()):
                raise ValueError("invalid policy probabilities")
            total = sum(probs.values())
            if abs(total - 1) > 1e-6:
                raise ValueError("policy probabilities do not sum to one")
            strategies[player][info] = {a: p / total for a, p in probs.items()}

        realizations = []
        for player, strategy in enumerate(strategies):
            infos = self.oracle.infosets[player]
            if set(strategy) != set(infos):
                raise ValueError("policy information sets do not match game")
            self.oracle._validate_behavior_strategy(strategy, infos.items())
            realization = np.ones(len(self.oracle.sequence_keys[player]))
            for index, (info, action) in enumerate(self.oracle.sequence_keys[player][1:], start=1):
                parent = infos[info]["parent"]
                if parent >= index:
                    raise ValueError("sequence parent must precede its child")
                realization[index] = realization[parent] * strategy[info][action]
            flow, rhs = self.flows[player]
            self.oracle._require_residual("profile flow", self.oracle._residual(flow, realization, rhs))
            realizations.append(realization)

        value = sum(payoff * realizations[0][s0] * realizations[1][s1]
                    for s0, s1, payoff in self.oracle.payoff_terms)
        (e0, b0), (e1, b1) = self.flows
        return self.oracle._sequence_form_original_game_exploitability(
            e0, b0, e1, b1, *realizations, value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--tolerance", type=float, default=2e-6)
    args = parser.parse_args()
    if not math.isfinite(args.tolerance) or args.tolerance <= 0:
        parser.error("tolerance must be finite and positive")
    summary = json.loads((args.results / "summary.json").read_text())
    games = list(dict.fromkeys(run["game"] for run in summary["runs"]))
    keys = [(r["game"], r["variant"], r["baseline"], r["seed"]) for r in summary["runs"]]
    variants = summary.get("variants", ("discounted", "predictive"))
    expected = set(itertools.product(games, variants, ("learned", "zero"), summary["seeds"]))
    if not expected or len(keys) != len(expected) or set(keys) != expected:
        raise ValueError("incomplete or duplicate comparison runs")
    audits = []
    for index, name in enumerate(games):
        game, _ = load_game(name)
        started = time.perf_counter()
        evaluator = ProfileEvaluator(game)
        enumeration_seconds = time.perf_counter() - started
        for run in (r for r in summary["runs"] if r["game"] == name):
            folder = args.results / f'game-{index}-{run["variant"]}-{run["baseline"]}-{run["seed"]}'
            raw = (folder / "policy.json").read_bytes()
            if hashlib.sha256(raw).hexdigest() != run["policy_sha256"]:
                raise ValueError("policy hash does not match summary")
            started = time.perf_counter()
            quality = evaluator.evaluate(json.loads(raw))
            difference = abs(quality - run["exploitability"])
            if not math.isfinite(difference) or difference > args.tolerance:
                raise ValueError(f"independent BR mismatch: {folder}: {difference}")
            audits.append({"game": name, "variant": run["variant"], "baseline": run["baseline"],
                           "seed": run["seed"], "policy_sha256": run["policy_sha256"],
                           "sequence_form_exploitability": quality, "absolute_difference": difference,
                           "br_seconds": time.perf_counter() - started,
                           "game_enumeration_seconds": enumeration_seconds,
                           "nodes": evaluator.oracle.nodes})
    (args.results / "sequence-form-audit.json").write_text(json.dumps(
        {"tolerance": args.tolerance, "runs": audits}, indent=2, sort_keys=True) + "\n")
    print(f"Verified {len(audits)} frozen policies")


if __name__ == "__main__":
    main()
