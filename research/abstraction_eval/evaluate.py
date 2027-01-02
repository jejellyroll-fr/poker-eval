#!/usr/bin/env python3
"""Lift a frozen abstract policy and evaluate it in the declared original game."""

import argparse
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path

import pyspiel
from open_spiel.python import policy
from open_spiel.python.algorithms import exploitability

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.fixture import load_game
from research.abstraction_eval.local_gaps import local_action_gaps
from research.abstraction_eval.continuation_coverage import continuation_coverage
from research.abstraction_eval import kuhn_abstraction  # Register the optional finite control.


class _TabularPolicy(policy.Policy):
    def __init__(self, game, rows):
        super().__init__(game, list(range(game.num_players())))
        self.rows = rows

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        key = (player, state.information_state_string(player))
        try:
            return self.rows[key]
        except KeyError as error:
            raise ValueError(f"strategy has no row for player {player}, infoset {key[1]!r}") from error


class _LiftedPolicy(policy.Policy):
    def __init__(self, original_game, strategy, mapping):
        super().__init__(original_game, [0, 1])
        self.strategy = strategy
        self.mapping = mapping
        self.compiled = {}

    def action_probabilities(self, state, player_id=None):
        player = state.current_player() if player_id is None else player_id
        original_info = state.information_state_string(player)
        key = (player, original_info)
        if key not in self.compiled:
            try:
                entry = self.mapping[key]
                if "fixed_policy" in entry:
                    self.compiled[key] = entry["fixed_policy"]
                    return self.compiled[key]
                abstract_probs = self.strategy[(player, entry["abstract_information_state"])]
            except KeyError as error:
                raise ValueError(
                    f"missing strategy lift for player {player}, infoset {original_info!r}"
                ) from error
            target_probs = {}
            for original_action, abstract_action, weight in entry["actions"]:
                target_probs[original_action] = (0.0 if abstract_action is None else
                                                 abstract_probs[abstract_action] * weight)
            total = sum(target_probs.values())
            if not math.isfinite(total) or abs(total - 1.0) > 1e-9:
                raise ValueError(
                    f"lifted policy mass is {total!r} at player {player}, infoset {original_info!r}"
                )
            self.compiled[key] = target_probs
        return self.compiled[key]


def _game_infosets(game, max_nodes):
    infosets = {}
    stack = [game.new_initial_state()]
    nodes = 0
    while stack:
        state = stack.pop()
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("game traversal node limit exceeded")
        if state.is_terminal():
            continue
        if state.is_chance_node():
            stack.extend(state.child(action) for action, _ in state.chance_outcomes())
            continue
        player = state.current_player()
        info = state.information_state_string(player)
        legal = tuple(sorted(int(action) for action in state.legal_actions(player)))
        key = (player, info)
        previous = infosets.get(key)
        if previous is not None and previous != legal:
            raise ValueError(f"inconsistent legal actions at player {player}, infoset {info!r}")
        infosets[key] = legal
        stack.extend(state.child(action) for action in legal)
    return infosets, nodes


def _load_strategy(path):
    raw = Path(path).read_bytes()
    payload = json.loads(raw)
    declared_game = payload.get("game") if isinstance(payload, dict) else None
    entries = payload.get("policy") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise ValueError("strategy must be a policy array or a report containing a policy array")
    rows = {}
    for entry in entries:
        player = entry.get("player")
        info = entry.get("information_state")
        actions = entry.get("actions")
        if not isinstance(player, int) or player not in (0, 1) or not isinstance(info, str):
            raise ValueError("strategy rows require player 0/1 and information_state string")
        if isinstance(actions, list):
            probabilities = {}
            for item in actions:
                action = item.get("action")
                probability = item.get("probability")
                if (isinstance(action, bool) or not isinstance(action, int) or
                        isinstance(probability, bool) or
                        not isinstance(probability, (int, float))):
                    raise ValueError(f"strategy row has invalid action probability at player {player}, infoset {info!r}")
                if action in probabilities:
                    raise ValueError(f"strategy row repeats action {action} at player {player}, infoset {info!r}")
                probabilities[action] = float(probability)
        elif isinstance(actions, dict):
            probabilities = {}
            for action, probability in actions.items():
                try:
                    action_id = int(action)
                except (TypeError, ValueError) as error:
                    raise ValueError(f"strategy row has invalid action ID {action!r}") from error
                if (isinstance(probability, bool) or
                        not isinstance(probability, (int, float))):
                    raise ValueError(f"strategy row has invalid probability for action {action!r}")
                if action_id in probabilities:
                    raise ValueError(f"strategy row repeats action {action_id} at player {player}, infoset {info!r}")
                probabilities[action_id] = float(probability)
        else:
            raise ValueError("strategy row actions must be a list or action-probability object")
        if not probabilities or any(not math.isfinite(p) or p < 0.0
                                    for p in probabilities.values()):
            raise ValueError(f"strategy probabilities are invalid at player {player}, infoset {info!r}")
        if abs(sum(probabilities.values()) - 1.0) > 1e-9:
            raise ValueError(f"strategy probabilities do not sum to one at player {player}, infoset {info!r}")
        key = (player, info)
        if key in rows:
            raise ValueError(f"duplicate strategy row for player {player}, infoset {info!r}")
        rows[key] = probabilities
    return rows, hashlib.sha256(raw).hexdigest(), declared_game


