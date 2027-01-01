#!/usr/bin/env python3
"""Run discounted neural CFR on the bounded PLO4 oracle game."""

import argparse
import hashlib
import json
import math
import random
import resource
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.chance_cache import CachedChanceGame
from research.discounted_deep_cfr.reproduce import mlp, run
from research.discounted_deep_cfr.traversal import index_histories
from research.sequence_form.plo_neural_game import PloNeuralGame
from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture
from research.strategy_interop.verify_neural_policies import verify


def restored_rows(game, checkpoint, hidden_size, max_nodes):
    saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
    networks = [mlp(game.information_state_tensor_size(), hidden_size, game.num_distinct_actions()) for _ in range(2)]
    if len(saved["average"]) != 2:
        raise ValueError("checkpoint must contain two average networks")
    for network, state in zip(networks, saved["average"]):
        network.load_state_dict(state)
        network.eval()
    _, states = index_histories(CachedChanceGame(game), max_nodes)
    rows = {}
    with torch.no_grad():
        for state in states:
            player = state.current_player()
            key = player, state.information_state_string(player)
            if key not in rows:
                legal = state.legal_actions(player)
                tensor = torch.tensor([state.information_state_tensor(player)], dtype=torch.float32)
                logits = networks[player](tensor)[0, legal]
                rows[key] = dict(zip(legal, torch.softmax(logits, dim=0).tolist()))
    return rows


def execute(args):
    fixture = load_weighted_plo_fixture(args.fixture)
    if fixture["hole_card_count"] != 4:
        raise ValueError("this pilot requires PLO4")
    scenario = next((s for s in fixture["scenarios"] if s["street"] == args.street), None)
    if scenario is None:
        raise ValueError("requested street is absent from fixture")
    game = PloNeuralGame(WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"]))
    report, rows, models = run(game, args)
    args.output.mkdir(parents=True, exist_ok=True)
    checkpoint = args.output / "models.pt"
    torch.save(models, checkpoint)
    restored = restored_rows(game, checkpoint, args.hidden_size, args.max_nodes)
    if restored != rows:
        raise ValueError("restored average policy differs from exported policy")
    exported = [{"player": p, "information_state": info, "actions": [
        {"action": a, "probability": v} for a, v in rows[p, info].items()]} for p, info in sorted(rows)]
    check = verify(game, exported, args.max_nodes, args.max_flow_cells)
    policy_path = args.output / "policy.json"
    policy_path.write_text(json.dumps(exported, indent=2) + "\n")
    report.update({"fixture": {k: fixture[k] for k in ("fixture_id", "fixture_sha256", "manifest")},
                   "game": game.get_type().short_name, "street": args.street,
                   "config": {k: v for k, v in vars(args).items() if k != "output"},
                   "checkpoint_bytes": checkpoint.stat().st_size, "checkpoint_policy_verified": True,
                   "checkpoint_resume_training": False, "sequence_form_check": check,
                   "checkpoint_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
                   "policy_sha256": hashlib.sha256(policy_path.read_bytes()).hexdigest(),
                   "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                   "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
                   "torch_version": str(torch.__version__), "device": "cpu",
                   "scope": "bounded one-street synthetic PLO4 subgame"})
    (args.output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--street", choices=("turn", "river"), required=True)
    parser.add_argument("--variant", choices=("discounted", "predictive"), required=True)
    parser.add_argument("--baseline", choices=("learned", "zero"), default="learned")
    parser.add_argument("--variance-check", action="store_true")
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--traversals", type=int, default=20)
    parser.add_argument("--train-steps", type=int, default=3)
    parser.add_argument("--value-steps", type=int, default=3)
    parser.add_argument("--average-steps", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--capacity", type=int, default=10000)
    parser.add_argument("--hidden-size", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--epsilon", type=float, default=0.2)
    parser.add_argument("--alpha", type=float, default=2.0)
    parser.add_argument("--gamma", type=float, default=2.0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-flow-cells", type=int, default=10000000)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.iterations, args.traversals, args.train_steps, args.value_steps, args.average_steps,
           args.batch_size, args.capacity, args.hidden_size, args.learning_rate, args.alpha,
           args.max_nodes, args.max_flow_cells) <= 0 or not 0 < args.epsilon <= 1 or args.gamma < 0 or not all(
               math.isfinite(value) for value in (args.learning_rate, args.alpha, args.gamma, args.epsilon)):
        parser.error("invalid budgets or discount parameters")
    if args.variance_check and args.baseline == "zero":
        parser.error("variance check requires a learned baseline")
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)
    report = execute(args)
    print(json.dumps({k: v for k, v in report.items() if k != "losses"}, sort_keys=True))


if __name__ == "__main__":
    main()
