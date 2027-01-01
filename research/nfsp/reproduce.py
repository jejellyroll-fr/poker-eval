#!/usr/bin/env python3
"""Train optional OpenSpiel NFSP agents and evaluate a frozen average policy."""

import argparse
import json
import math
import random
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch
from open_spiel.python import policy, rl_environment
from open_spiel.python.pytorch import dqn, nfsp

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.sequence_form.fixture import load_sequence_form_game as load_game
from research.common.chance_cache import CachedChanceSampler, CachedChanceState, PositiveChanceCache, exact_exploitability


class MaskedDQN(dqn.DQN):
    """OpenSpiel 1.2 DQN update with a boolean mask for PyTorch masked_fill."""

    def learn(self):
        if len(self._replay_buffer) < max(self._batch_size, self._min_buffer_size_to_learn):
            return None
        batch = self._replay_buffer.sample(self._batch_size)
        states = torch.tensor(np.asarray([t.info_state for t in batch]), dtype=torch.float32)
        next_states = torch.tensor(np.asarray([t.next_info_state for t in batch]), dtype=torch.float32)
        actions = torch.tensor([t.action for t in batch], dtype=torch.long)
        rewards = torch.tensor([t.reward for t in batch], dtype=torch.float32)
        final = torch.tensor([t.is_final_step for t in batch], dtype=torch.float32)
        legal = torch.tensor(np.asarray([t.legal_actions_mask for t in batch]), dtype=torch.bool)
        self._q_values = self._q_network(states)
        with torch.no_grad():
            self._target_q_values = self._target_q_network(next_states)
            best = self._target_q_values.masked_fill(~legal, -1e9).max(dim=1).values
            target = rewards + (1 - final) * self._discount_factor * best
        predictions = self._q_values.gather(1, actions[:, None]).squeeze(1)
        loss = self.loss_class(predictions, target)
        self._optimizer.zero_grad()
        loss.backward()
        self._optimizer.step()
        return loss


class FrozenPolicy(policy.Policy):
    def __init__(self, game, rows):
        super().__init__(game, [0, 1])
        self.rows = {(row["player"], row["information_state"]): row for row in rows}

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        row = self.rows[player, state.information_state_string(player)]
        probabilities = {entry["action"]: entry["probability"] for entry in row["actions"]}
        if set(probabilities) != set(state.legal_actions(player)):
            raise ValueError("frozen policy legal actions differ from game")
        return probabilities


def freeze_policy(game, agents, max_nodes):
    """Export average-network probabilities, conditioned on legal actions."""
    rows = {}
    stack = [CachedChanceState(game.new_initial_state(), PositiveChanceCache())]
    nodes = 0
    while stack:
        state = stack.pop()
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("policy export tree exceeds --max-nodes")
        if state.is_terminal():
            continue
        if state.is_chance_node():
            stack.extend(state.child(action) for action, probability in state.chance_outcomes() if probability > 0)
            continue
        player = state.current_player()
        legal = state.legal_actions(player)
        info = state.information_state_string(player)
        key = (player, info)
        if key not in rows:
            observations = {"info_state": [None, None], "legal_actions": [None, None],
                            "current_player": player}
            observations["info_state"][player] = state.information_state_tensor(player)
            observations["legal_actions"][player] = legal
            step = rl_environment.TimeStep(observations, None, None, None)
            with agents[player].temp_mode_as(nfsp.MODE.average_policy), torch.no_grad():
                probs = agents[player].step(step, is_evaluation=True).probs
            weights = [float(probs[action]) for action in legal]
            if any(not math.isfinite(p) or p < 0 for p in weights) or sum(weights) <= 0:
                raise ValueError("invalid average-policy probabilities")
            total = math.fsum(weights)
            rows[key] = {"player": player, "information_state": info, "actions": [
                {"action": action, "probability": p / total} for action, p in zip(legal, weights)]}
        stack.extend(state.child(action) for action in legal)
    return [rows[key] for key in sorted(rows)]