def _load_mapping(path, abstract_game, original_game, abstract_infos, original_infos):
    raw = Path(path).read_bytes()
    payload = json.loads(raw)
    version = payload.get("schema_version")
    if version not in (2, 3):
        raise ValueError("mapping schema_version must be 2 or 3")
    if version == 3 and payload.get("mapping_type") != "explicit_continuation_v1":
        raise ValueError("version 3 requires explicit_continuation_v1 mapping_type")
    if payload.get("abstract_game") != abstract_game.get_type().short_name:
        raise ValueError("mapping abstract_game does not match the loaded abstract game")
    if payload.get("original_game") != original_game.get_type().short_name:
        raise ValueError("mapping original_game does not match the loaded original game")
    if payload.get("abstract_parameters") != abstract_game.get_parameters():
        raise ValueError("mapping abstract_parameters do not match the loaded abstract game")
    if payload.get("original_parameters") != original_game.get_parameters():
        raise ValueError("mapping original_parameters do not match the loaded original game")
    rows = {}
    for item in payload.get("information_sets", []):
        player = item.get("player")
        abstract_info = item.get("abstract_information_state")
        original_info = item.get("original_information_state")
        actions = item.get("action_lift")
        if type(player) is not int or player not in (0, 1) or not isinstance(original_info, str):
            raise ValueError("mapping rows require player and both information-state strings")
        key = (player, original_info)
        if key in rows:
            raise ValueError(f"duplicate mapping for player {player}, infoset {original_info!r}")
        if key not in original_infos:
            raise ValueError(f"mapping references an unknown original information set: {key!r}")
        if version == 3 and "fixed_policy" in item:
            if (abstract_info is not None or "action_lift" in item or
                    not isinstance(item.get("continuation_reason"), str) or
                    not item["continuation_reason"].strip()):
                raise ValueError(f"fixed continuation needs a reason and no source mapping at {key!r}")
            fixed = {}
            if not isinstance(item["fixed_policy"], list):
                raise ValueError(f"fixed continuation must be an action list at {key!r}")
            for entry in item["fixed_policy"]:
                action, probability = entry.get("action"), entry.get("probability")
                if (type(action) is not int or action in fixed or type(probability) not in (int, float)
                        or not math.isfinite(probability) or probability < 0):
                    raise ValueError(f"invalid fixed continuation probability at {key!r}")
                fixed[action] = float(probability)
            if set(fixed) != set(original_infos[key]) or abs(sum(fixed.values()) - 1) > 1e-9:
                raise ValueError(f"fixed continuation must cover legal actions and sum to one at {key!r}")
            rows[key] = {"abstract_information_state": None, "actions": [], "fixed_policy": fixed,
                         "continuation_reason": item["continuation_reason"]}
            continue
        if not isinstance(abstract_info, str) or (player, abstract_info) not in abstract_infos:
            raise ValueError(f"mapping references an unknown information set: {key!r} -> {abstract_info!r}")
        if not isinstance(actions, list) or not actions:
            raise ValueError(f"mapping requires explicit action_lift rows at {key!r}")
        edges = []
        seen_original = set()
        weight_by_abstract = {}
        for edge in actions:
            original_action = edge.get("original_action")
            abstract_action = edge.get("abstract_action")
            weight = edge.get("weight")
            if type(original_action) is not int or (type(abstract_action) is not int and
                                                    not (version == 3 and abstract_action is None)):
                raise ValueError(f"action lift IDs must be integers at {key!r}")
            if type(weight) not in (int, float) or not math.isfinite(weight) or weight < 0.0:
                raise ValueError(f"action lift weight must be finite and nonnegative at {key!r}")
            if abstract_action is None and weight != 0:
                raise ValueError(f"unmapped original action must have zero weight at {key!r}")
            if original_action in seen_original:
                raise ValueError(f"duplicate original action {original_action} at {key!r}")
            seen_original.add(original_action)
            edges.append((original_action, abstract_action, float(weight)))
            if abstract_action is not None:
                weight_by_abstract[abstract_action] = weight_by_abstract.get(abstract_action, 0.0) + float(weight)
        if seen_original != set(original_infos[key]):
            raise ValueError(f"action lift does not exactly cover legal original actions at {key!r}")
        if set(weight_by_abstract) != set(abstract_infos[(player, abstract_info)]):
            raise ValueError(f"action lift does not exactly cover abstract actions at {key!r}")
        if any(abs(weight - 1.0) > 1e-9 for weight in weight_by_abstract.values()):
            raise ValueError(f"weights for each abstract action must sum to one at {key!r}")
        rows[key] = {"abstract_information_state": abstract_info, "actions": edges}
    if set(rows) != set(original_infos):
        missing = sorted(set(original_infos) - set(rows))
        raise ValueError(f"mapping omits original information sets: {missing[:5]!r}")
    if payload.get("mapping_type") == "identity_lossless_same_game":
        if (abstract_game.get_type().short_name != original_game.get_type().short_name or
                abstract_game.get_parameters() != original_game.get_parameters()):
            raise ValueError("identity mapping requires the same game and parameters")
        for (_, original_info), row in rows.items():
            if (row["abstract_information_state"] != original_info or
                    any(original != abstract or weight != 1.0
                        for original, abstract, weight in row["actions"])):
                raise ValueError("identity mapping contains a nonidentity row")
    if payload.get("mapping_type") == "kuhn_private_card_merge_v1":
        if (abstract_game.get_type().short_name != "research_kuhn_low_card" or
                original_game.get_type().short_name != "kuhn_poker" or
                abstract_game.get_parameters() or original_game.get_parameters() != {"players": 2}):
            raise ValueError("Kuhn card merge requires the declared default games")
        for (_, original_info), row in rows.items():
            if (row["abstract_information_state"] !=
                    kuhn_abstraction.abstract_information_state(original_info) or
                    any(original != abstract or weight != 1.0
                        for original, abstract, weight in row["actions"])):
                raise ValueError("Kuhn card merge contains an incompatible row")
    return rows, hashlib.sha256(raw).hexdigest(), payload


