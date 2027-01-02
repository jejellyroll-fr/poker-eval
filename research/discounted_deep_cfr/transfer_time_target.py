"""Measure certified time to target for frozen PLO4 transfer policies."""
import argparse
import copy
import gzip
import json
import math
import random
import resource
import statistics
import subprocess  # nosec B404
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.discounted_deep_cfr.reproduce import freeze_average, run
from research.discounted_deep_cfr.transfer_plo4 import (
    digest, export_policy, load_manifest, make_game, network_digest,
)
from research.strategy_interop.verify_neural_policies import verify


def target_summary(points, thresholds):
    return {
        name: {
            str(t): next(
                ({"status": "reached", "iteration": p["iteration"],
                  "solve_seconds": p["solve_seconds"],
                  "certified_seconds": p["splits"][name]["certified_seconds"]}
                 for p in points if p["splits"][name]["pot_fraction"] <= t),
                {"status": "censored", "iteration": None, "solve_seconds": None,
                 "certified_seconds": None})
            for t in thresholds
        } for name in points[0]["splits"]
    }


def audit_run(report, manifest, fixture_hash):
    """Recompute every archived policy certificate and target crossing."""
    if report["schema"] != "plo4-transfer-time-target/v1" or report["fixture_sha256"] != fixture_hash:
        raise ValueError("unexpected report or fixture identity")
    if report["training_split"] != manifest["training"]:
        raise ValueError("training split differs")
    points = report["checkpoints"]
    expected = report["config"]["checkpoint_iterations"]
    if not points or [p["iteration"] for p in points] != expected:
        raise ValueError("checkpoint coverage differs")
    names = {s["name"] for s in manifest["evaluation"]}
    games = {s["name"]: make_game(manifest, s) for s in manifest["evaluation"]}
    for point in points:
        if set(point["splits"]) != names:
            raise ValueError("split coverage differs")
        for name, row in point["splits"].items():
            if digest(row["policy"]) != row["policy_sha256"]:
                raise ValueError("policy hash differs")
            certificate = verify(games[name], row["policy"])
            for key in ("sequence_form_exploitability", "openspiel_exploitability", "profile_value_player_0"):
                if not math.isclose(certificate[key], row["certificate"][key], rel_tol=0, abs_tol=1e-8):
                    raise ValueError("independent certificate differs")
            if not math.isclose(row["pot_fraction"], certificate["sequence_form_exploitability"] / 2,
                                rel_tol=0, abs_tol=1e-8):
                raise ValueError("pot fraction differs")
    if report["targets"] != target_summary(points, report["thresholds"]):
        raise ValueError("target summary differs")


def summarize(reports):
    """Summarize observed crossings without treating censored runs as hits."""
    groups = {}
    for report in reports:
        cfg = report["config"]
        group = groups.setdefault((cfg["variant"], cfg["baseline"]), [])
        group.append(report)
    result = []
    for (variant, baseline), group in sorted(groups.items()):
        splits = {}
        for name, thresholds in group[0]["targets"].items():
            splits[name] = {}
            for threshold in thresholds:
                hits = [r["targets"][name][threshold] for r in group
                        if r["targets"][name][threshold]["status"] == "reached"]
                splits[name][threshold] = {
                    "reached": len(hits), "censored": len(group) - len(hits),
                    "median_certified_seconds_on_hits": statistics.median(
                        h["certified_seconds"] for h in hits) if hits else None,
                }
        result.append({"variant": variant, "baseline": baseline,
                       "seeds": sorted(r["config"]["seed"] for r in group), "splits": splits})
    return {"schema": "plo4-transfer-target-summary/v1", "groups": result}


