#!/usr/bin/env python3
"""Compare the sequence-form LP on AKQ with its exact -1/18 value."""

import argparse
import json
import math
import os
import time
from fractions import Fraction

from akq_game import AkqPokerGame
from solve import SequenceFormOracle, _json_default


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-sequences", type=int, default=20000)
    parser.add_argument("--max-matrix-cells", type=int, default=10000000)
    parser.add_argument("--max-dense-cells", type=int, default=10000000)
    parser.add_argument("--output", default="/output/akq_sequence_form.json")
    args = parser.parse_args()
    limits = (args.max_nodes, args.max_sequences, args.max_matrix_cells,
              args.max_dense_cells)
    if min(limits) <= 0:
        parser.error("all resource limits must be positive")

    reference = Fraction(-1, 18)
    started = time.perf_counter()
    result = SequenceFormOracle(
        AkqPokerGame(), args.max_nodes, args.max_sequences,
        args.max_matrix_cells, args.max_dense_cells).solve()
    tolerance = 1e-7
    if not math.isclose(result["value_player_0"], float(reference),
                        rel_tol=0.0, abs_tol=tolerance):
        raise SystemExit(
            "AKQ sequence-form value {} differs from exact {}".format(
                result["value_player_0"], reference))

    report = {
        "schema": "akq_sequence_form_v1",
        "game": "AKQ check-or-bet, one ante, one-unit bet",
        "exact_reference_value_player_0": str(reference),
        "exact_reference_source": "tests/game_theory/analytical_oracles.c",
        "comparison_tolerance": tolerance,
        "elapsed_seconds": time.perf_counter() - started,
        "oracle": result,
    }
    output_dir = os.path.dirname(args.output)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True,
                  default=_json_default)
        stream.write("\n")
    print(json.dumps({
        "output": args.output,
        "value_player_0": result["value_player_0"],
        "exact_reference_value_player_0": str(reference),
        "duality_gap": result["duality_gap"],
        "br_exploitability": result["br_exploitability"],
    }, sort_keys=True, default=_json_default))


if __name__ == "__main__":
    main()
