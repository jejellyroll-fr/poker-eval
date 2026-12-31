#!/usr/bin/env python3
"""Evaluate frozen Deep CFR or discounted policies on held-out PLO4 subgames."""

import argparse
import hashlib
import json
import math
import platform
import resource
import statistics
import sys
import time
from pathlib import Path

import torch
from open_spiel.python.pytorch import deep_cfr

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.chance_cache import CachedChanceGame, exact_exploitability
from research.discounted_deep_cfr.reproduce import mlp
from research.discounted_deep_cfr.traversal import index_histories
from research.sequence_form.plo_neural_game import PloNeuralGame
from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture
from research.strategy_interop.verify_neural_policies import FrozenPolicy, verify


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def split(source, target, street):
    if source["parameters"] != target["parameters"]:
        raise ValueError("source and target parameters differ")
    for key in ("variant", "players", "dynamics", "utility"):
        if source["game"].get(key) != target["game"].get(key):
            raise ValueError(f"source and target differ in {key}")
    a = next((s for s in source["scenarios"] if s["street"] == street), None)
    b = next((s for s in target["scenarios"] if s["street"] == street), None)
    if a is None or b is None:
        raise ValueError("requested street absent from source or target")
    if {c.upper() for c in a["board_cards"]} == {c.upper() for c in b["board_cards"]}:
        raise ValueError("held-out board must differ from the training board")

    def hands(scenario):
        return {tuple(sorted(c.upper() for c in hand["cards"]))
                for player in scenario["weighted_ranges"] for hand in player}

    overlap = len(hands(a) & hands(b))
    return {"board_held_out": True, "shared_private_hands": overlap, "all_private_hands_held_out": overlap == 0}


def game_for(fixture, street):
    if fixture["hole_card_count"] != 4:
        raise ValueError("only PLO4 fixtures are supported")
    scenario = next((s for s in fixture["scenarios"] if s["street"] == street), None)
    if scenario is None:
        raise ValueError("street absent from fixture")
    return PloNeuralGame(WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"]))


def networks_for(artifact, report, game):
    config, algorithm = report["config"], report["algorithm"]
    size, actions = game.information_state_tensor_size(), game.num_distinct_actions()
    hidden = config["hidden_size"]
    if algorithm == "deep_cfr":
        checkpoint = artifact / "policy.pt"
        network = deep_cfr.MLP(size, [hidden, hidden], actions)
        network.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True))
        networks = [network.eval(), network]
    elif algorithm in ("deep_dcfr_plus", "deep_pdcfr_plus"):
        checkpoint = artifact / "models.pt"
        saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
        if len(saved["average"]) != 2:
            raise ValueError("checkpoint must contain two average networks")
        networks = [mlp(size, hidden, actions) for _ in range(2)]
        for network, state in zip(networks, saved["average"]):
            network.load_state_dict(state)
            network.eval()
    else:
        raise ValueError("unsupported checkpoint algorithm")
    return networks, checkpoint


def freeze(game, networks, algorithm, max_nodes):
    started = time.perf_counter()
    _, states = index_histories(CachedChanceGame(game), max_nodes)
    rows, forward = {}, 0.0
    with torch.no_grad():
        for state in states:
            player = state.current_player()
            key = player, state.information_state_string(player)
            if key in rows:
                continue
            legal = state.legal_actions(player)
            tensor = torch.tensor([state.information_state_tensor(player)], dtype=torch.float32)
            before = time.perf_counter()
            logits = networks[player](tensor)[0]
            forward += time.perf_counter() - before
            if algorithm == "deep_cfr":
                probs = torch.softmax(logits, dim=0)[legal]
                probs = probs / probs.sum()
            else:
                probs = torch.softmax(logits[legal], dim=0)
            if not torch.isfinite(probs).all():
                raise ValueError("invalid policy probabilities")
            rows[key] = dict(zip(legal, probs.tolist()))
    return rows, {"network_forward_seconds": forward, "policy_export_seconds": time.perf_counter() - started}


def check_source(rows, path):
    original = {}
    for row in json.loads(path.read_text()):
        key = row["player"], row["information_state"]
        if key in original:
            raise ValueError("duplicate source policy row")
        original[key] = {a["action"]: a["probability"] for a in row["actions"]}
    if set(rows) != set(original):
        raise ValueError("source information states differ")
    for key, actions in rows.items():
        if set(actions) != set(original[key]) or any(
                not math.isfinite(original[key][a]) or abs(p - original[key][a]) > 1e-6
                for a, p in actions.items()):
            raise ValueError("restored source policy differs")


