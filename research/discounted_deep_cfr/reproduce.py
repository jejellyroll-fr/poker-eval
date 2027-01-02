#!/usr/bin/env python3
"""Bounded neural discounted CFR experiment for small zero-sum games."""

import argparse
import collections
import json
import random
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn
from open_spiel.python import policy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.chance_cache import CachedChanceGame, exact_exploitability
from research.sequence_form.fixture import load_sequence_form_game
from research.discounted_deep_cfr.kernels import (
    bootstrap_target, predictive_strategy, regret_match, strategy_loss_weight,
)
from research.discounted_deep_cfr.traversal import estimator_moments, index_histories, traverse


def mlp(inputs, hidden, outputs, zero=False, hidden_layers=2):
    if hidden_layers < 1:
        raise ValueError("at least one hidden layer is required")
    layers = []
    for _ in range(hidden_layers):
        layers.extend((nn.Linear(inputs, hidden), nn.ReLU()))
        inputs = hidden
    network = nn.Sequential(*layers, nn.Linear(hidden, outputs))
    if zero:
        nn.init.zeros_(network[-1].weight)
        nn.init.zeros_(network[-1].bias)
    return network


def fresh_instant_network(inputs, hidden, outputs, learning_rate, hidden_layers=2):
    """Create a new instantaneous network and an optimizer for its parameters."""
    network = mlp(inputs, hidden, outputs, hidden_layers=hidden_layers)
    return network, torch.optim.Adam(network.parameters(), lr=learning_rate)


class HistoryValue(nn.Module):
    def __init__(self, histories, hidden, actions, hidden_layers=2):
        super().__init__()
        self.embedding = nn.Embedding(histories, hidden)
        self.head = mlp(hidden, hidden, actions, zero=True, hidden_layers=hidden_layers)

    def forward(self, history):
        return self.head(self.embedding(history))


class Reservoir:
    def __init__(self, capacity, rng):
        self.capacity, self.rng = capacity, rng
        self.samples, self.seen = [], 0

    def add(self, item):
        self.seen += 1
        if len(self.samples) < self.capacity:
            self.samples.append(item)
        else:
            index = int(self.rng.integers(self.seen))
            if index < self.capacity:
                self.samples[index] = item


def masked_batch(samples, actions):
    states = torch.tensor(np.asarray([s[0] for s in samples]), dtype=torch.float32)
    mask = torch.zeros((len(samples), actions), dtype=torch.bool)
    targets = torch.zeros((len(samples), actions))
    for row, (_, legal, values) in enumerate(samples):
        mask[row, legal] = True
        targets[row, legal] = torch.tensor(values, dtype=torch.float32)
    return states, mask, targets


def fit_vectors(network, optimizer, samples, actions, steps, batch, rng):
    if not samples:
        return None
    last = None
    for _ in range(steps):
        chosen = [samples[int(i)] for i in rng.integers(len(samples), size=min(batch, len(samples)))]
        states, mask, target = masked_batch(chosen, actions)
        loss = ((network(states) - target).square() * mask).sum() / mask.sum()
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        last = float(loss.detach())
    return last


class FrozenPolicy(policy.Policy):
    def __init__(self, game, rows):
        super().__init__(game, [0, 1])
        self.rows = rows

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        return self.rows[player, state.information_state_string(player)]


def predict_vectors(net, tensor, legal):
    with torch.no_grad():
        return net(torch.tensor([tensor], dtype=torch.float32))[0, legal].tolist()


def estimated_container_bytes(root):
    """Estimate Python replay storage, counting shared objects once per buffer."""
    seen, pending, total = set(), [root], 0
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        total += sys.getsizeof(item)
        if isinstance(item, (list, tuple, collections.deque)):
            pending.extend(item)
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
    return total


