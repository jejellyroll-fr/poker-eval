#!/usr/bin/env python3
"""Exact tabular fictitious play with realization-weighted strategy averages."""

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import pyspiel
from open_spiel.python import policy
from open_spiel.python.algorithms import best_response, exploitability

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.fixture import load_game


class Profile(policy.Policy):
    def __init__(self, game, strategies):
        super().__init__(game, [0, 1])
        self.strategies = strategies

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        return self.strategies[player][state.information_state_string(player)]


def collect_realization_plan(game, player, policy_for_player, max_nodes):
    """Enumerate a deterministic best response's perfect-recall realization plan."""
    infos = {}
    sequence_ids = {("root",): 0}
    sequence_reach = {0: 1.0}
    nodes = 0

    def sequence_id(info_state, action):
        key = (info_state, int(action))
        if key not in sequence_ids:
            sequence_ids[key] = len(sequence_ids)
        return sequence_ids[key]

    def walk(state, own_sequence, own_reach):
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("tree node limit exceeded")
        if state.is_terminal():
            return
        if state.is_chance_node():
            outcomes = state.chance_outcomes()
            if not math.isclose(sum(float(p) for _, p in outcomes), 1.0,
                                rel_tol=1e-10, abs_tol=1e-10):
                raise ValueError("chance probabilities do not sum to one")
            for action, probability in outcomes:
                # Realization plans encode only this player's own sequence
                # reach. Chance and opponent reach belong to counterfactual
                # values, not to behavior-policy averaging.
                walk(state.child(action), own_sequence, own_reach)
            return

        current_player = state.current_player()
        legal = tuple(sorted(int(a) for a in state.legal_actions(current_player)))
        if current_player != player:
            for action in legal:
                walk(state.child(action), own_sequence, own_reach)
            return

        info_state = state.information_state_string(player)
        record = infos.get(info_state)
        if record is None:
            record = {"parent": own_sequence, "actions": legal, "children": {}}
            infos[info_state] = record
        elif record["parent"] != own_sequence or record["actions"] != legal:
            raise ValueError("imperfect recall or inconsistent information set")
        for action in legal:
            child_sequence = sequence_id(info_state, action)
            record["children"][action] = child_sequence
        try:
            action_probs = policy_for_player.action_probabilities(state, player)
        except KeyError:
            # A zero-reach information set is outside the BR solver's support;
            # select a legal action to complete the policy without affecting BR value.
            action_probs = {legal[0]: 1.0}
        for action in legal:
            probability = float(action_probs.get(action, 0.0))
            if probability < -1e-12 or not math.isfinite(probability):
                raise ValueError("best-response policy returned an invalid probability")
            child_reach = own_reach * max(0.0, probability)
            child_sequence = record["children"][action]
            previous = sequence_reach.get(child_sequence)
            if previous is not None and not math.isclose(previous, child_reach,
                                                         rel_tol=1e-9, abs_tol=1e-11):
                raise ValueError("realization sequence has inconsistent reach")
            sequence_reach[child_sequence] = child_reach
            walk(state.child(action), child_sequence, child_reach)

    walk(game.new_initial_state(), 0, 1.0)
    return infos, sequence_reach, nodes


def behavior_strategy(infos, realization_mass):
    strategy = {}
    zero_reach = 0
    for info_state, record in infos.items():
        parent_mass = realization_mass.get(record["parent"], 0.0)
        if parent_mass <= 1e-12:
            zero_reach += 1
            probability = 1.0 / len(record["actions"])
            strategy[info_state] = {action: probability for action in record["actions"]}
        else:
            probs = {
                action: realization_mass.get(child, 0.0) / parent_mass
                for action, child in record["children"].items()
            }
            total = sum(probs.values())
            if total <= 0 or not math.isfinite(total):
                raise ValueError("invalid realization-to-behavior conversion")
            strategy[info_state] = {action: max(0.0, p) / total
                                    for action, p in probs.items()}
    return strategy, zero_reach


