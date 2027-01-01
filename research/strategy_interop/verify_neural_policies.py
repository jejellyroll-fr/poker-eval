#!/usr/bin/env python3
"""Verify a frozen research policy against an independent sequence-form LP."""

import argparse
import hashlib
import json
import math
import resource
import sys
import time
from pathlib import Path

import numpy as np
from open_spiel.python import policy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.fixture import load_game
from research.sequence_form.fixture import load_sequence_form_game
from research.sequence_form.solve import SequenceFormOracle
from research.common.chance_cache import CachedChanceGame, exact_exploitability


class FrozenPolicy(policy.Policy):
    def __init__(self, game, rows):
        super().__init__(game, [0, 1])
        self.rows = rows

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        return self.rows[player, state.information_state_string(player)]


def load_fixture(path):
    manifest = json.loads(path.read_bytes())
    if "weighted_ranges" in manifest:
        return load_sequence_form_game(fixture_path=path)
    return load_game(fixture_path=path)


def parse_policy(raw, infosets, tolerance=1e-6):
    if not isinstance(raw, list):
        raise ValueError("policy must be a list of information-state rows")
    rows = {}
    for row in raw:
        key = (row["player"], row["information_state"])
        player, info = key
        if type(player) is not int or player not in (0, 1) or key in rows or info not in infosets[player]:
            raise ValueError(f"unknown or duplicate information state {key}")
        actions = {}
        for entry in row["actions"]:
            action, probability = entry["action"], float(entry["probability"])
            if type(action) is not int or action in actions or not math.isfinite(probability) or probability < 0:
                raise ValueError(f"invalid action probability at {key}")
            actions[action] = probability
        if set(actions) != set(infosets[player][info]["actions"]):
            raise ValueError(f"legal actions differ at {key}")
        total = math.fsum(actions.values())
        if abs(total - 1) > tolerance:
            raise ValueError(f"probabilities do not sum to one at {key}")
        rows[key] = {action: probability / total for action, probability in actions.items()}
    if len(rows) != sum(map(len, infosets)):
        raise ValueError("policy does not cover every information state")
    return rows


def realization(oracle, rows, player):
    mass = np.zeros(len(oracle.sequence_keys[player]), dtype=np.float64)
    mass[0] = 1.0
    for sequence, (info, action) in enumerate(oracle.sequence_keys[player][1:], start=1):
        parent = oracle.infosets[player][info]["parent"]
        if parent >= sequence:
            raise ValueError("sequence order does not support forward realization")
        mass[sequence] = mass[parent] * rows[player, info][action]
    return mass


def verify(game, raw, max_nodes=200000, max_flow_cells=10000000):
    oracle = SequenceFormOracle(game, max_nodes=max_nodes, max_sequences=max_nodes,
                                max_matrix_cells=1, max_dense_cells=max_flow_cells)
    oracle._walk(CachedChanceGame(game).new_initial_state(), (0, 0), 1.0)
    for player in range(2):
        cells = (1 + len(oracle.infosets[player])) * len(oracle.sequence_keys[player])
        if cells > max_flow_cells:
            raise ValueError("sequence-flow allocation exceeds --max-flow-cells")
    rows = parse_policy(raw, oracle.infosets)
    mass = [realization(oracle, rows, player) for player in range(2)]
    e0, b0, _ = oracle._flow_matrix(0)
    e1, b1, _ = oracle._flow_matrix(1)
    payoff = math.fsum(value * mass[0][s0] * mass[1][s1] for s0, s1, value in oracle.payoff_terms)
    lp = oracle._sequence_form_original_game_exploitability(e0, b0, e1, b1, *mass, payoff)
    spiel = exact_exploitability(game, FrozenPolicy(game, rows))
    if abs(lp - spiel) > 1e-6:
        raise ValueError(f"independent LP and OpenSpiel disagree: {lp} vs {spiel}")
    return {"sequence_form_exploitability": lp, "openspiel_exploitability": spiel,
            "profile_value_player_0": payoff, "nodes": oracle.nodes,
            "information_states": list(map(len, oracle.infosets)), "lp_agreement_tolerance": 1e-6}


def verify_artifact(game, fixture, artifact, max_nodes, max_flow_cells):
    started = time.perf_counter()
    report_bytes = (artifact / "report.json").read_bytes()
    source = json.loads(report_bytes)
    if source.get("game") != game.get_type().short_name or not source.get("fixture"):
        raise ValueError("artifact must declare the matching game and fixture provenance")
    if source["fixture"].get("fixture_sha256") != fixture["fixture_sha256"]:
        raise ValueError("artifact fixture hash differs from requested fixture")
    policy_bytes = (artifact / "policy.json").read_bytes()
    result = verify(game, json.loads(policy_bytes), max_nodes, max_flow_cells)
    result.update({"fixture": fixture, "algorithm": source.get("algorithm"), "seed": source.get("seed",
                   source.get("config", {}).get("seed")), "policy_sha256": hashlib.sha256(policy_bytes).hexdigest(),
                   "source_report_sha256": hashlib.sha256(report_bytes).hexdigest(),
                   "verification_seconds": time.perf_counter() - started,
                   "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                   "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
                   "source_costs": {key: source[key] for key in (
                       "training_seconds", "exact_best_response_seconds", "exact_br_seconds",
                       "freeze_seconds", "checkpoint_verify_and_exact_br_seconds", "checkpoint_bytes",
                       "peak_rss_native", "peak_rss_unit") if key in source},
                   "source_config": source.get("config"), "policy_bytes": len(policy_bytes),
                   "scope": "finite fixture only"})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--artifact", type=Path, action="append", required=True,
                        help="directory with report.json and policy.json, repeat for comparisons")
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-flow-cells", type=int, default=10000000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    game, fixture = load_fixture(args.fixture)
    results = [verify_artifact(game, fixture, artifact, args.max_nodes, args.max_flow_cells)
               for artifact in args.artifact]
    report = {"fixture": fixture, "comparisons": results,
              "scope": "frozen endpoints on one finite game; budgets may differ"}
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
