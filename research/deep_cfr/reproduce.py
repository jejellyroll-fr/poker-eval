#!/usr/bin/env python3
"""Run an optional OpenSpiel Deep CFR reference experiment."""

import argparse
import json
import math
import os
import random
import resource
import sys
import time
from pathlib import Path

import numpy as np
import pyspiel
import torch
from open_spiel.python.algorithms import exploitability
from open_spiel.python.pytorch import deep_cfr

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.fixture import load_game


class _LegalActionNormalizedPolicy:
    """Expose Deep CFR probabilities as a legal behavior policy."""

    def __init__(self, policy):
        self._policy = policy

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        legal = state.legal_actions(player)
        if not legal:
            return {}
        if player != state.current_player():
            raise ValueError("Deep CFR policy is available for the current player")
        raw = self._policy.action_probabilities(state)
        weights = [float(raw.get(action, 0.0)) for action in legal]
        if any(not math.isfinite(weight) or weight < 0.0 for weight in weights):
            raise ValueError("Deep CFR returned an invalid legal-action probability")
        total = math.fsum(weights)
        if total <= 0.0:
            probability = 1.0 / len(legal)
            return {action: probability for action in legal}
        return {
            action: weight / total
            for action, weight in zip(legal, weights)
        }


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", help="OpenSpiel game name (defaults to the Kuhn fixture)")
    parser.add_argument("--fixture", help="shared fixture manifest JSON")
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--traversals", type=int, default=10)
    parser.add_argument("--train-steps", type=int, default=1)
    parser.add_argument("--memory-capacity", type=int, default=100000)
    parser.add_argument("--hidden-size", type=int, default=64)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--output", required=True)
    return parser


def _export_tabular_policy(game, policy):
    """Export the trained policy by information state without hidden state."""
    rows = {}
    stack = [game.new_initial_state()]
    while stack:
        state = stack.pop()
        if state.is_terminal():
            continue
        if state.is_chance_node():
            stack.extend(state.child(action) for action, _ in state.chance_outcomes())
            continue

        player = state.current_player()
        info_state = state.information_state_string(player)
        key = f"{player}:{info_state}"
        if key not in rows:
            probs = policy.action_probabilities(state)
            legal = state.legal_actions(player)
            rows[key] = {
                "player": player,
                "information_state": info_state,
                "actions": [
                    {"action": action, "probability": float(probs.get(action, 0.0))}
                    for action in legal
                ],
            }
        stack.extend(state.child(action) for action in state.legal_actions(player))
    return [rows[key] for key in sorted(rows)]


def main():
    args = _parser().parse_args()
    if min(args.iterations, args.traversals, args.train_steps,
           args.memory_capacity, args.hidden_size) <= 0:
        raise SystemExit("iteration, traversal, training, memory and layer sizes must be positive")

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    try:
        game, fixture = load_game(args.game, args.fixture)
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
    game_type = game.get_type()
    if game.num_players() != 2 or game_type.dynamics != pyspiel.GameType.Dynamics.SEQUENTIAL:
        raise SystemExit("Deep CFR reference accepts only sequential two-player games")
    if game_type.utility != pyspiel.GameType.Utility.ZERO_SUM:
        raise SystemExit("exact exploitability is reported only for zero-sum games")
    if not game.get_type().provides_information_state_tensor:
        raise SystemExit("game must provide information-state tensors")

    solver = deep_cfr.DeepCFRSolver(
        game,
        policy_network_layers=(args.hidden_size, args.hidden_size),
        advantage_network_layers=(args.hidden_size, args.hidden_size),
        num_iterations=args.iterations,
        num_traversals=args.traversals,
        learning_rate=args.learning_rate,
        memory_capacity=args.memory_capacity,
        policy_network_train_steps=args.train_steps,
        advantage_network_train_steps=args.train_steps,
    )
    started = time.perf_counter()
    _, advantage_losses, policy_loss = solver.solve()
    train_seconds = time.perf_counter() - started
    br_started = time.perf_counter()
    normalized_policy = _LegalActionNormalizedPolicy(solver)
    exploitability_value = float(
        exploitability.exploitability(game, normalized_policy)
    )
    br_seconds = time.perf_counter() - br_started

    os.makedirs(args.output, exist_ok=True)
    with open(os.path.join(args.output, "policy.json"), "w", encoding="utf-8") as stream:
        json.dump(
            _export_tabular_policy(game, normalized_policy),
            stream, indent=2, sort_keys=True
        )
        stream.write("\n")
    report = {
        "algorithm": "deep_cfr",
        "reference": "OpenSpiel v1.2 (Apache-2.0)",
        "game": game_type.short_name,
        "fixture": fixture,
        "game_scope": "two-player sequential zero-sum with information-state tensors",
        "seed": args.seed,
        "config": {
            "iterations": args.iterations,
            "traversals_per_player_per_iteration": args.traversals,
            "train_steps_per_iteration": args.train_steps,
            "memory_capacity_per_buffer": args.memory_capacity,
            "hidden_layers": [args.hidden_size, args.hidden_size],
            "learning_rate": args.learning_rate,
        },
        "exploitability": exploitability_value,
        "training_seconds": train_seconds,
        "exact_best_response_seconds": br_seconds,
        "peak_rss_kib": int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),
        "strategy_buffer_samples": len(solver.strategy_buffer),
        "advantage_buffer_samples": [len(buffer) for buffer in solver.advantage_buffers],
        "advantage_loss_last": {
            str(player): float(losses[-1]) if losses and losses[-1] is not None else None
            for player, losses in advantage_losses.items()
        },
        "policy_loss": float(policy_loss) if policy_loss is not None else None,
        "policy_file": "policy.json",
        "training_cost_included": False,
        "device": "cpu",
    }
    with open(os.path.join(args.output, "report.json"), "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