def add_plan(cumulative, plan):
    for sequence, realization in plan.items():
        cumulative[sequence] = cumulative.get(sequence, 0.0) + realization


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", help="OpenSpiel game name (defaults to the Kuhn fixture)")
    parser.add_argument("--fixture", help="shared fixture manifest JSON")
    parser.add_argument("--iterations", type=int, default=500)
    parser.add_argument("--convention", choices=("alternating", "simultaneous"),
                        default="alternating")
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--output", default="/output/report.json")
    args = parser.parse_args()
    if args.iterations <= 0 or args.max_nodes <= 0:
        raise SystemExit("iterations and max-nodes must be positive")

    try:
        game, fixture = load_game(args.game, args.fixture)
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from error
    game_type = game.get_type()
    if game.num_players() != 2 or game_type.dynamics != pyspiel.GameType.Dynamics.SEQUENTIAL:
        raise SystemExit("tabular fictitious play requires a sequential two-player game")
    if game_type.utility != pyspiel.GameType.Utility.ZERO_SUM:
        raise SystemExit("this runner reports exploitability only for zero-sum games")

    # Seed average policies with uniform legal action probabilities after a full
    # tree pass. The empty sequence is the root realization with mass one.
    initial_plans = []
    initial_infos = []
    for player in (0, 1):
        uniform = _UniformPolicy(game)
        infos, plan, nodes = collect_realization_plan(game, player, uniform,
                                                     args.max_nodes)
        initial_infos.append(infos)
        initial_plans.append(plan)
    cumulative = [dict(), dict()]
    for player in (0, 1):
        add_plan(cumulative[player], initial_plans[player])

    started = time.perf_counter()
    br_evaluations = 0
    for _ in range(args.iterations):
        strategies = [behavior_strategy(initial_infos[p], cumulative[p])[0]
                      for p in (0, 1)]
        profile = Profile(game, strategies)
        response_policies = {}
        response_plans = {}

        order = (0, 1) if args.convention == "alternating" else (0, 1)
        for player in order:
            response = best_response.BestResponsePolicy(
                game, player, profile, game.new_initial_state())
            br_evaluations += 1
            infos, plan, _ = collect_realization_plan(game, player, response,
                                                     args.max_nodes)
            response_policies[player] = (infos, response)
            response_plans[player] = plan
            if args.convention == "alternating":
                add_plan(cumulative[player], plan)
                initial_infos[player] = infos
                strategies[player], _ = behavior_strategy(infos, cumulative[player])
                profile = Profile(game, strategies)
        if args.convention == "simultaneous":
            for player in (0, 1):
                add_plan(cumulative[player], response_plans[player])
                initial_infos[player] = response_policies[player][0]

    final_strategies = [behavior_strategy(initial_infos[p], cumulative[p])[0]
                        for p in (0, 1)]
    final_profile = Profile(game, final_strategies)
    quality = float(exploitability.exploitability(game, final_profile))
    elapsed = time.perf_counter() - started

    report = {
        "algorithm": "tabular_fictitious_play",
        "reference": "OpenSpiel v1.2 exact best response and exploitability",
        "game": game_type.short_name,
        "fixture": fixture,
        "scope": "finite two-player sequential zero-sum perfect-recall game",
        "iterations": args.iterations,
        "update_convention": args.convention,
        "average": "cumulative realization plans converted to behavior policies",
        "exploitability": quality,
        "best_response_calls": br_evaluations,
        "tree_nodes_per_player_enumeration": nodes,
        "elapsed_seconds": elapsed,
        "zero_reach_information_sets": [
            behavior_strategy(initial_infos[p], cumulative[p])[1] for p in (0, 1)
        ],
        "policy": [
            {"player": player, "information_state": info,
             "actions": {str(action): probability for action, probability in probs.items()}}
            for player, mapping in enumerate(final_strategies)
            for info, probs in sorted(mapping.items())
        ],
    }
    output_dir = os.path.dirname(args.output)
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(json.dumps({key: value for key, value in report.items() if key != "policy"},
                     sort_keys=True))


class _UniformPolicy(policy.Policy):
    def __init__(self, game):
        super().__init__(game, [0, 1])

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        actions = state.legal_actions(player)
        return {action: 1.0 / len(actions) for action in actions}


if __name__ == "__main__":
    main()