def evaluate(artifacts, source_path, target_paths, street, output, max_nodes):
    if len(artifacts) < 2 or not target_paths:
        raise ValueError("at least two seeds and one target are required")
    if output.exists() and any(output.iterdir()):
        raise ValueError("output directory must be empty")
    source_raw = json.loads(source_path.read_text())
    source = load_weighted_plo_fixture(source_path)
    source_game = game_for(source, street)
    targets = []
    for path in target_paths:
        description = split(source_raw, json.loads(path.read_text()), street)
        fixture = load_weighted_plo_fixture(path)
        if any(fixture["fixture_id"] == previous[1]["fixture_id"] for previous in targets):
            raise ValueError("duplicate target fixture id")
        targets.append((game_for(fixture, street), fixture, description))
    runs, seeds, signature = [], set(), None
    for artifact in artifacts:
        report = json.loads((artifact / "report.json").read_text())
        config, algorithm = report["config"], report["algorithm"]
        seed = config["seed"]
        identity = algorithm, {k: v for k, v in config.items() if k != "seed"}
        if (report["street"] != street or report["fixture"]["fixture_sha256"] != source["fixture_sha256"]
                or seed in seeds or (signature is not None and signature != identity)):
            raise ValueError("artifacts must match the source, street and budget with distinct seeds")
        seeds.add(seed)
        signature = identity
        started = time.perf_counter()
        networks, checkpoint = networks_for(artifact, report, source_game)
        load_seconds = time.perf_counter() - started
        rows, _ = freeze(source_game, networks, algorithm, max_nodes)
        check_source(rows, artifact / "policy.json")
        run = {"seed": seed, "checkpoint_sha256": digest(checkpoint), "checkpoint_bytes": checkpoint.stat().st_size,
               "source_report_sha256": digest(artifact / "report.json"), "source_export_verified": True,
               "load_seconds": load_seconds, "source_training_seconds": report["training_seconds"],
               "source_costs": {k: report[k] for k in ("peak_rss_native", "peak_rss_unit", "strategy_buffer_samples",
                   "advantage_buffer_samples", "strategy_samples_seen", "strategy_samples_retained",
                   "value_samples_retained") if k in report},
               "source_average_training_seconds": report.get("average_training_seconds"), "targets": []}
        for index, (game, fixture, description) in enumerate(targets):
            rows, cost = freeze(game, networks, algorithm, max_nodes)
            started = time.perf_counter()
            value = exact_exploitability(game, FrozenPolicy(game, rows))
            br_seconds = time.perf_counter() - started
            exported = [{"player": p, "information_state": info, "actions": [
                {"action": a, "probability": v} for a, v in rows[p, info].items()]} for p, info in sorted(rows)]
            check = verify(game, exported, max_nodes)
            directory = output / f"target-{index}" / f"seed-{seed}"
            directory.mkdir(parents=True, exist_ok=True)
            policy_path = directory / "policy.json"
            policy_path.write_text(json.dumps(exported, indent=2) + "\n")
            result = {"algorithm": algorithm, "game": game.get_type().short_name, "fixture": {
                      k: fixture[k] for k in ("fixture_id", "fixture_sha256", "manifest")}, "split": description,
                      "seed": seed, "exploitability": value, "exact_br_seconds": br_seconds,
                      "normalized_exploitability": value / max(abs(game.min_utility()), abs(game.max_utility())),
                      "sequence_form_check": check, "policy_sha256": digest(policy_path), **cost}
            (directory / "report.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
            run["targets"].append(result)
        runs.append(run)
    aggregates = []
    for index, (_, fixture, description) in enumerate(targets):
        values = [run["targets"][index]["normalized_exploitability"] for run in runs]
        aggregates.append({"fixture_id": fixture["fixture_id"], "fixture_sha256": fixture["fixture_sha256"],
                           "split": description, "mean_normalized_exploitability": statistics.mean(values),
                           "sample_stddev": statistics.stdev(values)})
    summary = {"algorithm": signature[0], "config": signature[1], "street": street,
               "source_fixture_sha256": source["fixture_sha256"], "runs": runs, "targets": aggregates,
               "environment": {"python": platform.python_version(), "platform": platform.platform(),
                               "torch": str(torch.__version__)},
               "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
               "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
               "uncertainty": "Sample standard deviation over training seeds on fixed synthetic subgames."}
    (output / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, action="append", required=True)
    parser.add_argument("--source-fixture", type=Path, required=True)
    parser.add_argument("--target-fixture", type=Path, action="append", required=True)
    parser.add_argument("--street", choices=("turn", "river"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-nodes", type=int, default=200000)
    args = parser.parse_args()
    if args.max_nodes < 1:
        parser.error("--max-nodes must be positive")
    torch.set_num_threads(1)
    result = evaluate(args.artifact, args.source_fixture, args.target_fixture, args.street, args.output, args.max_nodes)
    print(json.dumps({"algorithm": result["algorithm"], "targets": result["targets"]}, sort_keys=True))


if __name__ == "__main__":
    main()