def resource_sizes(models, strategy_buffer, value_buffer):
    """Report parameter payload and separate Python replay storage estimates."""
    return {
        "model_parameter_bytes": sum(p.numel() * p.element_size()
                                     for model in models for p in model.parameters()),
        "strategy_replay_estimated_bytes": estimated_container_bytes(strategy_buffer.samples),
        "value_replay_estimated_bytes": estimated_container_bytes(value_buffer),
    }


def freeze_average(states, average, optimizers, buffer, args, rng, iteration):
    """Train and export an average policy from the samples available at a checkpoint."""
    started = time.perf_counter()
    actions = average[0][-1].out_features
    for player in range(2):
        samples = [s for s in buffer.samples if s[1] == player]
        if not samples:
            raise ValueError(f"no average-strategy samples for player {player}")
        for _ in range(args.average_steps):
            batch = [samples[int(i)] for i in rng.integers(len(samples), size=min(args.batch_size, len(samples)))]
            vectors = [(tensor, legal, sigma) for _, _, tensor, legal, sigma, _ in batch]
            inputs, mask, target = masked_batch(vectors, actions)
            weights = torch.tensor([strategy_loss_weight(s[0], iteration, args.gamma) * s[5] for s in batch])
            if not torch.isfinite(weights).all():
                raise ValueError("non-finite strategy importance weight")
            logits = average[player](inputs).masked_fill(~mask, -1e9)
            probs = torch.softmax(logits, dim=1)
            loss = (weights * (probs - target).square().sum(dim=1)).mean()
            optimizers[player].zero_grad()
            loss.backward()
            optimizers[player].step()
    training_seconds = time.perf_counter() - started
    started = time.perf_counter()
    forward_seconds = 0.0
    rows = {}
    for state in states:
        player = state.current_player()
        key = (player, state.information_state_string(player))
        if key in rows:
            continue
        legal = state.legal_actions(player)
        tensor = state.information_state_tensor(player)
        forward_started = time.perf_counter()
        logits = torch.tensor(predict_vectors(average[player], tensor, legal))
        forward_seconds += time.perf_counter() - forward_started
        rows[key] = dict(zip(legal, torch.softmax(logits, dim=0).tolist()))
    return rows, {"average_training_seconds": training_seconds,
                  "policy_export_seconds": time.perf_counter() - started,
                  "policy_forward_seconds": forward_seconds}


