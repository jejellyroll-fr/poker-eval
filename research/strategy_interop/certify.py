#!/usr/bin/env python3
"""Create a neutral strategy bundle or certify it against an exact OpenSpiel BR."""

import argparse
import hashlib
import json
import math
import shutil
import sys
import time
from pathlib import Path

import pyspiel
from open_spiel.python.algorithms import exploitability

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.abstraction_eval.evaluate import (
    _TabularPolicy,
    _expected_returns,
    _game_infosets,
)


SCHEMA = "poker-eval-strategy/v1"
ROW_SCHEMA = "poker-eval-strategy-row/v1"
NORMALIZATION_TOLERANCE = 1e-9


def _digest_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _game_identity(game, max_nodes):
    game_type = game.get_type()
    if game.num_players() != 2:
        raise ValueError("strategy certificates require exactly two players")
    if game_type.dynamics != pyspiel.GameType.Dynamics.SEQUENTIAL:
        raise ValueError("strategy certificates require a sequential game")
    if game_type.utility != pyspiel.GameType.Utility.ZERO_SUM:
        raise ValueError("strategy certificates require a zero-sum game")

    digest = hashlib.sha256()
    infosets = {}
    node_count = 0

    def add(value):
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)

    def visit(state):
        nonlocal node_count
        node_count += 1
        if node_count > max_nodes:
            raise ValueError("game identity traversal node limit exceeded")
        if state.is_terminal():
            returns = [float(value) for value in state.returns()]
            if any(not math.isfinite(value) for value in returns) or abs(sum(returns)) > 1e-9:
                raise ValueError("game terminal returns must be finite and zero-sum")
            add(["terminal", [value.hex() for value in returns]])
            return
        if state.is_chance_node():
            outcomes = sorted(state.chance_outcomes(), key=lambda pair: int(pair[0]))
            total = sum(float(probability) for _, probability in outcomes)
            if not math.isfinite(total) or abs(total - 1.0) > NORMALIZATION_TOLERANCE:
                raise ValueError("chance probabilities must sum to one")
            add(["chance", [[int(action), float(probability).hex()]
                             for action, probability in outcomes]])
            for action, _ in outcomes:
                visit(state.child(action))
            return

        player = state.current_player()
        info = state.information_state_string(player)
        legal = tuple(sorted(int(action) for action in state.legal_actions(player)))
        if not legal:
            raise ValueError("nonterminal decision state has no legal actions")
        key = (player, info)
        previous = infosets.get(key)
        if previous is not None and previous != legal:
            raise ValueError(f"inconsistent legal actions at {key!r}")
        infosets[key] = legal
        add(["decision", player, info, list(legal)])
        for action in legal:
            visit(state.child(action))

    params = game.get_parameters()
    game_name = game.get_type().short_name
    add(["game", game_name, params, game.num_players(),
         str(game_type.dynamics), str(game_type.utility)])
    visit(game.new_initial_state())
    return {
        "engine": "OpenSpiel",
        "name": game_name,
        "parameters": params,
        "players": 2,
        "dynamics": "sequential",
        "utility": "zero_sum",
        "tree_sha256": digest.hexdigest(),
        "information_set_count": len(infosets),
        "enumeration_nodes": node_count,
    }, infosets


def _load_rows(path, expected_infosets):
    rows = {}
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for line_number, raw_line in enumerate(stream, start=1):
            digest.update(raw_line)
            if not raw_line.strip():
                raise ValueError(f"blank strategy row at line {line_number}")
            try:
                entry = json.loads(raw_line)
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ValueError(f"invalid JSONL row at line {line_number}: {error}") from error
            if entry.get("schema") != ROW_SCHEMA:
                raise ValueError(f"row {line_number} must use schema {ROW_SCHEMA}")
            player = entry.get("player")
            info = entry.get("information_state")
            actions = entry.get("actions")
            if player not in (0, 1) or not isinstance(info, str):
                raise ValueError(f"row {line_number} needs player 0/1 and information_state")
            key = (player, info)
            if key not in expected_infosets:
                raise ValueError(f"row {line_number} references unknown information set {key!r}")
            if key in rows:
                raise ValueError(f"duplicate strategy row for {key!r}")
            if not isinstance(actions, list) or not actions:
                raise ValueError(f"row {line_number} needs explicit action probabilities")
            probabilities = {}
            for item in actions:
                action = item.get("action")
                probability = item.get("probability")
                if not isinstance(action, int) or not isinstance(probability, (int, float)):
                    raise ValueError(f"invalid action probability at row {line_number}")
                probability = float(probability)
                if not math.isfinite(probability) or probability < 0.0:
                    raise ValueError(f"probability must be finite and nonnegative at row {line_number}")
                if action in probabilities:
                    raise ValueError(f"duplicate action {action} at row {line_number}")
                probabilities[action] = probability
            if set(probabilities) != set(expected_infosets[key]):
                raise ValueError(f"row {line_number} does not exactly cover legal actions at {key!r}")
            if abs(sum(probabilities.values()) - 1.0) > NORMALIZATION_TOLERANCE:
                raise ValueError(f"probabilities do not sum to one at row {line_number}")
            rows[key] = probabilities
    missing = set(expected_infosets) - set(rows)
    if missing:
        raise ValueError(f"strategy is incomplete; missing {len(missing)} information sets, first {sorted(missing)[:5]!r}")
    return rows, digest.hexdigest()


