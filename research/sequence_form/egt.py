#!/usr/bin/env python3
"""Bounded Nesterov Excessive Gap Technique sequence-form reference."""

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
import pyspiel
from open_spiel.python.algorithms import exploitability


def _json_default(value):
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"unsupported report value: {type(value).__name__}")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.fixture import load_game

from mirror_prox import _project, _saddle_gap, _uniform_realization
from solve import SequenceFormOracle, _ProfilePolicy, _json_default


def _eg_step(oracle, payoff, flow0, rhs0, flow1, rhs1, iterations, tolerance):
    """Run basic alternating-shrink EGT with Euclidean realization-plan prox."""
    uniform0 = _uniform_realization(oracle, 0)
    uniform1 = _uniform_realization(oracle, 1)
    x_center = _project(np.zeros_like(uniform0), flow0, rhs0, uniform0,
                        tolerance)
    y_center = _project(np.zeros_like(uniform1), flow1, rhs1, uniform1,
                        tolerance)
    operator_norm = float(np.linalg.norm(payoff, ord=2))
    if not math.isfinite(operator_norm):
        raise ValueError("payoff operator norm is not finite")
    if operator_norm <= 0.0:
        return x_center, y_center, operator_norm, 2

    # Euclidean prox has strong-convexity modulus 1 in the Euclidean norm.
    mu_x = operator_norm
    mu_y = operator_norm
    x = x_center
    # EGT minimizes -x^T A y over player 0's plan and maximizes it over
    # player 1's plan, matching player 0's maximin convention for A.
    y = _project(-(payoff.T @ x_center) / mu_y, flow1, rhs1, y_center,
                 tolerance)
    x = _project(x_center + (payoff @ y) / mu_x, flow0, rhs0, x_center,
                 tolerance)

    projections = 4
    for iteration in range(iterations):
        tau = 2.0 / (iteration + 3.0)
        if iteration % 2 == 0:
            # Reduce the minimizer's smoothing parameter while preserving the
            # excessive-gap invariant for exact Euclidean prox operations.
            x_dot = _project((payoff @ y) / mu_x, flow0, rhs0, x, tolerance)
            x_hat = (1.0 - tau) * x + tau * x_dot
            y_hat = _project(-(payoff.T @ x_hat) / mu_y, flow1, rhs1, y,
                             tolerance)
            x_tilde = _project(
                x_dot + (tau / ((1.0 - tau) * mu_x)) * (payoff @ y_hat),
                flow0, rhs0, x_dot, tolerance)
            y = (1.0 - tau) * y + tau * y_hat
            x = (1.0 - tau) * x + tau * x_tilde
            mu_x *= 1.0 - tau
        else:
            # Reduce the maximizer's smoothing parameter.
            y_dot = _project(-(payoff.T @ x) / mu_y, flow1, rhs1, y,
                             tolerance)
            y_hat = (1.0 - tau) * y + tau * y_dot
            x_hat = _project((payoff @ y_hat) / mu_x, flow0, rhs0, x,
                             tolerance)
            y_tilde = _project(
                y_dot - (tau / ((1.0 - tau) * mu_y)) * (payoff.T @ x_hat),
                flow1, rhs1, y_dot, tolerance)
            x = (1.0 - tau) * x + tau * x_hat
            y = (1.0 - tau) * y + tau * y_tilde
            mu_y *= 1.0 - tau
        projections += 3
        if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
            raise RuntimeError("EGT produced a non-finite realization plan")
    return x, y, operator_norm, projections


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", help="OpenSpiel game name (defaults to the Kuhn fixture)")
    parser.add_argument("--fixture", help="shared fixture manifest JSON")
    parser.add_argument("--iterations", type=int, default=200)
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-sequences", type=int, default=20000)
    parser.add_argument("--max-matrix-cells", type=int, default=10000000)
    parser.add_argument("--max-dense-cells", type=int, default=10000000)
    parser.add_argument("--projection-tolerance", type=float, default=1e-10)
    parser.add_argument("--output", default="/output/egt.json")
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
    flow0, rhs0, infos0 = oracle._flow_matrix(0)
    flow1, rhs1, infos1 = oracle._flow_matrix(1)
    payoff = oracle._payoff_matrix()
    x, y, operator_norm, projections = _eg_step(
        oracle, payoff, flow0, rhs0, flow1, rhs1, args.iterations,
        args.projection_tolerance)
    lower, upper, saddle_gap = _saddle_gap(payoff, flow0, rhs0, flow1, rhs1,
                                           x, y)
    strategies = [oracle._behavior_strategy(0, x, infos0),
                  oracle._behavior_strategy(1, y, infos1)]
    profile = _ProfilePolicy(game, strategies)
    br_exploitability = float(exploitability.exploitability(game, profile))
    elapsed = time.perf_counter() - started

    # Any realization plan has coordinates in [0, 1]. Since each projected
    # center is itself feasible, 0.5*n is a conservative Euclidean prox
    # diameter bound; the classic EGT bound assumes exact prox calculations.
    diameter0 = 0.5 * len(x)
    diameter1 = 0.5 * len(y)
    theoretical_bound_exact_prox = (
        4.0 * operator_norm * math.sqrt(diameter0 * diameter1) /
        args.iterations
    )
    report = {
        "algorithm": "nesterov_egt_sequence_form_euclidean_prox",
        "reference": "Hoda, Gilpin, and Pena (2010), basic alternating-shrink EGT",
        "game": game.get_type().short_name,
        "fixture": fixture,
        "scope": "finite two-player sequential zero-sum perfect-recall game",
        "iterations": args.iterations,
        "precision": "float64",
        "prox": "Euclidean projection onto realization-plan flow polytopes by SLSQP",
        "prox_strong_convexity_euclidean": 1.0,
        "payoff_operator_spectral_norm": operator_norm,
        "initial_smoothing_parameters": [operator_norm, operator_norm],
        "final_smoothing_parameters": [
            operator_norm * math.prod(1.0 - 2.0 / (k + 3.0)
                                      for k in range(args.iterations)
                                      if k % 2 == 0),
            operator_norm * math.prod(1.0 - 2.0 / (k + 3.0)
                                      for k in range(args.iterations)
                                      if k % 2 == 1),
        ],
        "prox_projection_calls": projections,
        "projection_tolerance": args.projection_tolerance,
        "saddle_gap_lower_value": lower,
        "saddle_gap_upper_value": upper,
        "sequence_form_saddle_gap": saddle_gap,
        "profile_game_value_player_0": float(x @ payoff @ y),
        "br_exploitability": br_exploitability,
        "reference_lp_value": reference["value_player_0"],
        "reference_duality_gap": reference["duality_gap"],
        "theoretical_gap_bound_assuming_exact_prox": theoretical_bound_exact_prox,
        "theoretical_bound_note": "Numerical SLSQP projections are approximate; report the measured LP saddle gap as the empirical certificate.",
        "flow_residuals": [
            float(np.max(np.abs(flow0 @ x - rhs0))),
            float(np.max(np.abs(flow1 @ y - rhs1))),
        ],
        "minimum_realization_mass": float(min(np.min(x), np.min(y))),
        "sequence_counts": [len(x), len(y)],
        "information_set_counts": [len(infos0), len(infos1)],
        "nodes_enumerated": oracle.nodes,
        "terminal_histories": oracle.terminals,
        "payoff_matrix_cells": int(payoff.size),
        "resource_limits": {
            "max_nodes": args.max_nodes,
            "max_sequences_per_player": args.max_sequences,
            "max_matrix_cells": args.max_matrix_cells,
        },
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