def run(game, args, checkpoint_callback=None, *, weighted=False):
    setup_started = time.perf_counter()
    rng = np.random.default_rng(args.seed)
    regret_fallback = getattr(args, "regret_fallback", "uniform")
    hidden_layers = getattr(args, "hidden_layers", 2)
    traversal_game = CachedChanceGame(game) if weighted else game
    histories, states = index_histories(traversal_game, args.max_nodes)
    size = game.information_state_tensor_size()
    actions = game.num_distinct_actions()
    utility_scale = max(abs(game.min_utility()), abs(game.max_utility()))
    if utility_scale <= 0:
        raise ValueError("game must have nonzero utility bounds")
    cumulative = [mlp(size, args.hidden_size, actions, zero=True, hidden_layers=hidden_layers) for _ in range(2)]
    instant = [mlp(size, args.hidden_size, actions, zero=True, hidden_layers=hidden_layers) for _ in range(2)]
    average = [mlp(size, args.hidden_size, actions, hidden_layers=hidden_layers) for _ in range(2)]
    value = HistoryValue(len(states), args.hidden_size, actions, hidden_layers)
    optim = lambda net: torch.optim.Adam(net.parameters(), lr=args.learning_rate)
    opt_r, opt_i, opt_a = [[optim(net) for net in group] for group in (cumulative, instant, average)]
    opt_q = optim(value)
    strategy_buffer = Reservoir(args.capacity, rng)
    value_buffer = collections.deque(maxlen=args.capacity)
    profile = {"sampling_seconds": 0.0, "replay_write_seconds": 0.0,
               "value_samples_seen": 0}
    if checkpoint_callback is not None:
        profile["model_parameter_count"] = sum(
            p.numel() for model in [*cumulative, *instant, *average, value]
            for p in model.parameters())
        profile["model_parameter_bytes"] = sum(
            p.numel() * p.element_size()
            for model in [*cumulative, *instant, *average, value] for p in model.parameters())
        class TimedValueBuffer(collections.deque):
            def append(self, item):
                started = time.perf_counter()
                super().append(item)
                profile["replay_write_seconds"] += time.perf_counter() - started
                profile["value_samples_seen"] += 1

        value_buffer = TimedValueBuffer(maxlen=args.capacity)
    policy_iteration = [1, 1]
    losses = []

    def predict(net, tensor, legal):
        with torch.no_grad():
            return net(torch.tensor([tensor], dtype=torch.float32))[0, legal].tolist()

    def strategy(state, player):
        legal = state.legal_actions(player)
        tensor = state.information_state_tensor(player)
        previous = predict(cumulative[player], tensor, legal)
        if args.variant == "predictive":
            predicted = predict(instant[player], tensor, legal)
            return predictive_strategy(previous, predicted, policy_iteration[player], args.alpha, regret_fallback)
        return regret_match(previous, regret_fallback)

    def store_strategy(t, player, tensor, legal, sigma, importance):
        if checkpoint_callback is not None:
            started = time.perf_counter()
        strategy_buffer.add((t, player, tensor, legal, sigma, importance))
        if checkpoint_callback is not None:
            profile["replay_write_seconds"] += time.perf_counter() - started

    started = time.perf_counter()
    setup_seconds = started - setup_started
    checkpoint_seconds = 0.0
    for iteration in range(1, args.iterations + 1):
        q_cache = {}

        def baseline(history, legal):
            if args.baseline == "zero":
                return [0.0] * len(legal)
            if history not in q_cache:
                with torch.no_grad():
                    q_cache[history] = value(torch.tensor([history]))[0].tolist()
            return [q_cache[history][action] for action in legal]

        iteration_losses = []
        for player in range(2):
            samples = []
            if checkpoint_callback is not None:
                sampling_started = time.perf_counter()
            for _ in range(args.traversals):
                traverse(traversal_game.new_initial_state(), player, args.epsilon, rng, strategy, baseline,
                         histories, samples, store_strategy, value_buffer, iteration, utility_scale)
            if checkpoint_callback is not None:
                profile["sampling_seconds"] += time.perf_counter() - sampling_started
            targets = []
            for tensor, legal, observed in samples:
                old = predict(cumulative[player], tensor, legal)
                targets.append((tensor, legal, bootstrap_target(old, observed, iteration, args.alpha)))
            loss_r = fit_vectors(cumulative[player], opt_r[player], targets, actions,
                                 args.train_steps, args.batch_size, rng)
            loss_i = None
            if args.variant == "predictive":
                if getattr(args, "reset_instant", False):
                    instant[player], opt_i[player] = fresh_instant_network(
                        size, args.hidden_size, actions, args.learning_rate, hidden_layers)
                loss_i = fit_vectors(instant[player], opt_i[player], samples, actions,
                                     args.train_steps, args.batch_size, rng)
            policy_iteration[player] = iteration + 1
            iteration_losses.append([loss_r, loss_i, len(samples)])
        # Off-policy history-value targets use the frozen pre-update Q estimates.
        q_targets = []
        if args.baseline == "learned":
            for history, action, next_id, terminal in value_buffer:
                if next_id is None:
                    target = terminal
                else:
                    state = states[next_id]
                    legal = state.legal_actions()
                    target = sum(p * q for p, q in zip(strategy(state, state.current_player()), baseline(next_id, legal)))
                q_targets.append((history, action, target))
        for _ in range(args.value_steps):
            if not q_targets:
                break
            batch = [q_targets[int(i)] for i in rng.integers(len(q_targets), size=min(args.batch_size, len(q_targets)))]
            ids, acts, target = zip(*batch)
            q = value(torch.tensor(ids))[torch.arange(len(batch)), torch.tensor(acts)]
            loss = (q - torch.tensor(target, dtype=torch.float32)).square().mean()
            opt_q.zero_grad()
            loss.backward()
            opt_q.step()
        losses.append(iteration_losses)
        if checkpoint_callback is not None and iteration in args.checkpoint_iterations:
            checkpoint_started = time.perf_counter()
            checkpoint_profile = dict(profile)
            checkpoint_profile["strategy_samples_seen"] = strategy_buffer.seen
            checkpoint_profile["strategy_samples_retained"] = len(strategy_buffer.samples)
            checkpoint_profile["value_samples_retained"] = len(value_buffer)
            checkpoint_profile["strategy_replay_estimated_bytes"] = estimated_container_bytes(strategy_buffer.samples)
            checkpoint_profile["value_replay_estimated_bytes"] = estimated_container_bytes(value_buffer)
            checkpoint_callback(iteration, checkpoint_started - started - checkpoint_seconds,
                                setup_seconds, states, average, strategy_buffer, args, checkpoint_profile)
            checkpoint_seconds += time.perf_counter() - checkpoint_started

    training = time.perf_counter() - started - checkpoint_seconds
    if checkpoint_callback is not None:
        return {"training_seconds": training, "checkpoint_seconds": checkpoint_seconds,
                "training_profile": profile,
                "strategy_samples_seen": strategy_buffer.seen,
                "strategy_samples_retained": len(strategy_buffer.samples),
                "value_samples_retained": len(value_buffer),
                "advantage_samples_seen": sum(n for pair in losses for _, _, n in pair),
                "history_count": len(states)}, None, None
    started = time.perf_counter()
    variance = None
    if args.variance_check:
        with torch.no_grad():
            q_values = value(torch.arange(len(states))).tolist()
        def learned_q(history, legal):
            return [q_values[history][action] for action in legal]
        def zero_q(history, legal):
            return [0.0] * len(legal)
        variance = {}
        for player in range(2):
            variance[str(player)] = {}
            for name, baseline in (("zero", zero_q), ("learned", learned_q)):
                mean, spread = estimator_moments(traversal_game.new_initial_state(), player, args.epsilon,
                                                 strategy, baseline, histories, utility_scale)
                variance[str(player)][name] = {"mean": mean, "variance": spread}
    variance_seconds = time.perf_counter() - started
    rows, timings = freeze_average(states, average, opt_a, strategy_buffer, args, rng, args.iterations)
    average_training_seconds = timings["average_training_seconds"]
    export_seconds = timings["policy_export_seconds"]
    forward_seconds = timings["policy_forward_seconds"]
    started = time.perf_counter()
    policy_snapshot = FrozenPolicy(game, rows)
    quality = exact_exploitability(game, policy_snapshot)
    br_seconds = time.perf_counter() - started
    models = {"cumulative": [n.state_dict() for n in cumulative],
              "instant": [n.state_dict() for n in instant], "average": [n.state_dict() for n in average],
              "history_value": value.state_dict(), "history_keys": [list(s.history()) for s in states]}
    report = {"algorithm": "deep_pdcfr_plus" if args.variant == "predictive" else "deep_dcfr_plus",
              "variance_reduction": args.baseline == "learned",
              "training_seconds": training, "average_and_export_seconds": average_training_seconds + export_seconds,
              "average_training_seconds": average_training_seconds, "policy_export_seconds": export_seconds,
              "policy_forward_seconds": forward_seconds,
              "exact_br_seconds": br_seconds, "exploitability": quality, "losses": losses,
              "utility_scale": utility_scale, "normalized_exploitability": quality / utility_scale,
              "root_estimator_moments": variance,
              "variance_check_seconds": variance_seconds,
              "strategy_sampling_correction": "inverse_traverser_prefix_reach",
              "history_count": len(states), "strategy_samples_seen": strategy_buffer.seen,
              "strategy_samples_retained": len(strategy_buffer.samples), "value_samples_retained": len(value_buffer),
              "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB"}
    report["resource_sizes"] = resource_sizes([*cumulative, *instant, *average, value],
                                             strategy_buffer, value_buffer)
    return report, rows, models


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=("discounted", "predictive"), required=True)
    parser.add_argument("--baseline", choices=("learned", "zero"), default="learned")
    parser.add_argument("--variance-check", action="store_true", help="enumerate root estimator moments")
    parser.add_argument("--game")
    parser.add_argument("--fixture")
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--traversals", type=int, default=20)
    parser.add_argument("--train-steps", type=int, default=5)
    parser.add_argument("--value-steps", type=int, default=5)
    parser.add_argument("--average-steps", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--capacity", type=int, default=10000)
    parser.add_argument("--hidden-size", type=int, default=64)
    parser.add_argument("--hidden-layers", type=int, default=2)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--epsilon", type=float, default=0.2)
    parser.add_argument("--regret-fallback", choices=("uniform", "argmax"), default="uniform",
                        help="policy when no action has positive predicted or cumulative advantage")
    parser.add_argument("--reset-instant", action="store_true",
                        help="reinitialize the predictive network and Adam before each fit")
    parser.add_argument("--alpha", type=float)
    parser.add_argument("--gamma", type=float, default=2.0)
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.variance_check and args.baseline == "zero":
        parser.error("--variance-check requires a learned baseline")
    if args.alpha is None:
        args.alpha = 2.3 if args.variant == "predictive" else 2.0
    if min(args.iterations, args.traversals, args.train_steps, args.value_steps, args.average_steps,
           args.batch_size, args.capacity, args.hidden_size, args.hidden_layers, args.max_nodes) <= 0:
        parser.error("budgets must be positive")
    if not (0 < args.epsilon <= 1 and np.isfinite(args.alpha) and args.alpha > 0 and
            np.isfinite(args.gamma) and args.gamma >= 0 and np.isfinite(args.learning_rate) and
            args.learning_rate > 0):
        parser.error("invalid exploration, discount or learning rate")
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)
    weighted = bool(args.fixture and "weighted_ranges" in json.loads(Path(args.fixture).read_text()))
    game, fixture = load_sequence_form_game(args.game, args.fixture)
    if not game.get_type().provides_information_state_tensor:
        parser.error("game must provide information-state tensors")
    report, rows, models = run(game, args, weighted=weighted)
    args.output.mkdir(parents=True, exist_ok=True)
    checkpoint = args.output / "models.pt"
    torch.save(models, checkpoint)
    restored = torch.load(checkpoint, map_location="cpu", weights_only=True)
    if restored["history_keys"] != models["history_keys"]:
        raise ValueError("history index checkpoint mismatch")
    for group in ("cumulative", "instant", "average"):
        for original, loaded in zip(models[group], restored[group]):
            if any(not torch.equal(original[key], loaded[key]) for key in original):
                raise ValueError("checkpoint tensor mismatch")
    if any(not torch.equal(models["history_value"][key], restored["history_value"][key])
           for key in models["history_value"]):
        raise ValueError("history value checkpoint mismatch")
    exported = [{"player": p, "information_state": info,
                 "actions": [{"action": a, "probability": v} for a, v in rows[p, info].items()]}
                for p, info in sorted(rows)]
    (args.output / "policy.json").write_text(json.dumps(exported, indent=2) + "\n")
    report.update({"reference": "Xu et al. arXiv:2511.08174v1", "fixture": fixture,
                   "game": game.get_type().short_name, "torch_version": torch.__version__, "device": "cpu",
                   "config": {k: v for k, v in vars(args).items() if k != "output"},
                   "checkpoint_bytes": checkpoint.stat().st_size, "optimizer": "adam",
                   "checkpoint_resume_training": False, "checkpoint_verified": True})
    (args.output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "losses"}, sort_keys=True))


if __name__ == "__main__":
    main()
