#!/usr/bin/env python3
"""Euclidean Mirror-Prox reference solver over sequence-form realization plans."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pyspiel
from scipy.optimize import LinearConstraint, linprog, minimize
from open_spiel.python.algorithms import exploitability

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.fixture import load_game

try:
    from .solve import SequenceFormOracle, _ProfilePolicy, _json_default
    from .run_first_order import run as run_first_order
    from .first_order_metrics import environment
except ImportError:
    from solve import SequenceFormOracle, _ProfilePolicy, _json_default
    from run_first_order import run as run_first_order
    from first_order_metrics import environment


def _project(point, flow, rhs, initial, tolerance):
    """Euclidean projection onto one sequence-form realization polytope."""
    constraint = LinearConstraint(flow.toarray(), rhs, rhs)
    result = minimize(
        lambda value: 0.5 * float(np.dot(value - point, value - point)),
        initial.copy(),
        jac=lambda value: value - point,
        method="SLSQP",
        bounds=[(0.0, None)] * len(point),
        constraints=[constraint],
        options={"ftol": tolerance, "maxiter": 500, "disp": False},
    )
    if not result.success:
        raise RuntimeError("sequence-form projection failed: " + result.message)
    projected = result.x
    if np.min(projected) < -1e-8 or np.max(np.abs(flow @ projected - rhs)) > 1e-7:
        raise RuntimeError("sequence-form projection returned an infeasible plan")
    projected[projected < 0.0] = 0.0
    return projected


def _uniform_realization(oracle, player):
    realization = np.zeros(len(oracle.sequence_keys[player]), dtype=np.float64)
    realization[0] = 1.0
    # Infosets are discovered in tree order; each predecessor sequence is
    # allocated before its descendants.
    for info_state, record in oracle.infosets[player].items():
        parent = realization[record["parent"]]
        weight = parent / len(record["actions"])
        for action in record["actions"]:
            sequence = oracle.sequence_ids[player][(info_state, action)]
            realization[sequence] = weight
    return realization


def _saddle_gap(payoff, flow0, rhs0, flow1, rhs1, x, y):
    n0, n1 = payoff.shape
    max_player0 = linprog(-(payoff @ y), A_eq=flow0, b_eq=rhs0,
                          bounds=[(0.0, None)] * n0, method="highs")
    min_player1 = linprog(payoff.T @ x, A_eq=flow1, b_eq=rhs1,
                          bounds=[(0.0, None)] * n1, method="highs")
    if not max_player0.success or not min_player1.success:
        raise RuntimeError("best-response LP failed while measuring saddle gap")
    # Against fixed y, player 0's maximum payoff is an upper bound on the
    # game value. Against fixed x, player 1's minimum payoff is a lower bound.
    lower = float(min_player1.fun)
    upper = float(-max_player0.fun)
    return lower, upper, max(0.0, upper - lower)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", help="OpenSpiel game name (defaults to the Kuhn fixture)")
    parser.add_argument("--fixture", help="shared fixture manifest JSON")
    parser.add_argument("--iterations", type=int, default=500)
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-sequences", type=int, default=20000)
    parser.add_argument("--max-matrix-cells", type=int, default=10000000)
    parser.add_argument("--max-dense-cells", type=int, default=10000000)
    parser.add_argument("--projection-tolerance", type=float, default=1e-10)
    parser.add_argument("--resume", help="Resume a compatible checkpoint")
    parser.add_argument("--checkpoint", help="Write a checkpoint after the requested additional iterations")
    parser.add_argument("--output", default="/output/mirror-prox.json")
    args = parser.parse_args()
    if min(args.iterations, args.max_nodes, args.max_sequences,
           args.max_matrix_cells, args.max_dense_cells) <= 0 or args.projection_tolerance <= 0:
        raise SystemExit("limits, iterations, and projection tolerance must be positive")

    try:
        game, fixture = load_game(args.game, args.fixture)
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
    oracle = SequenceFormOracle(game, args.max_nodes, args.max_sequences,
                                args.max_matrix_cells, args.max_dense_cells)
    started = time.perf_counter()
    reference = oracle.solve()
    reference_seconds = time.perf_counter() - started
    flow0, rhs0, infos0 = oracle._flow_matrix(0)
    flow1, rhs1, infos1 = oracle._flow_matrix(1)
    payoff = oracle._payoff_matrix()
    uniform0 = _uniform_realization(oracle, 0)
    uniform1 = _uniform_realization(oracle, 1)
    solve_started = time.perf_counter()
    (average_x, average_y), state = run_first_order(
        "mirror_prox", payoff, flow0, rhs0, flow1, rhs1, uniform0, uniform1,
        _project, args.projection_tolerance, args.iterations, str(game),
        args.resume, args.checkpoint)
    lipschitz = state["norm"]
    step_size = 0.5 / lipschitz if lipschitz else 1.0

    solve_seconds = time.perf_counter() - solve_started
    br_started = time.perf_counter()
    _, _, saddle_gap = _saddle_gap(payoff, flow0, rhs0, flow1, rhs1,
                                   average_x, average_y)
    strategies = [oracle._behavior_strategy(0, average_x, infos0),
                  oracle._behavior_strategy(1, average_y, infos1)]
    profile = _ProfilePolicy(game, strategies)
    br_exploitability = float(exploitability.exploitability(game, profile))
    br_seconds = time.perf_counter() - br_started
    elapsed = time.perf_counter() - started
    report = {
        "algorithm": "euclidean_mirror_prox_sequence_form",
        "reference": "bounded sequence-form LP and OpenSpiel exact best response",
        "game": game.get_type().short_name,
        "fixture": fixture,
        "scope": "finite two-player sequential zero-sum perfect-recall game",
        "iterations": state["iteration"],
        "checkpoint_identity": state["identity"],
        "environment": environment(),
        "timing_seconds": {"reference_lp": reference_seconds, "additional_solve": solve_seconds, "br": br_seconds},
        "algorithm_matrix_vector_products": 4 * state["iteration"],
        "step_size": step_size,
        "operator_lipschitz_upper_bound": lipschitz,
        "projection": "Euclidean projection onto realization-plan flow polytope via SLSQP",
        "average": "ergodic average of extragradient midpoint realization plans",
        "sequence_form_saddle_gap": saddle_gap,
        "br_exploitability": br_exploitability,
        "reference_lp_value": reference["value_player_0"],
        "reference_duality_gap": reference["duality_gap"],
        "flow_residuals": [
            float(np.max(np.abs(flow0 @ average_x - rhs0))),
            float(np.max(np.abs(flow1 @ average_y - rhs1))),
        ],
        "sequence_counts": [len(average_x), len(average_y)],
        "elapsed_seconds": elapsed,
        "policy": [
            {"player": player, "information_state": info,
             "actions": {str(action): probability for action, probability in probs.items()}}
            for player, mapping in enumerate(strategies)
            for info, probs in sorted(mapping.items())
        ],
    }
    output_dir = os.path.dirname(args.output)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True, default=_json_default)
        stream.write("\n")
    print(json.dumps({key: value for key, value in report.items() if key != "policy"},
                     sort_keys=True, default=_json_default))


if __name__ == "__main__":
    main()