def worker(args):
    started = time.perf_counter()
    manifest, fixture_hash = load_manifest(args.fixture)
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)
    source = make_game(manifest, manifest["training"])
    config = SimpleNamespace(
        variant=args.variant, baseline=args.baseline, seed=args.seed,
        iterations=args.iterations, traversals=args.traversals, alpha=2.0,
        gamma=2.0, epsilon=0.2, hidden_size=32, learning_rate=0.001,
        capacity=10000, batch_size=8, train_steps=3, value_steps=3,
        average_steps=30, max_nodes=200000, variance_check=False,
        checkpoint_iterations=sorted(set(args.checkpoints + [args.iterations])),
    )
    setup = time.perf_counter() - started
    points = []

    def checkpoint(iteration, training, run_setup, states, average, buffer, cfg, profile):
        # Checkpoint fitting uses copies and a separate random stream.
        with torch.random.fork_rng(devices=[]):
            nets = copy.deepcopy(average)
            opts = [torch.optim.Adam(n.parameters(), lr=cfg.learning_rate) for n in nets]
            _, timing = freeze_average(states, nets, opts, buffer, cfg,
                                       np.random.default_rng(np.random.SeedSequence([args.seed, iteration, 284])),
                                       iteration)
            frozen_hash = network_digest(nets)
            solve = setup + run_setup + training + timing["average_training_seconds"]
            splits = {}
            for spec in manifest["evaluation"]:
                tick = time.perf_counter()
                game = make_game(manifest, spec)
                game_setup = time.perf_counter() - tick
                tick = time.perf_counter()
                policy = export_policy(game, nets)
                inference = time.perf_counter() - tick
                tick = time.perf_counter()
                certificate = verify(game, policy)
                verification = time.perf_counter() - tick
                splits[spec["name"]] = {
                    "policy": policy, "policy_sha256": digest(policy),
                    "certificate": certificate,
                    "pot_fraction": certificate["sequence_form_exploitability"] / 2,
                    "game_setup_seconds": game_setup,
                    "inference_seconds": inference, "verification_seconds": verification,
                    "certified_seconds": solve + game_setup + inference + verification,
                }
            if network_digest(nets) != frozen_hash:
                raise ValueError("evaluation mutated frozen networks")
            points.append({"iteration": iteration, "network_sha256": frozen_hash,
                           "training_seconds": training, "solve_seconds": solve,
                           "average_fit_seconds": timing["average_training_seconds"],
                           "training_profile": profile, "splits": splits})

    training, _, _ = run(source, config, checkpoint)
    result = {"schema": "plo4-transfer-time-target/v1", "fixture_sha256": fixture_hash,
              "training_split": manifest["training"], "config": vars(config),
              "thresholds": args.targets, "checkpoints": points,
              "targets": target_summary(points, args.targets), "training": training,
              "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
              "torch": str(torch.__version__), "device": "cpu",
              "timing_scope": "solve includes training and checkpoint average fit; certified adds split setup, inference and independent verification; excludes earlier checkpoint overhead"}
    with gzip.open(args.output, "xt", encoding="utf-8") as f:
        json.dump(result, f, sort_keys=True, allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--traversals", type=int, default=40)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--targets", type=float, nargs="+", default=[0.1, 0.05, 0.01])
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--audit", action="store_true", help="recompute archived certificates in the output directory")
    parser.add_argument("--variant", choices=["discounted", "predictive"], default="discounted")
    parser.add_argument("--baseline", choices=["learned", "zero"], default="learned")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if (args.iterations < 1 or args.traversals < 1 or
            any(i < 1 or i > args.iterations for i in args.checkpoints) or
            any(not math.isfinite(t) or t <= 0 for t in args.targets) or
            len(set(args.targets)) != len(args.targets) or
            len(set(args.seeds)) != len(args.seeds) or
            any(s < 0 for s in args.seeds) or args.seed < 0):
        parser.error("invalid budgets, checkpoints, targets or seeds")
    if args.worker:
        worker(args)
        return
    manifest, fixture_hash = load_manifest(args.fixture)
    if args.audit:
        reports = []
        for variant in ("discounted", "predictive"):
            for baseline in ("learned", "zero"):
                for seed in args.seeds:
                    with gzip.open(args.output / f"{variant}-{baseline}-{seed}.json.gz", "rt") as f:
                        report = json.load(f)
                    cfg = report["config"]
                    if (cfg["variant"], cfg["baseline"], cfg["seed"]) != (variant, baseline, seed):
                        raise ValueError("run identity differs")
                    audit_run(report, manifest, fixture_hash)
                    reports.append(report)
        if json.loads((args.output / "summary.json").read_text()) != summarize(reports):
            raise ValueError("campaign summary differs")
        return
    args.output.mkdir(parents=True, exist_ok=False)
    reports = []
    for variant in ("discounted", "predictive"):
        for baseline in ("learned", "zero"):
            for seed in args.seeds:
                command = [sys.executable, str(Path(__file__).resolve()), "--worker",
                           "--fixture", str(args.fixture.resolve()), "--output",
                           str((args.output / f"{variant}-{baseline}-{seed}.json.gz").resolve()),
                           "--variant", variant, "--baseline", baseline, "--seed", str(seed),
                           "--iterations", str(args.iterations), "--traversals", str(args.traversals),
                           "--checkpoints", *map(str, args.checkpoints), "--targets", *map(str, args.targets)]
                # The executable is the current Python interpreter and arguments are separate.
                subprocess.run(command, check=True)  # nosec B603  # nosemgrep
                with gzip.open(args.output / f"{variant}-{baseline}-{seed}.json.gz", "rt") as f:
                    reports.append(json.load(f))
    (args.output / "summary.json").write_text(json.dumps(summarize(reports), indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