def _create_manifest(args):
    source_rows = Path(args.rows).resolve()
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    bundle_rows = output.with_name(output.stem + ".rows.jsonl")
    if source_rows != bundle_rows:
        with open(source_rows, "rb") as source, open(bundle_rows, "wb") as destination:
            shutil.copyfileobj(source, destination, length=1024 * 1024)

    game = pyspiel.load_game(args.game, json.loads(args.parameters))
    identity, infosets = _game_identity(game, args.max_nodes)
    rows, rows_sha = _load_rows(bundle_rows, infosets)
    del rows
    manifest = {
        "schema": SCHEMA,
        "game": identity,
        "mapping": {
            "kind": "identity_exact_game",
            "information_state_key": "OpenSpiel information_state_string",
            "seat_mapping": [0, 1],
            "action_mapping": "OpenSpiel action IDs",
            "abstraction_mapping": None,
        },
        "strategy": {
            "name": args.strategy_name,
            "source": {
                "name": args.source_name,
                "version": args.source_version,
                "provenance": args.provenance,
                "redistribution_permission": args.redistribution_permission,
            },
            "averaging_semantics": args.averaging_semantics,
            "units": args.units,
            "rake_policy": args.rake_policy,
            "quantization": {
                "encoding": args.quantization,
                "max_row_l1_error": args.max_quantization_error,
            },
            "rows": {
                "schema": ROW_SCHEMA,
                "file": bundle_rows.name,
                "sha256": rows_sha,
                "row_count": len(infosets),
            },
        },
    }
    output.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"manifest": str(output), "rows": str(bundle_rows),
                      "game_tree_sha256": identity["tree_sha256"],
                      "strategy_sha256": rows_sha}, sort_keys=True))


