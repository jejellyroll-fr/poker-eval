#!/usr/bin/env python3
"""Train on one PLO4 river fixture and evaluate frozen policies on held-out inputs."""

import argparse
import hashlib
import json
import math
import platform
import random
import resource
import statistics
import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.chance_cache import CachedChanceGame
from research.discounted_deep_cfr.reproduce import mlp, run
from research.discounted_deep_cfr.traversal import index_histories
from research.sequence_form.plo_neural_game import PloNeuralGame
from research.strategy_interop.verify_neural_policies import verify
from plo_game import WeightedPloSubgame
from plo_reference import enumerate_weighted_plo_showdowns


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def format_snapshot(value, depth=0):
    """Keep each policy information-state row on one line in the archive."""
    pad = "  " * depth
    child_pad = pad + "  "
    if isinstance(value, dict):
        entries = []
        for key in sorted(value):
            item = value[key]
            if key == "policy":
                rows = [json.dumps(row, sort_keys=True, allow_nan=False) for row in item]
                rendered = "[\n" + ",\n".join(child_pad + "  " + row for row in rows) + "\n" + child_pad + "]"
            else:
                rendered = format_snapshot(item, depth + 1)
            entries.append(child_pad + json.dumps(key) + ": " + rendered)
        return "{\n" + ",\n".join(entries) + "\n" + pad + "}"
    if isinstance(value, list):
        return "[\n" + ",\n".join(child_pad + format_snapshot(item, depth + 1) for item in value) + "\n" + pad + "]"
    return json.dumps(value, allow_nan=False)


def load_manifest(path):
    raw = path.read_bytes()
    manifest = json.loads(raw)
    if manifest["schema"] != "plo4-transfer-fixture/v1":
        raise ValueError("unexpected fixture schema")
    training = manifest["training"]
    evaluations = manifest["evaluation"]
    if len({s["name"] for s in evaluations}) != len(evaluations):
        raise ValueError("duplicate evaluation name")
    for spec in [training, *evaluations]:
        if spec["board"] not in manifest["boards"] or spec["ranges"] not in manifest["range_sets"]:
            raise ValueError("unknown board or range set")
    source_board = set(manifest["boards"][training["board"]])
    source_hands = {frozenset(h["cards"]) for r in manifest["range_sets"][training["ranges"]] for h in r}
    for spec in evaluations:
        board = set(manifest["boards"][spec["board"]])
        hands = {frozenset(h["cards"]) for r in manifest["range_sets"][spec["ranges"]] for h in r}
        if spec["board"] != training["board"] and board == source_board:
            raise ValueError("held-out board duplicates source")
        if spec["ranges"] != training["ranges"] and hands.intersection(source_hands):
            raise ValueError("held-out ranges overlap source hands")
    return manifest, hashlib.sha256(raw).hexdigest()


def make_game(manifest, spec):
    board = manifest["boards"][spec["board"]]
    outcome = enumerate_weighted_plo_showdowns(board, manifest["range_sets"][spec["ranges"]])
    if len(board) != 5 or outcome["hole_card_count"] != 4:
        raise ValueError("transfer pilot requires PLO4 river games")
    return PloNeuralGame(WeightedPloSubgame(board, outcome["outcomes"]))


def network_digest(networks):
    h = hashlib.sha256()
    for network in networks:
        for name, tensor in sorted(network.state_dict().items()):
            h.update(canonical([name, list(tensor.shape), str(tensor.dtype)]))
            h.update(tensor.detach().cpu().contiguous().numpy().tobytes())
    return h.hexdigest()


def export_policy(game, networks):
    _, states = index_histories(CachedChanceGame(game), 200000)
    rows = {}
    with torch.no_grad():
        for state in states:
            player = state.current_player()
            key = player, state.information_state_string(player)
            if key in rows:
                continue
            legal = state.legal_actions(player)
            inputs = torch.tensor([state.information_state_tensor(player)], dtype=torch.float32)
            probs = torch.softmax(networks[player](inputs)[0, legal], dim=0).tolist()
            rows[key] = [{"action": a, "probability": p} for a, p in zip(legal, probs)]
    return [{"player": p, "information_state": info, "actions": rows[p, info]} for p, info in sorted(rows)]


def experiment(manifest, fixture_hash, variant, baseline, seed, iterations=20, traversals=40):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.set_num_threads(1)
    args = SimpleNamespace(variant=variant, baseline=baseline, seed=seed, iterations=iterations,
                           traversals=traversals, alpha=2.0, gamma=2.0, epsilon=0.2,
                           hidden_size=32, learning_rate=0.001, capacity=10000, batch_size=8,
                           train_steps=3, value_steps=3, average_steps=30, max_nodes=200000,
                           variance_check=False)
    source = make_game(manifest, manifest["training"])
    report, source_rows, models = run(source, args)
    networks = [mlp(source.information_state_tensor_size(), args.hidden_size,
                    source.num_distinct_actions()) for _ in range(2)]
    for net, weights in zip(networks, models["average"]):
        net.load_state_dict(weights)
        net.eval()
    frozen_hash = network_digest(networks)
    evaluations = []
    for spec in manifest["evaluation"]:
        game = make_game(manifest, spec)
        started = time.perf_counter()
        policy = export_policy(game, networks)
        inference_seconds = time.perf_counter() - started
        if spec["board"] == manifest["training"]["board"] and spec["ranges"] == manifest["training"]["ranges"]:
            original = [{"player": p, "information_state": info, "actions": [
                {"action": a, "probability": v} for a, v in source_rows[p, info].items()]}
                for p, info in sorted(source_rows)]
            if policy != original:
                raise ValueError("source policy differs from trained export")
        started = time.perf_counter()
        certificate = verify(game, policy)
        certification_seconds = time.perf_counter() - started
        evaluations.append({"name": spec["name"], "policy_sha256": digest(policy), "policy": policy,
                            "certificate": certificate,
                            "pot_normalized_exploitability": certificate["sequence_form_exploitability"] / 2,
                            "inference_seconds": inference_seconds, "certification_seconds": certification_seconds})
    if network_digest(networks) != frozen_hash:
        raise ValueError("held-out evaluation modified the frozen networks")
    return {"variant": variant, "baseline": baseline, "seed": seed, "config": vars(args),
            "fixture_sha256": fixture_hash, "training_split": manifest["training"],
            "average_network_sha256": frozen_hash, "training_seconds": report["training_seconds"],
            "average_training_seconds": report["average_training_seconds"],
            "strategy_samples_seen": report["strategy_samples_seen"],
            "strategy_samples_retained": report["strategy_samples_retained"],
            "training_peak_rss_native": report["peak_rss_native"],
            "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "peak_rss_unit": report["peak_rss_unit"],
            "evaluations": evaluations}


