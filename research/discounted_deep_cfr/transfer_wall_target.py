"""Measure wall time to certified PLO4 transfer checkpoints in isolated workers."""
import argparse
import copy
import gzip
import json
import math
import random
import resource
import subprocess  # nosec B404
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

from research.discounted_deep_cfr.reproduce import freeze_average, run
from research.discounted_deep_cfr.transfer_plo4 import (
    digest, export_policy, load_manifest, make_game, network_digest,
)
from research.strategy_interop.verify_neural_policies import verify


def crossings(points, targets):
    """Return first observed wall-clock crossings, retaining censored targets."""
    return {
        str(target): next(
            ({"status": "reached", "iteration": p["iteration"],
              "wall_seconds": p["wall_seconds"]}
             for p in points if p["pot_fraction"] <= target),
            {"status": "censored", "iteration": None, "wall_seconds": None},
        ) for target in targets
    }


def worker(args):
    manifest, identity = load_manifest(args.fixture)
    spec = next(s for s in manifest["evaluation"] if s["name"] == args.split)
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(1)
    source = make_game(manifest, manifest["training"])
    game = make_game(manifest, spec)
    config = SimpleNamespace(
        variant=args.variant, baseline=args.baseline, seed=args.seed,
        iterations=max(args.checkpoints), traversals=args.traversals, alpha=2.0,
        gamma=2.0, epsilon=0.2, hidden_size=32, learning_rate=0.001,
        capacity=10000, batch_size=8, train_steps=3, value_steps=3,
        average_steps=30, max_nodes=200000, variance_check=False,
        checkpoint_iterations=sorted(args.checkpoints),
    )
    points = []

    def checkpoint(iteration, training, setup, states, average, buffer, cfg, profile):
        with torch.random.fork_rng(devices=[]):
            nets = copy.deepcopy(average)
            opts = [torch.optim.Adam(n.parameters(), lr=cfg.learning_rate) for n in nets]
            _, timing = freeze_average(states, nets, opts, buffer, cfg,
                                       np.random.default_rng(np.random.SeedSequence(
                                           [args.seed, iteration, 284])), iteration)
            frozen = network_digest(nets)
            policy = export_policy(game, nets)
            certificate = verify(game, policy)
            if network_digest(nets) != frozen:
                raise ValueError("evaluation mutated the frozen networks")
            point = {"iteration": iteration, "network_sha256": frozen,
                     "policy": policy, "policy_sha256": digest(policy),
                     "certificate": certificate,
                     "pot_fraction": certificate["sequence_form_exploitability"] / 2,
                     "training_seconds": training, "setup_seconds": setup,
                     "average_fit_seconds": timing["average_training_seconds"],
                     "training_profile": profile}
            point["wall_seconds"] = (time.monotonic_ns() - args.started_ns) / 1e9
            points.append(point)

    training, _, _ = run(source, config, checkpoint)
    report = {"schema": "plo4-transfer-wall-run/v1", "fixture_sha256": identity,
              "split": args.split, "training_split": manifest["training"],
              "config": vars(config), "thresholds": args.targets, "checkpoints": points,
              "targets": crossings(points, args.targets), "training": training,
              "peak_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
              "torch": str(torch.__version__), "device": "cpu"}
    args.output.write_text(json.dumps(report, sort_keys=True, allow_nan=False) + "\n")


def audit(report, manifest, identity):
    if report["schema"] != "plo4-transfer-wall-run/v1" or report["fixture_sha256"] != identity:
        raise ValueError("unexpected report or fixture")
    if report["training_split"] != manifest["training"]:
        raise ValueError("training split differs")
    spec = next(s for s in manifest["evaluation"] if s["name"] == report["split"])
    game = make_game(manifest, spec)
    points = report["checkpoints"]
    if not points or [p["iteration"] for p in points] != report["config"]["checkpoint_iterations"]:
        raise ValueError("checkpoint coverage differs")
    previous = 0
    for point in points:
        wall = point["wall_seconds"]
        if not math.isfinite(wall) or wall <= previous:
            raise ValueError("wall times must increase")
        previous = wall
        if digest(point["policy"]) != point["policy_sha256"]:
            raise ValueError("policy hash differs")
        cert = verify(game, point["policy"])
        for key in ("sequence_form_exploitability", "openspiel_exploitability", "profile_value_player_0"):
            if not math.isclose(cert[key], point["certificate"][key], rel_tol=0, abs_tol=1e-8):
                raise ValueError("certificate differs")
        if not math.isclose(point["pot_fraction"], cert["sequence_form_exploitability"] / 2,
                            rel_tol=0, abs_tol=1e-8):
            raise ValueError("pot fraction differs")
    if crossings(points, report["thresholds"]) != report["targets"]:
        raise ValueError("target summary differs")


