#!/usr/bin/env python3
"""Train and independently verify Deep CFR on a bounded PLO4 subgame."""

import argparse
import hashlib
import json
import random
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch
from open_spiel.python.pytorch import deep_cfr

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.chance_cache import CachedChanceGame, CachedChanceState, PositiveChanceCache, exact_exploitability
from research.deep_cfr.reproduce import _LegalActionNormalizedPolicy, _export_tabular_policy
from research.sequence_form.plo_neural_game import PloNeuralGame
from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture
from research.strategy_interop.verify_neural_policies import FrozenPolicy, verify


def run(args):
    fixture = load_weighted_plo_fixture(args.fixture)
    if fixture["hole_card_count"] != 4:
        raise ValueError("this pilot requires a PLO4 fixture")
    scenario = next((s for s in fixture["scenarios"] if s["street"] == args.street), None)
    if scenario is None:
        raise ValueError("requested street is absent from fixture")
    game = PloNeuralGame(WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"]))
    solver = deep_cfr.DeepCFRSolver(
        game, policy_network_layers=(args.hidden_size, args.hidden_size),
        advantage_network_layers=(args.hidden_size, args.hidden_size),
        num_iterations=args.iterations, num_traversals=args.traversals,
        learning_rate=args.learning_rate, memory_capacity=args.capacity,
        batch_size_advantage=args.batch_size, batch_size_strategy=args.batch_size,
        policy_network_train_steps=args.train_steps, advantage_network_train_steps=args.train_steps,
    )
    solver._root_node = CachedChanceState(solver._root_node, PositiveChanceCache())
    started = time.perf_counter()
    _, losses, policy_loss = solver.solve()
    training = time.perf_counter() - started
    forward = {"seconds": 0.0, "calls": 0}

    def before(module, inputs):
        forward["started"] = time.perf_counter()

    def after(module, inputs, output):
        forward["seconds"] += time.perf_counter() - forward.pop("started")
        forward["calls"] += 1

    hooks = [solver._policy_network.register_forward_pre_hook(before),
             solver._policy_network.register_forward_hook(after)]
    started = time.perf_counter()
    try:
        rows = _export_tabular_policy(CachedChanceGame(game), _LegalActionNormalizedPolicy(solver))
    finally:
        for hook in hooks:
            hook.remove()
    export_seconds = time.perf_counter() - started
    frozen = {(row["player"], row["information_state"]):
              {a["action"]: a["probability"] for a in row["actions"]} for row in rows}
    started = time.perf_counter()
    quality = exact_exploitability(game, FrozenPolicy(game, frozen))
    br_seconds = time.perf_counter() - started
    started = time.perf_counter()
    cross_check = verify(game, rows, args.max_nodes, args.max_flow_cells)
    verification_seconds = time.perf_counter() - started
    args.output.mkdir(parents=True, exist_ok=True)
    checkpoint = args.output / "policy.pt"
    torch.save(solver._policy_network.state_dict(), checkpoint)
    restored = deep_cfr.MLP(game.information_state_tensor_size(), [args.hidden_size] * 2,
                            game.num_distinct_actions())
    restored.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True))
    solver._policy_network = restored.eval()
    if _export_tabular_policy(CachedChanceGame(game), _LegalActionNormalizedPolicy(solver)) != rows:
        raise ValueError("restored checkpoint policy differs")
    (args.output / "policy.json").write_text(json.dumps(rows, indent=2) + "\n")
    report = {"algorithm": "deep_cfr", "fixture": {k: fixture[k] for k in (
                  "fixture_id", "fixture_sha256", "manifest")}, "street": args.street,
              "game": game.get_type().short_name, "config": {
                  k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items() if k != "output"},
              "training_seconds": training, "policy_export_seconds": export_seconds,
              "policy_forward_seconds": forward["seconds"], "policy_forward_calls": forward["calls"],
              "exact_br_seconds": br_seconds, "independent_verification_seconds": verification_seconds,
              "exploitability": quality, "sequence_form_check": cross_check,
              "checkpoint_bytes": checkpoint.stat().st_size, "checkpoint_policy_verified": True,
              "checkpoint_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
              "policy_sha256": hashlib.sha256((args.output / "policy.json").read_bytes()).hexdigest(),
              "checkpoint_resume_training": False, "strategy_buffer_samples": len(solver.strategy_buffer),
              "advantage_buffer_samples": [len(b) for b in solver.advantage_buffers],
              "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
              "torch_version": str(torch.__version__), "device": "cpu",
              "policy_loss": None if policy_loss is None else float(policy_loss),
              "scope": "bounded one-street synthetic PLO4 subgame"}
    (args.output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--street", choices=("turn", "river"), required=True)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--traversals", type=int, default=10)
    parser.add_argument("--train-steps", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--capacity", type=int, default=10000)
    parser.add_argument("--hidden-size", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-flow-cells", type=int, default=10000000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.iterations, args.traversals, args.train_steps, args.batch_size, args.capacity,
           args.hidden_size, args.learning_rate, args.max_nodes, args.max_flow_cells) <= 0:
        parser.error("budgets must be positive")
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)
    print(json.dumps(run(args), sort_keys=True))


if __name__ == "__main__":
    main()
