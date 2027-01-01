#!/usr/bin/env python3
"""Measure first observed certified targets on the bounded PLO4 river fixture."""

import argparse
import copy
import hashlib
import json
import math
import platform
import random
import resource
import statistics
import subprocess  # nosec B404  # nosemgrep
import sys
import time
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.discounted_deep_cfr.reproduce import freeze_average, run
from research.sequence_form.plo_neural_game import PloNeuralGame
from research.strategy_interop.verify_neural_policies import verify
from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture


def first_targets(checkpoints, targets):
    results = {}
    for target in targets:
        hit = next((point for point in checkpoints if point["pot_normalized_exploitability"] <= target), None)
        results[str(target)] = {
            "status": "reached" if hit else "censored",
            "first_observed_iteration": hit["iteration"] if hit else None,
            "solve_seconds": hit["solve_seconds"] if hit else None,
            "elapsed_seconds": hit["elapsed_seconds"] if hit else None,
            "last_observed_iteration": checkpoints[-1]["iteration"],
        }
    return results


def worker(args):
    started = time.perf_counter()
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)
    fixture = load_weighted_plo_fixture(args.fixture)
    if fixture["hole_card_count"] != 4:
        raise ValueError("the time-to-target pilot requires PLO4")
    scenario = next(s for s in fixture["scenarios"] if s["street"] == "river")
    game = PloNeuralGame(WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"]))
    args.max_nodes = 200000
    args.alpha = 2.0
    args.gamma = 2.0
    args.epsilon = 0.2
    args.hidden_size = 32
    args.learning_rate = 0.001
    args.capacity = 10000
    args.batch_size = 8
    args.train_steps = 3
    args.value_steps = 3
    args.average_steps = 30
    args.variance_check = False
    args.checkpoint_iterations = sorted(set(args.checkpoints + [args.iterations]))
    setup_seconds = time.perf_counter() - started
    points = []
    args.output.mkdir(parents=True, exist_ok=True)

    def checkpoint(iteration, training_seconds, run_setup_seconds, states, average, buffer, config, profile):
        # Checkpoint evaluation must not change training weights or its random stream.
        networks = copy.deepcopy(average)
        optimizers = [torch.optim.Adam(net.parameters(), lr=config.learning_rate) for net in networks]
        rng = np.random.default_rng(np.random.SeedSequence([config.seed, iteration, 284]))
        rows, timings = freeze_average(states, networks, optimizers, buffer, config, rng, iteration)
        exported = [{"player": p, "information_state": info,
                     "actions": [{"action": a, "probability": v} for a, v in rows[p, info].items()]}
                    for p, info in sorted(rows)]
        raw = (json.dumps(exported, sort_keys=True, indent=2) + "\n").encode()
        policy_path = args.output / f"policy-{iteration}.json"
        policy_path.write_bytes(raw)
        certification_started = time.perf_counter()
        result = verify(game, exported, args.max_nodes, 10000000)
        certification_seconds = time.perf_counter() - certification_started
        # The bounded game uses half-pot units for showdown (+/-1 at check).
        # Its initial pot is 2 units, with a single bet of 1 unit.
        quality = result["sequence_form_exploitability"]
        points.append({"iteration": iteration, "exploitability": quality,
                       "pot_normalized_exploitability": quality / 2.0,
                       "training_seconds": training_seconds,
                       "training_profile": profile,
                       "sampled_terminal_evaluations": iteration * args.traversals * 2,
                       "solve_seconds": setup_seconds + run_setup_seconds + training_seconds + timings["average_training_seconds"],
                       "game_setup_seconds": setup_seconds + run_setup_seconds,
                       "certification_seconds": certification_seconds, **timings,
                       "elapsed_seconds": time.perf_counter() - started,
                       "policy_sha256": hashlib.sha256(raw).hexdigest(),
                       "independent_check": result,
                       "strategy_samples_seen": buffer.seen,
                       "strategy_samples_retained": len(buffer.samples)})

    training, _, _ = run(game, args, checkpoint)
    report = {"schema": "neural-plo4-time-to-target/v1", "fixture_id": fixture["fixture_id"],
              "fixture_sha256": fixture["fixture_sha256"], "street": "river", "initial_pot_units": 2.0,
              "bet_units": 1.0, "scope": "bounded synthetic one-street PLO4; not the native #284 spot corpus",
              "variant": args.variant, "baseline": args.baseline, "seed": args.seed,
              "device": "cpu", "torch": str(torch.__version__), "platform": platform.platform(),
              "environment": {"machine": platform.machine(), "processor": platform.processor(),
                              "python": platform.python_version(), "numpy": np.__version__,
                              "torch_threads": torch.get_num_threads(), "precision": "float32"},
              "config": {k: getattr(args, k) for k in (
                  "iterations", "traversals", "checkpoint_iterations", "targets", "alpha", "gamma",
                  "epsilon", "hidden_size", "learning_rate", "capacity", "batch_size",
                  "train_steps", "value_steps", "average_steps")}, "fixture_setup_seconds": setup_seconds,
              "training": training, "checkpoints": points, "targets": first_targets(points, args.targets),
              "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB"}
    (args.output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--traversals", type=int, default=40)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--targets", type=float, nargs="+", default=[0.001, 0.0005, 0.0001])
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--variant", choices=("discounted", "predictive"), default="discounted")
    parser.add_argument("--baseline", choices=("learned", "zero"), default="learned")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if (args.iterations < 1 or args.traversals < 1 or not args.checkpoints or
            any(i < 1 or i > args.iterations for i in args.checkpoints) or
            any(not math.isfinite(t) or t <= 0 for t in args.targets) or
            len(set(args.targets)) != len(args.targets) or len(set(args.seeds)) != len(args.seeds) or
            any(s < 0 for s in args.seeds) or args.seed < 0):
        parser.error("invalid budgets, checkpoints, targets or seeds")
    if args.worker:
        worker(args)
        return
    args.output.mkdir(parents=True, exist_ok=True)
    reports = []
    for variant in ("discounted", "predictive"):
        for baseline in ("learned", "zero"):
            for seed in args.seeds:
                folder = args.output / f"{variant}-{baseline}-{seed}"
                command = [sys.executable, str(Path(__file__).resolve()), "--worker",
                           "--fixture", str(args.fixture.resolve()), "--output", str(folder.resolve()),
                           "--variant", variant, "--baseline", baseline, "--seed", str(seed),
                           "--iterations", str(args.iterations), "--traversals", str(args.traversals),
                           "--checkpoints", *map(str, args.checkpoints), "--targets", *map(str, args.targets)]
                process_started = time.perf_counter()
                subprocess.run(command, check=True)  # nosec B603  # nosemgrep
                report = json.loads((folder / "report.json").read_text())
                report["process_wall_seconds"] = time.perf_counter() - process_started
                reports.append(report)
    groups = []
    for variant in ("discounted", "predictive"):
        for baseline in ("learned", "zero"):
            selected = [r for r in reports if (r["variant"], r["baseline"]) == (variant, baseline)]
            for target in args.targets:
                hits = [r["targets"][str(target)] for r in selected if r["targets"][str(target)]["status"] == "reached"]
                times = [hit["elapsed_seconds"] for hit in hits]
                groups.append({"variant": variant, "baseline": baseline, "target": target,
                               "reached": len(hits), "censored": len(selected) - len(hits),
                               "median_elapsed_seconds_reached_only": statistics.median(times) if times else None,
                               "min_elapsed_seconds_reached_only": min(times) if times else None,
                               "max_elapsed_seconds_reached_only": max(times) if times else None,
                               "median_solve_seconds_reached_only": statistics.median(
                                   hit["solve_seconds"] for hit in hits) if hits else None})
    summary = {"schema": "neural-plo4-time-to-target-campaign/v1", "groups": groups,
               "runs": reports, "target_definition": "first observed exact exploitability / initial pot <= target",
               "elapsed_definition": "worker start through checkpoint, including earlier checkpoint evaluations"}
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