def audit(snapshot, manifest, fixture_hash):
    if snapshot.get("schema", "plo4-transfer-campaign/v1") != "plo4-transfer-campaign/v1":
        raise ValueError("unexpected campaign schema")
    if snapshot["fixture_sha256"] != fixture_hash:
        raise ValueError("fixture hash mismatch")
    games = {s["name"]: make_game(manifest, s) for s in manifest["evaluation"]}
    count = 0
    identities = set()
    for run_result in snapshot["runs"]:
        identity = (run_result["variant"], run_result["baseline"], run_result["seed"])
        if identity in identities:
            raise ValueError("duplicate run")
        identities.add(identity)
        if run_result["training_split"] != manifest["training"] or run_result["fixture_sha256"] != fixture_hash:
            raise ValueError("training split mismatch")
        if [e["name"] for e in run_result["evaluations"]] != list(games):
            raise ValueError("evaluation split mismatch")
        for evaluation in run_result["evaluations"]:
            if digest(evaluation["policy"]) != evaluation["policy_sha256"]:
                raise ValueError("policy hash mismatch")
            certificate = verify(games[evaluation["name"]], evaluation["policy"])
            quality = certificate["sequence_form_exploitability"]
            recorded = evaluation["certificate"]["sequence_form_exploitability"]
            normalized = evaluation["pot_normalized_exploitability"]
            if not all(math.isfinite(v) for v in (quality, recorded, normalized)):
                raise ValueError("nonfinite certificate")
            if abs(quality - recorded) > 1e-6:
                raise ValueError("certificate mismatch")
            if abs(quality / 2 - normalized) > 1e-6:
                raise ValueError("normalization mismatch")
            count += 1
    if "groups" in snapshot and snapshot["groups"] != summarize(snapshot["runs"], manifest):
        raise ValueError("summary statistics mismatch")
    return count


def summarize(runs, manifest):
    groups = []
    for variant in ("discounted", "predictive"):
        for baseline in ("learned", "zero"):
            selected = [r for r in runs if (r["variant"], r["baseline"]) == (variant, baseline)]
            for spec in manifest["evaluation"]:
                values = [next(e["pot_normalized_exploitability"] for e in r["evaluations"]
                               if e["name"] == spec["name"]) for r in selected]
                groups.append({"variant": variant, "baseline": baseline, "split": spec["name"],
                               "seeds": [r["seed"] for r in selected],
                               "mean": statistics.mean(values),
                               "sample_stdev": statistics.stdev(values) if len(values) > 1 else None,
                               "min": min(values), "max": max(values)})
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--traversals", type=int, default=40)
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--variant", choices=("discounted", "predictive"), default="discounted")
    parser.add_argument("--baseline", choices=("learned", "zero"), default="learned")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if min(args.iterations, args.traversals) < 1 or any(s < 0 for s in [*args.seeds, args.seed]) or len(set(args.seeds)) != len(args.seeds):
        parser.error("invalid budgets or seeds")
    manifest, fixture_hash = load_manifest(args.fixture)
    if args.audit:
        print(f"Verified {audit(json.loads(args.audit.read_text()), manifest, fixture_hash)} policies")
        return
    if not args.output:
        parser.error("--output is required")
    if args.worker:
        result = experiment(manifest, fixture_hash, args.variant, args.baseline, args.seed,
                            args.iterations, args.traversals)
        args.output.write_bytes(canonical(result) + b"\n")
        return
    runs = []
    with tempfile.TemporaryDirectory() as temp:
        for variant in ("discounted", "predictive"):
            for baseline in ("learned", "zero"):
                for seed in args.seeds:
                    output = Path(temp) / "worker.json"
                    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker",  # nosec B603  # nosemgrep
                                    "--fixture", str(args.fixture.resolve()), "--output", str(output),
                                    "--variant", variant, "--baseline", baseline, "--seed", str(seed),
                                    "--iterations", str(args.iterations), "--traversals", str(args.traversals)],
                                   check=True)  # nosec B603  # nosemgrep
                    runs.append(json.loads(output.read_text()))
    result = {"schema": "plo4-transfer-campaign/v1", "fixture_sha256": fixture_hash,
              "environment": {"platform": platform.platform(), "machine": platform.machine(),
                              "python": platform.python_version(), "torch": str(torch.__version__),
                              "numpy": np.__version__, "precision": "float32", "device": "cpu"},
              "runs": runs, "groups": summarize(runs, manifest)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(format_snapshot(result) + "\n")


if __name__ == "__main__":
    main()
