#!/usr/bin/env python3
"""Measure tabular OpenSpiel baselines on the neural pilot river fixture."""

import argparse
import hashlib
import json
import math
import platform
import resource
import sys
import time
from pathlib import Path

import numpy as np
from open_spiel.python.algorithms import cfr, discounted_cfr

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research/sequence_form"))
from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture
from research.strategy_interop.verify_neural_policies import verify


def information_states(game, max_nodes):
    """Collect one representative state per information set on the bounded tree."""
    stack = [game.new_initial_state()]
    rows = {}
    count = 0
    while stack:
        state = stack.pop()
        count += 1
        if count > max_nodes:
            raise ValueError("tree exceeds --max-nodes")
        if state.is_terminal():
            continue
        if state.is_chance_node():
            stack.extend(state.child(a) for a, p in state.chance_outcomes() if p > 0)
            continue
        player = state.current_player()
        key = (player, state.information_state_string(player))
        if key in rows and rows[key].legal_actions() != state.legal_actions():
            raise ValueError("inconsistent legal actions in information set")
        rows.setdefault(key, state)
        stack.extend(state.child(a) for a in state.legal_actions())
    return rows


def export_policy(states, policy):
    rows = []
    for (player, info), state in sorted(states.items()):
        probabilities = policy.action_probabilities(state, player)
        rows.append({"player": player, "information_state": info,
                     "actions": [{"action": a, "probability": float(probabilities.get(a, 0))}
                                 for a in state.legal_actions()]})
    return rows


def first_targets(points, targets):
    results = {}
    for target in targets:
        hit = next((p for p in points if p["pot_normalized_exploitability"] <= target), None)
        results[str(target)] = {
            "status": "reached" if hit else "censored",
            "first_observed_iteration": hit["iteration"] if hit else None,
            "solve_seconds": hit["solve_seconds"] if hit else None,
            "elapsed_seconds": hit["elapsed_seconds"] if hit else None,
            "last_observed_iteration": points[-1]["iteration"],
        }
    return results


def run(args):
    started = time.perf_counter()
    fixture = load_weighted_plo_fixture(args.fixture, max_hand_pairs=args.max_nodes)
    if fixture["hole_card_count"] != 4:
        raise ValueError("requires a PLO4 fixture")
    scenario = next((s for s in fixture["scenarios"] if s["street"] == "river"), None)
    if scenario is None:
        raise ValueError("fixture requires a river scenario")
    game = WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"])
    states = information_states(game, args.max_nodes)
    solver = (cfr.CFRPlusSolver(game) if args.solver == "cfr-plus"
              else discounted_cfr.DCFRSolver(game, alpha=2, beta=0, gamma=2))
    setup_seconds = time.perf_counter() - started
    args.output.mkdir(parents=True, exist_ok=False)
    checkpoints = set(args.checkpoints + [args.iterations])
    points = []
    training_seconds = 0.0
    for iteration in range(1, args.iterations + 1):
        tick = time.perf_counter()
        solver.evaluate_and_update_policy()
        training_seconds += time.perf_counter() - tick
        if iteration not in checkpoints:
            continue
        tick = time.perf_counter()
        average = solver.average_policy()
        average_seconds = time.perf_counter() - tick
        tick = time.perf_counter()
        exported = export_policy(states, average)
        raw = (json.dumps(exported, sort_keys=True, indent=2) + "\n").encode()
        (args.output / f"policy-{iteration}.json").write_bytes(raw)
        export_seconds = time.perf_counter() - tick
        tick = time.perf_counter()
        check = verify(game, exported, args.max_nodes, args.max_flow_cells)
        certification_seconds = time.perf_counter() - tick
        quality = check["sequence_form_exploitability"]
        points.append({"iteration": iteration, "exploitability": quality,
                       "pot_normalized_exploitability": quality / 2.0,
                       "training_seconds": training_seconds,
                       "solve_seconds": setup_seconds + training_seconds + average_seconds,
                       "average_seconds": average_seconds,
                       "export_seconds": export_seconds,
                       "certification_seconds": certification_seconds,
                       "elapsed_seconds": time.perf_counter() - started,
                       "policy_sha256": hashlib.sha256(raw).hexdigest(),
                       "independent_check": check})
    report = {"schema": "tabular-plo4-time-to-target/v1", "fixture_id": fixture["fixture_id"],
              "fixture_sha256": fixture["fixture_sha256"], "solver": args.solver,
              "scope": "bounded synthetic one-street PLO4; not the native #284 spot corpus",
              "initial_pot_units": 2.0, "bet_units": 1.0,
              "config": {"iterations": args.iterations, "checkpoints": sorted(checkpoints),
                         "targets": args.targets, "max_nodes": args.max_nodes,
                         "max_flow_cells": args.max_flow_cells,
                         "dcfr_parameters": {"alpha": 2, "beta": 0, "gamma": 2}
                         if args.solver == "dcfr" else None},
              "environment": {"platform": platform.platform(), "machine": platform.machine(),
                              "python": platform.python_version(), "numpy": np.__version__,
                              "precision": "float64"},
              "setup_seconds": setup_seconds, "checkpoints": points,
              "targets": first_targets(points, args.targets),
              "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB"}
    (args.output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="new directory for evidence")
    parser.add_argument("--solver", choices=("cfr-plus", "dcfr"), required=True)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--targets", type=float, nargs="+", default=[0.15, 0.10, 0.05, 0.001])
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-flow-cells", type=int, default=10000000)
    args = parser.parse_args()
    if (args.iterations < 1 or args.max_nodes < 1 or args.max_flow_cells < 1
            or any(i < 1 or i > args.iterations for i in args.checkpoints)
            or any(not math.isfinite(t) or t <= 0 for t in args.targets)
            or len(set(args.targets)) != len(args.targets)):
        parser.error("invalid budgets, checkpoints or targets")
    run(args)


if __name__ == "__main__":
    main()
