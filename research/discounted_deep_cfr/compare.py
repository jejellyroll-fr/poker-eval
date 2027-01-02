#!/usr/bin/env python3
"""Run isolated, equal-budget variant and baseline comparisons."""

import argparse
import hashlib
import importlib.metadata
import json
import math
import platform
import statistics
import subprocess  # nosec B404  # nosemgrep
import sys
from pathlib import Path


def open_spiel_identity():
    import pyspiel

    try:
        version = importlib.metadata.version("open_spiel")
    except importlib.metadata.PackageNotFoundError:
        version = None
    binary = Path(pyspiel.__file__)
    return {"version": version, "module_sha256": hashlib.sha256(binary.read_bytes()).hexdigest()}


def variant_alpha(variant, shared, predictive):
    """Keep shared-alpha ablations available alongside the paper settings."""
    return predictive if variant == "predictive" and predictive is not None else shared


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--traversals", type=int, default=20)
    parser.add_argument("--alpha", type=float, default=2.0, help="shared discount exponent for both variants")
    parser.add_argument("--predictive-alpha", type=float,
                        help="override predictive exponent (paper Table 2 uses 2.3)")
    parser.add_argument("--epsilon", type=float, default=0.2)
    parser.add_argument("--regret-fallback", choices=("uniform", "argmax"), default="uniform")
    parser.add_argument("--reset-instant", action="store_true")
    parser.add_argument("--hidden-layers", type=int, default=2)
    parser.add_argument("--train-steps", type=int, default=5)
    parser.add_argument("--value-steps", type=int, default=5)
    parser.add_argument("--average-steps", type=int, default=100)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--hidden-size", type=int, default=64)
    parser.add_argument("--capacity", type=int, default=10000)
    parser.add_argument("--variants", nargs="+", choices=("discounted", "predictive"),
                        default=["discounted", "predictive"])
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    args = parser.parse_args()
    if min(args.iterations, args.traversals, args.hidden_layers, args.train_steps, args.value_steps,
           args.average_steps, args.batch_size, args.hidden_size, args.capacity) <= 0:
        parser.error("budgets must be positive")
    if not (math.isfinite(args.alpha) and args.alpha > 0 and 0 < args.epsilon <= 1
            and (args.predictive_alpha is None or
                 math.isfinite(args.predictive_alpha) and args.predictive_alpha > 0)):
        parser.error("invalid discount or exploration")
    if len(set(args.seeds)) != len(args.seeds) or len(set(args.variants)) != len(args.variants):
        parser.error("seeds and variants must be unique")
    try:
        args.output.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        parser.error("output must be a new directory to preserve previous runs")
    games = ["kuhn_poker", "leduc_poker", "liars_dice(numdice=1,dice_sides=3,players=2)"]
    results = []
    environment = {"platform": platform.platform(), "python": platform.python_version(),
                   "torch": importlib.metadata.version("torch"),
                   "open_spiel": open_spiel_identity()}
    runner = Path(__file__).with_name("reproduce.py")
    for game_index, game in enumerate(games):
        for variant in args.variants:
            for baseline in ("learned", "zero"):
                for seed in args.seeds:
                    folder = args.output / f"game-{game_index}-{variant}-{baseline}-{seed}"
                    command = [sys.executable, str(runner), "--game", game, "--variant", variant,
                               "--baseline", baseline, "--iterations", str(args.iterations),
                               "--traversals", str(args.traversals), "--alpha",
                               str(variant_alpha(variant, args.alpha, args.predictive_alpha)),
                               "--epsilon", str(args.epsilon), "--regret-fallback", args.regret_fallback,
                               "--hidden-layers", str(args.hidden_layers),
                               "--train-steps", str(args.train_steps), "--value-steps", str(args.value_steps),
                               "--average-steps", str(args.average_steps), "--batch-size", str(args.batch_size),
                               "--hidden-size", str(args.hidden_size), "--capacity", str(args.capacity),
                               "--seed", str(seed), "--output", str(folder)]
                    if baseline == "learned":
                        command.append("--variance-check")
                    if args.reset_instant and variant == "predictive":
                        command.append("--reset-instant")
                    subprocess.run(command, check=True, stdout=subprocess.DEVNULL)  # nosec B603  # nosemgrep
                    report = json.loads((folder / "report.json").read_text())
                    policy_hash = hashlib.sha256((folder / "policy.json").read_bytes()).hexdigest()
                    keys = ("normalized_exploitability", "exploitability", "utility_scale", "training_seconds",
                            "average_and_export_seconds", "exact_br_seconds", "variance_check_seconds",
                            "peak_rss_native", "peak_rss_unit", "checkpoint_bytes", "root_estimator_moments")
                    results.append({"game": game, "variant": variant, "baseline": baseline, "seed": seed,
                                    "policy_sha256": policy_hash, **{k: report[k] for k in keys},
                                    "policy_forward_seconds": report["policy_forward_seconds"],
                                    "resource_sizes": report["resource_sizes"]})
                    (args.output / "summary.json").write_text(json.dumps({
                        "iterations": args.iterations, "traversals": args.traversals,
                        "seeds": args.seeds, "alpha": args.alpha, "epsilon": args.epsilon,
                        "alpha_by_variant": {v: variant_alpha(v, args.alpha, args.predictive_alpha)
                                             for v in args.variants},
                        "regret_fallback": args.regret_fallback, "reset_instant": args.reset_instant,
                        "hidden_layers": args.hidden_layers, "variants": args.variants,
                        "train_steps": args.train_steps, "value_steps": args.value_steps,
                        "average_steps": args.average_steps, "batch_size": args.batch_size,
                        "hidden_size": args.hidden_size, "capacity": args.capacity,
                        "environment": environment, "runs": results},
                        indent=2, sort_keys=True) + "\n")
    for game in games:
        for variant in args.variants:
            for baseline in ("learned", "zero"):
                values = [r["normalized_exploitability"] for r in results
                          if (r["game"], r["variant"], r["baseline"]) == (game, variant, baseline)]
                print(game, variant, baseline, "median", statistics.median(values), "range", min(values), max(values))


if __name__ == "__main__":
    main()