def campaign(args):
    manifest, identity = load_manifest(args.fixture)
    if args.audit:
        with gzip.open(args.output, "rt") as source:
            archive = json.load(source)
        if (archive.get("schema") != "plo4-transfer-wall-campaign/v1"
                or archive.get("fixture_sha256") != identity):
            raise ValueError("unexpected campaign or fixture identity")
        expected = {(v, b, seed, s["name"]) for v in ("discounted", "predictive")
                    for b in ("learned", "zero") for seed in args.seeds
                    for s in manifest["evaluation"]}
        actual = set()
        for report in archive["runs"]:
            cfg = report["config"]
            key = cfg["variant"], cfg["baseline"], cfg["seed"], report["split"]
            if key in actual:
                raise ValueError("duplicate run")
            actual.add(key)
            audit(report, manifest, identity)
        if actual != expected:
            raise ValueError("campaign coverage differs")
        return
    reports = []
    with tempfile.TemporaryDirectory() as temp:
        output = Path(temp) / "worker.json"
        for variant in ("discounted", "predictive"):
            for baseline in ("learned", "zero"):
                for seed in args.seeds:
                    for spec in manifest["evaluation"]:
                        command = [sys.executable, "-m", "research.discounted_deep_cfr.transfer_wall_target",
                                   "--worker", "--fixture", str(args.fixture.resolve()),
                                   "--output", str(output), "--split", spec["name"],
                                   "--variant", variant, "--baseline", baseline, "--seed", str(seed),
                                   "--traversals", str(args.traversals), "--checkpoints",
                                   *map(str, args.checkpoints), "--targets", *map(str, args.targets),
                                   "--started-ns", str(time.monotonic_ns())]
                        subprocess.run(command, check=True)  # nosec B603  # nosemgrep
                        report = json.loads(output.read_text())
                        audit(report, manifest, identity)
                        reports.append(report)
                    print(f"Certified {variant}/{baseline}/seed-{seed} "
                          f"({len(reports)} runs)", flush=True)
    archive = {"schema": "plo4-transfer-wall-campaign/v1", "fixture_sha256": identity,
               "timing_scope": "Parent launch through certification, including imports and all "
                               "earlier checkpoints. Each split has its own training process.",
               "runs": reports}
    with gzip.open(args.output, "xt", encoding="utf-8") as output:
        json.dump(archive, output, sort_keys=True, allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--targets", type=float, nargs="+", default=[0.1, 0.05, 0.01])
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--traversals", type=int, default=40)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--split", help=argparse.SUPPRESS)
    parser.add_argument("--started-ns", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--variant", choices=("discounted", "predictive"), default="discounted")
    parser.add_argument("--baseline", choices=("learned", "zero"), default="learned")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    if (not args.checkpoints or min(args.checkpoints) < 1 or len(set(args.checkpoints)) != len(args.checkpoints)
            or any(not math.isfinite(t) or t <= 0 for t in args.targets)
            or len(set(args.targets)) != len(args.targets) or min(args.seeds) < 0
            or len(set(args.seeds)) != len(args.seeds) or args.seed < 0 or args.traversals < 1
            or (args.worker and (not args.split or args.started_ns is None))):
        parser.error("invalid budgets, targets or worker identity")
    if args.worker:
        worker(args)
    else:
        campaign(args)


if __name__ == "__main__":
    main()
