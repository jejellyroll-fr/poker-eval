#!/usr/bin/env python3
"""Run a bounded Single Deep CFR reference with historical advantage networks."""

import argparse
import copy
import json
import random
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch
from open_spiel.python import policy
from open_spiel.python.pytorch import deep_cfr

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.sequence_form.fixture import load_sequence_form_game as load_game
from research.common.chance_cache import CachedChanceState, PositiveChanceCache, exact_exploitability


def regret_policy(network, tensor, legal):
    with torch.no_grad():
        raw = network(torch.tensor([tensor], dtype=torch.float32))[0].cpu().numpy()[legal]
    if not np.all(np.isfinite(raw)):
        raise ValueError("non-finite advantage")
    positive = np.maximum(raw, 0).astype(np.float64)
    if positive.sum() > 0:
        return positive / positive.sum()
    result = np.zeros(len(legal))
    result[int(np.argmax(raw))] = 1.0  # Match OpenSpiel Deep CFR's fallback.
    return result


def mix_at_information_set(weights, own_reach, probabilities):
    """Convert a mixture of realization plans to a behavior distribution."""
    mass = np.asarray(weights) * np.asarray(own_reach)
    if mass.sum() == 0:
        return np.full(probabilities.shape[1], 1.0 / probabilities.shape[1])
    return (mass @ probabilities) / mass.sum()


class FrozenPolicy(policy.Policy):
    def __init__(self, game, rows):
        super().__init__(game, [0, 1])
        self.rows = rows

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        return self.rows[player, state.information_state_string(player)]


class DiscardStrategySamples:
    """SD-CFR keeps network history instead of training a strategy network."""

    def __init__(self):
        self.count = 0

    def add(self, sample):
        self.count += 1


def freeze_average(game, networks, max_nodes):
    """Enumerate own reach per historical network, checking perfect recall."""
    weights = np.arange(1, len(networks[0]) + 1, dtype=np.float64)
    if not len(weights) or len(networks[1]) != len(weights):
        raise ValueError("both players need the same nonzero history length")
    rows, reaches, strategies = {}, {}, {}
    initial = np.ones(len(weights), dtype=np.float64)
    stack = [(CachedChanceState(game.new_initial_state(), PositiveChanceCache()), (initial, initial))]
    nodes = 0
    while stack:
        state, reach = stack.pop()
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("policy export tree exceeds --max-nodes")
        if state.is_terminal():
            continue
        if state.is_chance_node():
            stack.extend((state.child(action), reach) for action, probability in state.chance_outcomes()
                         if probability > 0)
            continue
        player = state.current_player()
        legal = state.legal_actions(player)
        key = (player, state.information_state_string(player))
        if key in reaches:
            if not np.allclose(reaches[key], reach[player], rtol=1e-8, atol=1e-12):
                raise ValueError("inconsistent own reach at an information set")
        else:
            reaches[key] = reach[player].copy()
            tensor = state.information_state_tensor(player)
            strategies[key] = np.stack([regret_policy(net, tensor, legal) for net in networks[player]])
            mixed = mix_at_information_set(weights, reach[player], strategies[key])
            rows[key] = dict(zip(legal, map(float, mixed)))
        probs = strategies[key]
        for index, action in enumerate(legal):
            child_reach = list(reach)
            child_reach[player] = reach[player] * probs[:, index]
            stack.append((state.child(action), tuple(child_reach)))
    return rows, nodes


def train(game, args):
    solver = deep_cfr.DeepCFRSolver(
        game, advantage_network_layers=(args.hidden_size, args.hidden_size),
        num_iterations=args.iterations, num_traversals=args.traversals,
        learning_rate=args.learning_rate, memory_capacity=args.memory_capacity,
        batch_size_advantage=args.batch_size, advantage_network_train_steps=args.train_steps,
    )
    solver._strategy_memories = DiscardStrategySamples()
    solver._root_node = CachedChanceState(solver._root_node, PositiveChanceCache())
    history = [[], []]
    losses = [[], []]
    for _ in range(args.iterations):
        for player in range(2):
            for _ in range(args.traversals):
                solver._traverse_game_tree(solver._root_node, player)
            solver.reinitialize_advantage_network(player)
            loss = solver._learn_advantage_network(player)
            losses[player].append(None if loss is None else float(loss))
            history[player].append(copy.deepcopy(solver._advantage_networks[player]).eval())
        solver._iteration += 1
    return solver, history, losses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game")
    parser.add_argument("--fixture")
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--traversals", type=int, default=10)
    parser.add_argument("--train-steps", type=int, default=1)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--memory-capacity", type=int, default=100000)
    parser.add_argument("--hidden-size", type=int, default=64)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.iterations, args.traversals, args.train_steps, args.batch_size,
           args.memory_capacity, args.hidden_size, args.max_nodes, args.learning_rate) <= 0:
        parser.error("budgets must be positive")
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)
    game, fixture = load_game(args.game, args.fixture)
    if not game.get_type().provides_information_state_tensor:
        parser.error("game must provide information-state tensors")
    started = time.perf_counter()
    solver, history, losses = train(game, args)
    training = time.perf_counter() - started
    started = time.perf_counter()
    rows, nodes = freeze_average(game, history, args.max_nodes)
    freeze_seconds = time.perf_counter() - started
    started = time.perf_counter()
    value = exact_exploitability(game, FrozenPolicy(game, rows))
    br_seconds = time.perf_counter() - started
    args.output.mkdir(parents=True, exist_ok=True)
    checkpoint = args.output / "history.pt"
    torch.save([[net.state_dict() for net in player] for player in history], checkpoint)
    # Restore only the checkpoint just written by this process.
    saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
    restored = [[], []]
    for player in range(2):
        for state_dict in saved[player]:
            network = copy.deepcopy(solver._advantage_networks[player]).eval()
            network.load_state_dict(state_dict)
            restored[player].append(network)
    restored_rows, _ = freeze_average(game, restored, args.max_nodes)
    if restored_rows != rows:
        raise ValueError("restored history produces a different policy")
    exported = [{"player": p, "information_state": info,
                 "actions": [{"action": a, "probability": v} for a, v in rows[p, info].items()]}
                for p, info in sorted(rows)]
    (args.output / "policy.json").write_text(json.dumps(exported, indent=2) + "\n")
    report = {
        "algorithm": "single_deep_cfr", "reference": "Steinberger 2019; OpenSpiel v1.2 traversal",
        "game": game.get_type().short_name, "fixture": fixture,
        "config": {k: v for k, v in vars(args).items() if k != "output"},
        "history_weighting": "iteration times own realization reach",
        "snapshot_timing": "after each player's advantage update",
        "strategy_network_trained": False, "advantage_losses": losses,
        "checkpoint_policy_verified": True,
        "advantage_samples": [len(buffer) for buffer in solver.advantage_buffers],
        "discarded_strategy_samples": solver.strategy_buffer.count,
        "training_seconds": training, "freeze_seconds": freeze_seconds,
        "exact_br_seconds": br_seconds, "export_nodes": nodes,
        "exploitability": value, "checkpoint_bytes": checkpoint.stat().st_size,
        "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
        "torch_version": torch.__version__, "device": "cpu",
    }
    (args.output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
