"""Generate a frozen Kuhn card-merge mapping and CFR strategy for offline checks."""
import argparse
import json
from pathlib import Path

import pyspiel
from open_spiel.python.algorithms import cfr

from . import kuhn_abstraction
from .evaluate import _game_infosets


def generate(iterations):
    if iterations <= 0:
        raise ValueError("iterations must be positive")
    abstract = pyspiel.load_game("research_kuhn_low_card")
    original = pyspiel.load_game("kuhn_poker")
    abstract_infos, _ = _game_infosets(abstract, 200000)
    original_infos, _ = _game_infosets(original, 200000)
    solver = cfr.CFRSolver(abstract)
    for _ in range(iterations):
        solver.evaluate_and_update_policy()
    policy = solver.average_policy()
    strategy = []
    for (player, info), legal in sorted(abstract_infos.items()):
        probabilities = policy.policy_for_key(info)
        strategy.append({"player": player, "information_state": info,
                         "actions": {str(a): float(probabilities[a]) for a in legal}})
    rows = []
    for (player, info), legal in sorted(original_infos.items()):
        source = kuhn_abstraction.abstract_information_state(info)
        if abstract_infos.get((player, source)) != legal:
            raise ValueError("incompatible action support")
        rows.append({"player": player, "original_information_state": info,
                     "abstract_information_state": source,
                     "action_lift": [{"original_action": a, "abstract_action": a, "weight": 1.0}
                                     for a in legal]})
    mapping = {"schema_version": 2, "mapping_type": "kuhn_private_card_merge_v1",
               "abstract_game": abstract.get_type().short_name,
               "original_game": original.get_type().short_name,
               "abstract_parameters": abstract.get_parameters(),
               "original_parameters": original.get_parameters(), "information_sets": rows}
    return mapping, {"game": abstract.get_type().short_name, "algorithm": "CFR",
                     "iterations": iterations, "policy": strategy}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=200)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    mapping, strategy = generate(args.iterations)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for name, value in (("mapping.json", mapping), ("strategy.json", strategy)):
        (args.output_dir / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