def _mapping_coverage(mapping, abstract_infos):
    used = {(player, row["abstract_information_state"])
            for (player, _), row in mapping.items() if row["abstract_information_state"] is not None}
    split_actions = 0
    for row in mapping.values():
        counts = {}
        for _, abstract_action, _ in row["actions"]:
            if abstract_action is None:
                continue
            counts[abstract_action] = counts.get(abstract_action, 0) + 1
        split_actions += sum(count > 1 for count in counts.values())
    return {"original_information_sets": len(mapping),
            "mapped_abstract_information_sets": len(used),
            "unused_abstract_information_sets": len(set(abstract_infos) - used),
            "abstract_actions_split_across_original_actions": split_actions,
            "explicit_fixed_continuation_information_sets": sum("fixed_policy" in r for r in mapping.values()),
            "zero_mass_unmapped_original_actions": sum(a is None for r in mapping.values() for _, a, _ in r["actions"]),
            "missing_original_information_sets": 0}


def _expected_returns(game, profile, max_nodes):
    nodes = 0

    def value(state):
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("evaluation node limit exceeded")
        if state.is_terminal():
            returns = [float(result) for result in state.returns()]
            if abs(sum(returns)) > 1e-9:
                raise ValueError("only zero-sum terminal utilities are supported")
            return returns
        if state.is_chance_node():
            outcomes = state.chance_outcomes()
        else:
            player = state.current_player()
            legal = state.legal_actions(player)
            probabilities = profile.action_probabilities(state, player)
            if set(probabilities) != set(legal):
                raise ValueError("policy action support must exactly match legal actions")
            outcomes = [(action, probabilities[action]) for action in legal]
        total_probability = sum(float(probability) for _, probability in outcomes)
        if not math.isfinite(total_probability) or abs(total_probability - 1.0) > 1e-9:
            raise ValueError("chance or strategy probabilities must sum to one")
        result = [0.0] * game.num_players()
        for action, probability in outcomes:
            child = value(state.child(action))
            for player, utility in enumerate(child):
                result[player] += float(probability) * utility
        return result

    return value(game.new_initial_state()), nodes


