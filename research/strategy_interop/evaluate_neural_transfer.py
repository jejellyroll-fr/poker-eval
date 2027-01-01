#!/usr/bin/env python3
"""Evaluate frozen NFSP or SD-CFR networks on held-out weighted poker fixtures."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import math
import resource
import sys
import time
from pathlib import Path

import numpy as np
import torch
from open_spiel.python.pytorch import deep_cfr, dqn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.chance_cache import CachedChanceGame, exact_exploitability
from research.sd_cfr.reproduce import FrozenPolicy, freeze_average
from research.sequence_form.fixture import load_sequence_form_game


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def fixture_split(source, target):
    """Require matching rules and a different board, and describe hand overlap."""
    if source.get("parameters") != target.get("parameters"):
        raise ValueError("source and target betting parameters differ")
    for key in ("open_spiel_name", "variant", "players", "dynamics", "utility"):
        if source["game"].get(key) != target["game"].get(key):
            raise ValueError(f"source and target game differ in {key}")
    if {card.upper() for card in source["game"]["board_cards"]} == {
            card.upper() for card in target["game"]["board_cards"]}:
        raise ValueError("held-out board must differ from the training board")

    def hands(manifest):
        return {tuple(sorted(card.upper() for card in hand["cards"]))
                for player in manifest["weighted_ranges"] for hand in player}

    overlap = len(hands(source) & hands(target))
    return {"board_held_out": True, "shared_private_hands": overlap,
            "all_private_hands_held_out": overlap == 0}


def load_networks(artifact, report, game):
    config = report["config"]
    size, actions = game.information_state_tensor_size(), game.num_distinct_actions()
    layers = [config["hidden_size"]] * 2
    algorithm = report["algorithm"]
    if algorithm == "nfsp":
        paths = [artifact / "checkpoint" / f"avg_network_pid{player}" for player in range(2)]
        networks = [dqn.MLP(size, layers, actions) for _ in paths]
        for network, path in zip(networks, paths):
            network.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
            network.eval()
    elif algorithm == "single_deep_cfr":
        paths = [artifact / "history.pt"]
        history = torch.load(paths[0], map_location="cpu", weights_only=True)
        if len(history) != 2 or any(len(player) != config["iterations"] for player in history):
            raise ValueError("checkpoint history does not match the reported iterations")
        networks = [[], []]
        for player, states in enumerate(history):
            for state in states:
                network = deep_cfr.MLP(size, layers, actions)
                network.load_state_dict(state)
                networks[player].append(network.eval())
    else:
        raise ValueError("only NFSP and Single Deep CFR checkpoints are supported")
    return networks, [{"name": str(path.relative_to(artifact)), "bytes": path.stat().st_size,
                       "sha256": digest(path)} for path in paths]


def freeze_nfsp(game, networks, max_nodes):
    rows = {}
    stack = [CachedChanceGame(game).new_initial_state()]
    nodes = 0
    with torch.no_grad():
        while stack:
            state = stack.pop()
            nodes += 1
            if nodes > max_nodes:
                raise ValueError("policy export tree exceeds --max-nodes")
            if state.is_terminal():
                continue
            if state.is_chance_node():
                stack.extend(state.child(action) for action, _ in state.chance_outcomes())
                continue
            player = state.current_player()
            legal = state.legal_actions(player)
            key = player, state.information_state_string(player)
            if key not in rows:
                tensor = torch.tensor([state.information_state_tensor(player)], dtype=torch.float32)
                probabilities = torch.softmax(networks[player](tensor), dim=1)[0].numpy()[legal]
                total = math.fsum(map(float, probabilities))
                if not np.all(np.isfinite(probabilities)) or total <= 0:
                    raise ValueError("invalid network probabilities")
                rows[key] = dict(zip(legal, (float(p) / total for p in probabilities)))
            stack.extend(state.child(action) for action in legal)
    return rows, nodes


def check_source_export(rows, path, tolerance=1e-6):
    original = {}
    for row in json.loads(path.read_text()):
        key = row["player"], row["information_state"]
        if key in original:
            raise ValueError("duplicate source policy row")
        original[key] = {entry["action"]: entry["probability"] for entry in row["actions"]}
    if set(rows) != set(original):
        raise ValueError("restored source information states differ from export")
    for key, actions in rows.items():
        if set(actions) != set(original[key]) or any(
                abs(probability - original[key][action]) > tolerance for action, probability in actions.items()):
            raise ValueError("restored source policy differs from export")


@contextmanager
def measure_forward(algorithm, networks):
    """Measure CPU network calls separately from tree traversal and export."""
    modules = networks if algorithm == "nfsp" else [net for player in networks for net in player]
    stats = {"seconds": 0.0, "calls": 0}
    starts = {}

    def before(module, inputs):
        starts[id(module)] = time.perf_counter()

    def after(module, inputs, output):
        stats["seconds"] += time.perf_counter() - starts.pop(id(module))
        stats["calls"] += 1

    handles = [handle for net in modules for handle in
               (net.register_forward_pre_hook(before), net.register_forward_hook(after))]
    try:
        yield stats
    finally:
        for handle in handles:
            handle.remove()


def evaluate(artifact, source_path, targets, output, max_nodes):
    report = json.loads((artifact / "report.json").read_text())
    source = json.loads(source_path.read_text())
    if not report.get("fixture") or report["fixture"].get("fixture_sha256") != digest(source_path):
        raise ValueError("training fixture hash differs from the checkpoint report")
    source_game, _ = load_sequence_form_game(fixture_path=source_path)
    started = time.perf_counter()
    networks, checkpoints = load_networks(artifact, report, source_game)
    load_seconds = time.perf_counter() - started

    def freeze(game):
        if (game.information_state_tensor_size() != source_game.information_state_tensor_size()
                or game.num_distinct_actions() != source_game.num_distinct_actions()):
            raise ValueError("target observation or action dimensions differ")
        if report["algorithm"] == "nfsp":
            return freeze_nfsp(game, networks, max_nodes)
        return freeze_average(game, networks, max_nodes)

    source_rows, _ = freeze(source_game)
    check_source_export(source_rows, artifact / "policy.json")
    if output.exists() and any(output.iterdir()):
        raise ValueError("output directory must be empty")
    output.mkdir(parents=True, exist_ok=True)
    results = []
    seen = set()
    for index, target_path in enumerate(targets):
        target = json.loads(target_path.read_text())
        split = fixture_split(source, target)
        target_game, fixture = load_sequence_form_game(fixture_path=target_path)
        if fixture["fixture_id"] in seen:
            raise ValueError("duplicate target fixture id")
        seen.add(fixture["fixture_id"])
        started = time.perf_counter()
        with measure_forward(report["algorithm"], networks) as forward:
            rows, nodes = freeze(target_game)
        export_seconds = time.perf_counter() - started
        started = time.perf_counter()
        value = exact_exploitability(target_game, FrozenPolicy(target_game, rows))
        br_seconds = time.perf_counter() - started
        exported = [{"player": p, "information_state": info, "actions": [
            {"action": a, "probability": v} for a, v in rows[p, info].items()]}
                    for p, info in sorted(rows)]
        directory = output / f"target-{index}"
        directory.mkdir(exist_ok=True)
        (directory / "policy.json").write_text(json.dumps(exported, indent=2) + "\n")
        result = {"algorithm": report["algorithm"], "game": target_game.get_type().short_name,
                  "fixture": fixture, "split": split, "exploitability": value, "nodes": nodes,
                  "policy_export_seconds": export_seconds, "network_forward_seconds": forward["seconds"],
                  "network_forward_calls": forward["calls"], "exact_br_seconds": br_seconds,
                  "policy_sha256": digest(directory / "policy.json")}
        (directory / "report.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        results.append(result)
    summary = {"source_fixture_sha256": digest(source_path), "source_report_sha256": digest(artifact / "report.json"),
               "source_export_verified": True, "algorithm": report["algorithm"], "config": report["config"],
               "checkpoints": checkpoints, "load_seconds": load_seconds, "targets": results,
               "training_seconds": report.get("training_seconds"), "device": "cpu",
               "source_costs": {key: report[key] for key in (
                   "checkpoint_bytes", "peak_rss_native", "peak_rss_unit", "reservoir_samples",
                   "replay_samples", "advantage_samples", "torch_version") if key in report},
               "torch_version": torch.__version__,
               "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
               "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
               "uncertainty": "One frozen checkpoint per run; repeat training seeds to estimate variability.",
               "scope": "Exact best responses on each finite fixture only."}
    (output / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--source-fixture", type=Path, required=True)
    parser.add_argument("--target-fixture", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-nodes", type=int, default=200000)
    args = parser.parse_args()
    if args.max_nodes < 1:
        parser.error("--max-nodes must be positive")
    torch.set_num_threads(1)
    summary = evaluate(args.artifact, args.source_fixture, args.target_fixture, args.output, args.max_nodes)
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
