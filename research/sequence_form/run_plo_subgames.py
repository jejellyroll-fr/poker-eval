#!/usr/bin/env python3
"""Solve all versioned weighted PLO fixture subgames with the LP oracle."""

import argparse
import json
import os
import time
from pathlib import Path

from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture
from solve import SequenceFormOracle


def _json_default(value):
    if hasattr(value, "item"):
        return value.item()
    raise TypeError("unsupported JSON value: " + type(value).__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    fixture_dir = Path(__file__).resolve().parent / "fixtures"
    parser.add_argument(
        "--fixture", action="append", dest="fixtures",
        help="weighted PLO manifest (repeat to select multiple; defaults to PLO4/5/6)")
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-sequences", type=int, default=20000)
    parser.add_argument("--max-matrix-cells", type=int, default=10000000)
    parser.add_argument("--max-dense-cells", type=int, default=10000000)
    parser.add_argument(
        "--gambit-lp", action="store_true",
        help="cross-check each bounded PLO subgame with optional PyGambit")
    parser.add_argument("--output", default="/output/plo_subgames.json")
    args = parser.parse_args()

    limits = (args.max_nodes, args.max_sequences, args.max_matrix_cells,
              args.max_dense_cells)
    if min(limits) <= 0:
        parser.error("all resource limits must be positive")

    fixture_paths = args.fixtures or [
        str(fixture_dir / "weighted_plo{}_showdown_v1.json".format(count))
        for count in (4, 5, 6)
    ]
    started = time.perf_counter()
    scenarios = []
    for fixture_path in fixture_paths:
        fixture = load_weighted_plo_fixture(fixture_path)
        for scenario in fixture["scenarios"]:
            scenario_started = time.perf_counter()
            game = WeightedPloSubgame(scenario["board_cards"],
                                       scenario["outcomes"])
            oracle = SequenceFormOracle(
                game, args.max_nodes, args.max_sequences,
                args.max_matrix_cells, args.max_dense_cells)
            result = oracle.solve()
            external_cross_check = None
            if args.gambit_lp:
                try:
                    from gambit_crosscheck import cross_check_with_gambit
                    external_cross_check = cross_check_with_gambit(
                        game, result["value_player_0"], args.max_nodes,
                        SequenceFormOracle(
                            game, args.max_nodes, args.max_sequences,
                            args.max_matrix_cells, args.max_dense_cells))
                except (RuntimeError, ValueError, OSError) as error:
                    raise SystemExit(
                        "Gambit cross-check failed for {} {}: {}".format(
                            fixture["fixture_id"], scenario["street"], error)
                    ) from error
            scenarios.append({
                "fixture_id": fixture["fixture_id"],
                "fixture_sha256": fixture["fixture_sha256"],
                "manifest": fixture["manifest"],
                "hole_card_count": fixture["hole_card_count"],
                "street": scenario["street"],
                "board_cards": scenario["board_cards"],
                "compatible_hand_pairs": scenario["compatible_hand_pairs"],
                "terminal_deals": scenario["terminal_deals"],
                "chance_probability_sum": scenario["probability_sum"],
                "elapsed_seconds": time.perf_counter() - scenario_started,
                "oracle": result,
                **({"external_cross_check": external_cross_check}
                   if external_cross_check is not None else {}),
            })

    report = {
        "schema": "weighted_plo_sequence_form_batch_v1",
        "algorithm": "independent_plo_payoff_plus_sequence_form_saddle_lp",
        "scope": "bounded one-street check-bet-fold-call PLO-high subgames",
        "resource_limits": {
            "max_nodes": args.max_nodes,
            "max_sequences": args.max_sequences,
            "max_matrix_cells": args.max_matrix_cells,
            "max_dense_cells": args.max_dense_cells,
        },
        "scenario_count": len(scenarios),
        "elapsed_seconds": time.perf_counter() - started,
        "scenarios": scenarios,
    }
    output_dir = os.path.dirname(args.output)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True, default=_json_default)
        stream.write("\n")

    summary = [{
        "fixture_id": scenario["fixture_id"],
        "street": scenario["street"],
        "value_player_0": scenario["oracle"]["value_player_0"],
        "duality_gap": scenario["oracle"]["duality_gap"],
        "br_exploitability": scenario["oracle"]["br_exploitability"],
        "terminal_deals": scenario["terminal_deals"],
        **({"gambit_value_player_0":
            scenario["external_cross_check"]["gambit_value_player_0"],
            "gambit_value_absolute_difference":
            scenario["external_cross_check"]["value_absolute_difference"],
            "gambit_br_exploitability":
            scenario["external_cross_check"]["original_game_br_exploitability"]}
           if "external_cross_check" in scenario else {}),
    } for scenario in scenarios]
    print(json.dumps({
        "scenario_count": len(scenarios),
        "output": args.output,
        "scenarios": summary,
    }, sort_keys=True, default=_json_default))


if __name__ == "__main__":
    main()