def _certify(args):
    manifest_path = Path(args.manifest).resolve()
    manifest_raw = manifest_path.read_bytes()
    manifest = json.loads(manifest_raw)
    if manifest.get("schema") != SCHEMA:
        raise ValueError(f"manifest schema must be {SCHEMA}")
    declared_game = manifest.get("game", {})
    strategy = manifest.get("strategy", {})
    rows_spec = strategy.get("rows", {})
    if rows_spec.get("schema") != ROW_SCHEMA:
        raise ValueError(f"strategy rows schema must be {ROW_SCHEMA}")
    relative_rows = Path(rows_spec.get("file", ""))
    if relative_rows.is_absolute() or ".." in relative_rows.parts:
        raise ValueError("row stream path must be relative to the manifest and remain in its bundle")
    rows_path = manifest_path.parent / relative_rows
    params = declared_game.get("parameters", {})
    game = pyspiel.load_game(declared_game.get("name", ""), params)
    actual_game, infosets = _game_identity(game, args.max_nodes)
    if declared_game.get("tree_sha256") != actual_game["tree_sha256"]:
        raise ValueError("loaded game tree does not match the manifest SHA-256")
    for field in ("engine", "name", "parameters", "players", "dynamics", "utility"):
        if declared_game.get(field) != actual_game.get(field):
            raise ValueError(f"loaded game identity differs from manifest field {field!r}")
    mapping = manifest.get("mapping", {})
    if (mapping.get("kind") != "identity_exact_game" or
            mapping.get("seat_mapping") != [0, 1] or
            mapping.get("action_mapping") != "OpenSpiel action IDs"):
        raise ValueError("only explicit exact-game identity mappings can be certified by this runner")
    source = strategy.get("source")
    required_strategy_fields = {
        "name": strategy.get("name"),
        "averaging_semantics": strategy.get("averaging_semantics"),
        "units": strategy.get("units"),
        "rake_policy": strategy.get("rake_policy"),
    }
    for field, value in required_strategy_fields.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"strategy {field} must be a non-empty string")
    if not isinstance(source, dict):
        raise ValueError("strategy source metadata is required")
    for field in ("name", "version", "provenance", "redistribution_permission"):
        value = source.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"strategy source {field} must be a non-empty string")
    quantization = strategy.get("quantization", {})
    error_bound = quantization.get("max_row_l1_error")
    if (isinstance(error_bound, bool) or not isinstance(error_bound, (int, float)) or
            not math.isfinite(error_bound) or error_bound < 0.0):
        raise ValueError("manifest quantization requires a finite nonnegative max_row_l1_error")

    rows, rows_sha = _load_rows(rows_path, infosets)
    if rows_sha != rows_spec.get("sha256"):
        raise ValueError("strategy row stream hash does not match the manifest")
    if rows_spec.get("row_count") != len(rows):
        raise ValueError("strategy row count does not match the manifest")
    profile = _TabularPolicy(game, rows)

    started = time.perf_counter()
    expected_returns, eval_nodes = _expected_returns(game, profile, args.max_nodes)
    eval_seconds = time.perf_counter() - started
    started = time.perf_counter()
    nash_conv, player_improvements = exploitability.nash_conv(
        game, profile, return_only_nash_conv=False)
    br_seconds = time.perf_counter() - started
    report = {
        "schema": "poker-eval-strategy-certificate/v1",
        "certificate": "exact",
        "guarantee": "nashconv_exact_for_declared_finite_two_player_zero_sum_game",
        "game": actual_game,
        "strategy": {
            "name": strategy.get("name"),
            "source": strategy.get("source"),
            "manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
            "rows_sha256": rows_sha,
            "rows": len(rows),
            "averaging_semantics": strategy.get("averaging_semantics"),
            "units": strategy.get("units"),
            "rake_policy": strategy.get("rake_policy"),
            "quantization": quantization,
            "max_row_l1_quantization_error": float(error_bound),
        },
        "mapping": mapping,
        "expected_returns": expected_returns,
        "nash_conv": float(nash_conv),
        "player_deviation_gains": [float(value) for value in player_improvements],
        "exploitability": float(nash_conv) / 2.0,
        "policy_evaluation_nodes": eval_nodes,
        "policy_evaluation_seconds": eval_seconds,
        "exact_best_response_seconds": br_seconds,
        "probability_normalization_tolerance": NORMALIZATION_TOLERANCE,
        "uncertainty_note": "NashConv is exact for the serialized probabilities; max_row_l1_quantization_error separately bounds deviation from any pre-quantized source policy.",
        "max_nodes_per_traversal": args.max_nodes,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    create = subparsers.add_parser("create-manifest")
    create.add_argument("--game", required=True)
    create.add_argument("--parameters", default="{}", help="OpenSpiel game parameters as JSON object")
    create.add_argument("--rows", required=True, help="neutral strategy JSONL row stream")
    create.add_argument("--output", required=True, help="bundle manifest path; rows are copied beside it")
    create.add_argument("--strategy-name", required=True)
    create.add_argument("--source-name", required=True)
    create.add_argument("--source-version", default="unknown")
    create.add_argument("--provenance", required=True)
    create.add_argument("--redistribution-permission", required=True)
    create.add_argument("--averaging-semantics", required=True)
    create.add_argument("--units", required=True)
    create.add_argument("--rake-policy", required=True)
    create.add_argument("--quantization", choices=("float64", "quantized"), default="float64")
    create.add_argument("--max-quantization-error", type=float, default=0.0)
    create.add_argument("--max-nodes", type=int, default=200000)
    create.set_defaults(func=_create_manifest)

    certify = subparsers.add_parser("certify")
    certify.add_argument("--manifest", required=True)
    certify.add_argument("--output", default="/output/certificate.json")
    certify.add_argument("--max-nodes", type=int, default=200000)
    certify.set_defaults(func=_certify)
    args = parser.parse_args()
    if args.max_nodes <= 0:
        raise SystemExit("max-nodes must be positive")
    if args.command == "create-manifest" and (args.max_quantization_error < 0.0 or
                                                not math.isfinite(args.max_quantization_error)):
        raise SystemExit("max-quantization-error must be finite and nonnegative")
    try:
        args.func(args)
    except (AttributeError, KeyError, OSError, TypeError, ValueError,
            RuntimeError, json.JSONDecodeError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