def _quality(game, profile):
    nash_conv, improvements = exploitability.nash_conv(
        game, profile, return_only_nash_conv=False)
    return {
        "nash_conv": float(nash_conv),
        "player_improvements": [float(value) for value in improvements],
        "exploitability": float(nash_conv) / game.num_players(),
    }


def _write_identity_mapping(game_name, output_path, max_nodes):
    game, _ = load_game(game_name)
    infos, nodes = _game_infosets(game, max_nodes)
    entries = []
    for (player, info), legal_actions in sorted(infos.items()):
        entries.append({
            "player": player,
            "abstract_information_state": info,
            "original_information_state": info,
            "action_lift": [
                {"abstract_action": action, "original_action": action, "weight": 1.0}
                for action in legal_actions
            ],
        })
    output = {
        "schema_version": 2,
        "mapping_type": "identity_lossless_same_game",
        "abstract_game": game.get_type().short_name,
        "original_game": game.get_type().short_name,
        "abstract_parameters": game.get_parameters(),
        "original_parameters": game.get_parameters(),
        "information_sets": entries,
        "enumeration_nodes": nodes,
    }
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--abstract-game", required=True, help="OpenSpiel source abstraction game")
    parser.add_argument("--original-game", required=True, help="OpenSpiel game used for independent evaluation")
    parser.add_argument("--strategy", help="frozen strategy JSON exported by a research runner")
    parser.add_argument("--mapping", help="explicit information-set and action lift manifest")
    parser.add_argument("--write-identity-mapping", help="write a strict identity map when both game names are equal")
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--local-diagnostics", action="store_true",
                        help="report original-game frozen-continuation local action gaps")
    parser.add_argument("--continuation-diagnostics", action="store_true",
                        help="report reach and coverage after explicitly added original actions")
    parser.add_argument("--output", default="/output/abstraction-evaluation.json")
    args = parser.parse_args()
    if args.max_nodes <= 0:
        raise SystemExit("max-nodes must be positive")

    if args.write_identity_mapping:
        if args.abstract_game != args.original_game:
            raise SystemExit("identity mapping generation requires identical game names")
        _write_identity_mapping(args.abstract_game, args.write_identity_mapping, args.max_nodes)
        print(json.dumps({"mapping_written": args.write_identity_mapping}, sort_keys=True))
        return
    if not args.strategy or not args.mapping:
        raise SystemExit("--strategy and --mapping are required for evaluation")

    try:
        abstract_game, abstract_fixture = load_game(args.abstract_game)
        original_game, original_fixture = load_game(args.original_game)
        for label, game in (("abstract", abstract_game), ("original", original_game)):
            game_type = game.get_type()
            if game.num_players() != 2 or game_type.dynamics != pyspiel.GameType.Dynamics.SEQUENTIAL:
                raise ValueError(f"{label} game must be sequential and two-player")
            if game_type.utility != pyspiel.GameType.Utility.ZERO_SUM:
                raise ValueError(f"{label} game must be zero-sum")
        abstract_infos, abstract_nodes = _game_infosets(abstract_game, args.max_nodes)
        original_infos, original_nodes = _game_infosets(original_game, args.max_nodes)
        strategy, strategy_sha256, strategy_game = _load_strategy(args.strategy)
        if strategy_game and strategy_game != abstract_game.get_type().short_name:
            raise ValueError("strategy report game does not match --abstract-game")
        if set(strategy) != set(abstract_infos):
            raise ValueError("strategy must cover every abstract information set exactly")
        for key, legal in abstract_infos.items():
            if set(strategy[key]) != set(legal):
                raise ValueError(f"strategy action support differs from abstract legal actions at {key!r}")
        mapping, mapping_sha256, mapping_payload = _load_mapping(
            args.mapping, abstract_game, original_game, abstract_infos, original_infos)
        original_policy = _LiftedPolicy(original_game, strategy, mapping)
        abstract_policy = _TabularPolicy(abstract_game, strategy)

        started = time.perf_counter()
        abstract_value, abstract_eval_nodes = _expected_returns(
            abstract_game, abstract_policy, args.max_nodes)
        abstract_eval_seconds = time.perf_counter() - started
        started = time.perf_counter()
        abstract_quality = _quality(abstract_game, abstract_policy)
        abstract_br_seconds = time.perf_counter() - started
        started = time.perf_counter()
        original_value, original_eval_nodes = _expected_returns(
            original_game, original_policy, args.max_nodes)
        original_eval_seconds = time.perf_counter() - started
        started = time.perf_counter()
        original_quality = _quality(original_game, original_policy)
        original_br_seconds = time.perf_counter() - started
        local_report = None
        continuation_report = None
        local_seconds = 0.0
        if args.local_diagnostics:
            started = time.perf_counter()
            local_report = local_action_gaps(original_game, original_policy,
                                             args.max_nodes, mapping)
            local_seconds = time.perf_counter() - started
            if any(abs(a - b) > 1e-9 for a, b in
                   zip(local_report["expected_returns"], original_value)):
                raise ValueError("local diagnostic returns differ from original evaluation")
        if args.continuation_diagnostics:
            continuation_report = continuation_coverage(
                original_game, original_policy, mapping, args.max_nodes)
    except (AttributeError, KeyError, OSError, TypeError, ValueError,
            RuntimeError, json.JSONDecodeError) as error:
        raise SystemExit(str(error)) from error

    signed_delta = original_quality["nash_conv"] - abstract_quality["nash_conv"]
    report = {
        "algorithm": "original_game_abstraction_lift_evaluation",
        "scope": "finite two-player sequential zero-sum games with explicit complete information-set/action mapping",
        "abstract_game": abstract_game.get_type().short_name,
        "original_game": original_game.get_type().short_name,
        "abstract_parameters": abstract_game.get_parameters(),
        "original_parameters": original_game.get_parameters(),
        "fixture_provenance": {
            "abstract": abstract_fixture,
            "original": original_fixture,
        },
        "mapping_type": mapping_payload.get("mapping_type", "explicit_user_mapping"),
        "mapping_sha256": mapping_sha256,
        "mapping_coverage": _mapping_coverage(mapping, abstract_infos),
        "strategy_sha256": strategy_sha256,
        "abstract": {
            "expected_returns": abstract_value,
            **abstract_quality,
            "information_sets": len(abstract_infos),
            "enumeration_nodes": abstract_nodes,
            "evaluation_nodes": abstract_eval_nodes,
            "policy_evaluation_seconds": abstract_eval_seconds,
            "br_evaluation_seconds": abstract_br_seconds,
        },
        "original_game_lift": {
            "expected_returns": original_value,
            **original_quality,
            "information_sets": len(original_infos),
            "mapped_information_sets": len(mapping),
            "enumeration_nodes": original_nodes,
            "evaluation_nodes": original_eval_nodes,
            "policy_evaluation_seconds": original_eval_seconds,
            "br_evaluation_seconds": original_br_seconds,
        },
        "nash_conv_delta_original_minus_abstract": signed_delta,
        "delta_interpretation": "diagnostic only; not a rigorous nonnegative abstraction-error bound",
        "missing_rows_or_actions": 0,
        "fallbacks": "none; incomplete mappings and strategy rows are rejected",
        "elapsed_seconds": (abstract_eval_seconds + abstract_br_seconds +
                             original_eval_seconds + original_br_seconds),
        "max_nodes_per_traversal": args.max_nodes,
    }
    if local_report is not None:
        report["original_local_action_gaps"] = local_report
        report["local_diagnostic_seconds"] = local_seconds
    if continuation_report is not None:
        report["original_added_action_coverage"] = continuation_report
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