def make_agents(env, args):
    size = env.observation_spec()["info_state"][0]
    actions = env.action_spec()["num_actions"]
    layers = [args.hidden_size, args.hidden_size]
    agents = []
    for player in range(2):
        agent = nfsp.NFSP(
            player, size, actions, layers, args.buffer_capacity, args.anticipatory,
            batch_size=args.batch_size, min_buffer_size_to_learn=args.batch_size,
            learn_every=args.learn_every, optimizer_str="adam", rl_learning_rate=0.001,
            sl_learning_rate=0.001, replay_buffer_capacity=args.buffer_capacity,
            epsilon_start=0.1, epsilon_end=0.01, epsilon_decay_duration=args.episodes,
        )
        # OpenSpiel 1.2 uses a float mask in DQN.learn. Keep the NFSP
        # agent and its checkpoint saver aligned with the corrected DQN.
        agent._rl_agent = MaskedDQN(
            player, size, actions, layers, batch_size=args.batch_size,
            min_buffer_size_to_learn=args.batch_size, learn_every=args.learn_every,
            optimizer_str="adam", learning_rate=0.001, replay_buffer_capacity=args.buffer_capacity,
            epsilon_start=0.1, epsilon_end=0.01, epsilon_decay_duration=args.episodes,
        )
        agent._savers[0] = ("q_network", agent._rl_agent._q_network)
        agents.append(agent)
    return agents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game")
    parser.add_argument("--fixture")
    parser.add_argument("--episodes", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--hidden-size", type=int, default=64)
    parser.add_argument("--buffer-capacity", type=int, default=100000)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--learn-every", type=int, default=32)
    parser.add_argument("--anticipatory", type=float, default=0.1)
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.episodes, args.hidden_size, args.buffer_capacity, args.batch_size,
           args.learn_every, args.max_nodes) <= 0 or not 0 < args.anticipatory <= 1:
        parser.error("budgets must be positive and anticipatory must be in (0, 1]")
    if args.buffer_capacity < args.batch_size:
        parser.error("buffer capacity must cover the batch size")
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)
    game, fixture = load_game(args.game, args.fixture)
    if not game.get_type().provides_information_state_tensor:
        parser.error("game must provide information-state tensors")
    env = rl_environment.Environment(game, chance_event_sampler=CachedChanceSampler(args.seed),
                                     enable_legality_check=True)
    agents = make_agents(env, args)
    started = time.perf_counter()
    for _ in range(args.episodes):
        step = env.reset()
        while not step.last():
            agent = agents[step.observations["current_player"]]
            step = env.step([agent.step(step).action])
        for agent in agents:
            agent.step(step)
    training_seconds = time.perf_counter() - started
    args.output.mkdir(parents=True, exist_ok=True)
    checkpoint = args.output / "checkpoint"
    checkpoint.mkdir(exist_ok=True)
    for agent in agents:
        agent.save(str(checkpoint))
    started = time.perf_counter()
    rows = freeze_policy(game, agents, args.max_nodes)
    restored = make_agents(env, args)
    for agent in restored:
        agent.restore(str(checkpoint))
    if freeze_policy(game, restored, args.max_nodes) != rows:
        raise ValueError("restored checkpoint policy differs from trained policy")
    value = exact_exploitability(game, FrozenPolicy(game, rows))
    evaluation_seconds = time.perf_counter() - started
    (args.output / "policy.json").write_text(json.dumps(rows, indent=2) + "\n")
    report = {
        "algorithm": "nfsp", "reference": "OpenSpiel v1.2 PyTorch (Apache-2.0)",
        "game": game.get_type().short_name, "fixture": fixture, "seed": args.seed,
        "config": {key: value for key, value in vars(args).items() if key != "output"},
        "optimizer": "adam", "rl_learning_rate": 0.001, "sl_learning_rate": 0.001,
        "epsilon_start": 0.1, "epsilon_end": 0.01, "discount": 1.0,
        "torch_version": torch.__version__, "numpy_version": np.__version__, "device": "cpu",
        "training_seconds": training_seconds, "checkpoint_verify_and_exact_br_seconds": evaluation_seconds,
        "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
        "reservoir_samples": [len(agent._reservoir_buffer) for agent in agents],
        "replay_samples": [len(agent._rl_agent.replay_buffer) for agent in agents],
        "exploitability": value, "policy_file": "policy.json",
        "checkpoint_resume_training": False, "checkpoint_policy_verified": True,
        "checkpoint_bytes": sum(path.stat().st_size for path in checkpoint.iterdir()),
    }
    (args.output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
