#!/usr/bin/env python3
"""Run isolated, equal-budget variant and baseline comparisons."""

import argparse
import hashlib
import importlib.metadata
import json
import platform
import statistics
import subprocess  # nosec B404  # nosemgrep
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--traversals", type=int, default=20)
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    parser.add_argument("--fixture", type=Path, action="append", help="compare fixture manifests instead of default games")
    parser.add_argument("--alpha", type=float, help="use the same discount exponent for both variants")
    parser.add_argument("--train-steps", type=int, default=5)
    parser.add_argument("--value-steps", type=int, default=5)
    parser.add_argument("--average-steps", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--hidden-size", type=int, default=64)
    parser.add_argument("--capacity", type=int, default=10000)
    args = parser.parse_args()
    if min(args.iterations, args.traversals, args.train_steps, args.value_steps, args.average_steps,
           args.batch_size, args.hidden_size, args.capacity) < 1 or len(set(args.seeds)) != len(args.seeds):
        parser.error("budgets must be positive and seeds unique")
    if args.alpha is not None and not 0 < args.alpha < float("inf"):
        parser.error("alpha must be finite and positive")
    args.output.mkdir(parents=True, exist_ok=True)
    games = ([str(path) for path in args.fixture] if args.fixture else
             ["kuhn_poker", "leduc_poker", "liars_dice(numdice=1,dice_sides=3,players=2)"])
    results = []
    environment = {"platform": platform.platform(), "python": platform.python_version(),
                   "torch": importlib.metadata.version("torch")}
    runner = Path(__file__).with_name("reproduce.py")
    for game_index, game in enumerate(games):
        for variant in ("discounted", "predictive"):
            for baseline in ("learned", "zero"):
                for seed in args.seeds:
                    folder = args.output / f"game-{game_index}-{variant}-{baseline}-{seed}"
                    command = [sys.executable, str(runner), "--fixture" if args.fixture else "--game", game, "--variant", variant,
                               "--baseline", baseline, "--iterations", str(args.iterations),
                               "--traversals", str(args.traversals), "--train-steps", str(args.train_steps),
                               "--value-steps", str(args.value_steps), "--average-steps", str(args.average_steps),
                               "--batch-size", str(args.batch_size), "--hidden-size", str(args.hidden_size),
                               "--capacity", str(args.capacity), "--seed", str(seed), "--output", str(folder)]
                    if args.alpha is not None:
                        command.extend(["--alpha", str(args.alpha)])
                    if baseline == "learned":
                        command.append("--variance-check")
                    subprocess.run(command, check=True, stdout=subprocess.DEVNULL)  # nosec B603  # nosemgrep
                    report = json.loads((folder / "report.json").read_text())
                    policy_hash = hashlib.sha256((folder / "policy.json").read_bytes()).hexdigest()
                    keys = ("normalized_exploitability", "exploitability", "utility_scale", "training_seconds",
                            "average_and_export_seconds", "exact_br_seconds", "variance_check_seconds",
                            "average_training_seconds", "policy_export_seconds", "policy_forward_seconds",
                            "peak_rss_native", "peak_rss_unit", "checkpoint_bytes", "root_estimator_moments",
                            "history_count", "strategy_samples_seen", "strategy_samples_retained", "value_samples_retained")
                    results.append({"game": game, "variant": variant, "baseline": baseline, "seed": seed,
                                    "policy_sha256": policy_hash, **{k: report[k] for k in keys}})
                    (args.output / "summary.json").write_text(json.dumps({
                        "iterations": args.iterations, "traversals": args.traversals,
                        "alpha": args.alpha, "train_steps": args.train_steps, "value_steps": args.value_steps,
                        "average_steps": args.average_steps, "batch_size": args.batch_size,
                        "hidden_size": args.hidden_size, "capacity": args.capacity,
                        "fixture_sha256": {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                                           for path in args.fixture or []},
                        "seeds": args.seeds, "environment": environment, "runs": results},
                        indent=2, sort_keys=True) + "\n")
    for game in games:
        for variant in ("discounted", "predictive"):
            for baseline in ("learned", "zero"):
                values = [r["normalized_exploitability"] for r in results
                          if (r["game"], r["variant"], r["baseline"]) == (game, variant, baseline)]
                print(game, variant, baseline, "median", statistics.median(values), "range", min(values), max(values))


if __name__ == "__main__":
    main()
