#!/usr/bin/env python3
"""Evaluate frozen discounted neural CFR policies on held-out weighted games."""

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

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.chance_cache import CachedChanceGame, exact_exploitability
from research.discounted_deep_cfr.reproduce import FrozenPolicy, mlp
from research.discounted_deep_cfr.traversal import index_histories
from research.sequence_form.fixture import load_sequence_form_game


def sha256(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def split(source, target):
    if source["parameters"] != target["parameters"]:
        raise ValueError("source and target betting parameters differ")
    for key in ("open_spiel_name", "variant", "players", "dynamics", "utility"):
        if source["game"].get(key) != target["game"].get(key):
            raise ValueError(f"source and target differ in {key}")
    if {c.upper() for c in source["game"]["board_cards"]} == {c.upper() for c in target["game"]["board_cards"]}:
        raise ValueError("held-out board must differ from the training board")

    def hands(manifest):
        return {tuple(sorted(c.upper() for c in hand["cards"]))
                for player in manifest["weighted_ranges"] for hand in player}

    overlap = len(hands(source) & hands(target))
    return {"board_held_out": True, "shared_private_hands": overlap, "all_private_hands_held_out": overlap == 0}


def freeze(game, networks, max_nodes):
    started = time.perf_counter()
    _, states = index_histories(CachedChanceGame(game), max_nodes)
    rows = {}
    forward_seconds = 0.0
    with torch.no_grad():
        for state in states:
            player = state.current_player()
            key = player, state.information_state_string(player)
            if key in rows:
                continue
            legal = state.legal_actions(player)
            tensor = torch.tensor([state.information_state_tensor(player)], dtype=torch.float32)
            forward_started = time.perf_counter()
            logits = networks[player](tensor)[0, legal]
            forward_seconds += time.perf_counter() - forward_started
            if not torch.isfinite(logits).all():
                raise ValueError("non-finite policy logits")
            rows[key] = dict(zip(legal, torch.softmax(logits, dim=0).tolist()))
    return rows, {"policy_export_seconds": time.perf_counter() - started,
                  "network_forward_seconds": forward_seconds, "information_states": len(rows)}


def check_export(rows, path):
    original = {}
    for row in json.loads(path.read_text()):
        key = row["player"], row["information_state"]
        if key in original:
            raise ValueError("duplicate source policy row")
        original[key] = {a["action"]: a["probability"] for a in row["actions"]}
    if set(rows) != set(original):
        raise ValueError("restored source information states differ from export")
    for key, actions in rows.items():
        if set(actions) != set(original[key]) or any(
                not math.isfinite(original[key][action]) or abs(p - original[key][action]) > 1e-6
                for action, p in actions.items()):
            raise ValueError("restored source policy differs from export")


def moments(values):
    return {"mean": statistics.mean(values), "sample_stddev": statistics.stdev(values),
            "min": min(values), "max": max(values)}


def evaluate(artifacts, source_path, target_paths, output, max_nodes):
    if len(artifacts) < 2:
        raise ValueError("at least two training seeds are required")
    if output.exists() and any(output.iterdir()):
        raise ValueError("output directory must be empty")
    source = json.loads(source_path.read_text())
    source_game, source_fixture = load_sequence_form_game(fixture_path=source_path)
    targets = []
    for path in target_paths:
        description = split(source, json.loads(path.read_text()))
        game, fixture = load_sequence_form_game(fixture_path=path)
        if (game.information_state_tensor_size() != source_game.information_state_tensor_size()
                or game.num_distinct_actions() != source_game.num_distinct_actions()):
            raise ValueError("target observation or action dimensions differ")
        if any(fixture["fixture_id"] == previous[1]["fixture_id"] for previous in targets):
            raise ValueError("duplicate target fixture id")
        targets.append((game, fixture, description))
    runs, seeds, signature = [], set(), None
    for artifact in artifacts:
        report = json.loads((artifact / "report.json").read_text())
        config = report["config"]
        seed = config["seed"]
        identity = (report["algorithm"], {k: v for k, v in config.items() if k != "seed"})
        if (report["algorithm"] not in ("deep_dcfr_plus", "deep_pdcfr_plus")
                or not report.get("fixture") or report["fixture"].get("fixture_sha256") != source_fixture["fixture_sha256"]):
            raise ValueError("checkpoint algorithm or source fixture differs")
        if seed in seeds or (signature is not None and signature != identity):
            raise ValueError("runs must have distinct seeds and identical configurations")
        seeds.add(seed)
        signature = identity
        checkpoint = artifact / "models.pt"
        started = time.perf_counter()
        saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
        if len(saved["average"]) != 2:
            raise ValueError("checkpoint must contain two average networks")
        networks = [mlp(source_game.information_state_tensor_size(), config["hidden_size"],
                        source_game.num_distinct_actions()) for _ in range(2)]
        for network, state in zip(networks, saved["average"]):
            network.load_state_dict(state)
            network.eval()
        load_seconds = time.perf_counter() - started
        source_rows, _ = freeze(source_game, networks, max_nodes)
        check_export(source_rows, artifact / "policy.json")
        run = {"seed": seed, "checkpoint_sha256": sha256(checkpoint), "checkpoint_bytes": checkpoint.stat().st_size,
               "source_report_sha256": sha256(artifact / "report.json"), "source_export_verified": True,
               "load_seconds": load_seconds, "source_costs": {k: report[k] for k in (
                   "training_seconds", "average_and_export_seconds", "peak_rss_native", "peak_rss_unit",
                   "strategy_samples_seen", "strategy_samples_retained", "value_samples_retained")}, "targets": []}
        for index, (game, fixture, description) in enumerate(targets):
            rows, cost = freeze(game, networks, max_nodes)
            started = time.perf_counter()
            value = exact_exploitability(game, FrozenPolicy(game, rows))
            br_seconds = time.perf_counter() - started
            directory = output / f"target-{index}" / f"seed-{seed}"
            directory.mkdir(parents=True, exist_ok=True)
            exported = [{"player": p, "information_state": info, "actions": [
                {"action": a, "probability": v} for a, v in rows[p, info].items()]} for p, info in sorted(rows)]
            (directory / "policy.json").write_text(json.dumps(exported, indent=2) + "\n")
            result = {"algorithm": report["algorithm"], "game": game.get_type().short_name, "fixture": fixture,
                      "split": description, "seed": seed, "exploitability": value, "exact_br_seconds": br_seconds,
                      "policy_sha256": sha256(directory / "policy.json"),
                      "normalized_exploitability": value / report["utility_scale"], **cost}
            (directory / "report.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
            run["targets"].append(result)
        runs.append(run)
    aggregates = []
    for index, (_, fixture, description) in enumerate(targets):
        aggregates.append({"fixture": fixture, "split": description, "metrics": {
            key: moments([run["targets"][index][key] for run in runs]) for key in (
                "exploitability", "normalized_exploitability", "policy_export_seconds",
                "network_forward_seconds", "exact_br_seconds")}})
    summary = {"algorithm": signature[0], "config": signature[1], "source_fixture": source_fixture,
               "runs": runs, "targets": aggregates, "device": "cpu",
               "environment": {"python": platform.python_version(), "platform": platform.platform(),
                               "torch": str(torch.__version__)},
               "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
               "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
               "uncertainty": "Sample standard deviation across training seeds on fixed synthetic fixtures."}
    (output / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, action="append", required=True)
    parser.add_argument("--source-fixture", type=Path, required=True)
    parser.add_argument("--target-fixture", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-nodes", type=int, default=200000)
    args = parser.parse_args()
    if args.max_nodes < 1:
        parser.error("--max-nodes must be positive")
    torch.set_num_threads(1)
    summary = evaluate(args.artifact, args.source_fixture, args.target_fixture, args.output, args.max_nodes)
    print(json.dumps({"algorithm": summary["algorithm"], "targets": summary["targets"]}, sort_keys=True))


if __name__ == "__main__":
    main()
