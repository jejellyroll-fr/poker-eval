#!/usr/bin/env python3
"""Run the pinned upstream DDCFR policy on small reference games."""

import argparse
import csv
import hashlib
import json
import math
import pathlib
import random
import sys
import time

EXPECTED_REFERENCE_REVISION = "0e4de9b3015640b3abceb431a9ff45cb18bbcd75"
EXPECTED_MODEL_SHA256 = "bf365b6f0be9d249b026f12778faab1f2114c9d6d6702e9c4bbf983f1636f93f"
REFERENCE_HORIZON = 1000
GAMES = ("KuhnPoker", "LeducPoker", "GoofSpiel3", "SmallMatrix")


def peak_rss_kib():
    try:
        import resource
    except ImportError:
        return None
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_csv(path):
    with path.open("r", encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def curve(rows, game_name):
    """Reject incomplete or nonfinite curves before comparing evidence."""
    iteration_column = "{}/iters".format(game_name)
    value_column = "{}/conv".format(game_name)
    result = {}
    previous = -1
    for row in rows:
        try:
            iteration = int(row[iteration_column])
            value = float(row[value_column])
        except (KeyError, TypeError, ValueError) as error:
            raise SystemExit("invalid curve row for {}".format(game_name)) from error
        if iteration <= previous or not math.isfinite(value) or value < 0:
            raise SystemExit("invalid curve row for {}".format(game_name))
        result[iteration] = value
        previous = iteration
    if not result:
        raise SystemExit("empty curve for {}".format(game_name))
    return result


def compare_reference(reference, output, game_name):
    game_column = "{}/conv".format(game_name)
    iteration_column = "{}/iters".format(game_name)
    nodes_column = "{}/nodes_touched".format(game_name)
    generated = read_csv(output / game_name / "data.csv")
    published_all = read_csv(
        reference / "results" / "DDCFR_es_model" / game_name / "data.csv"
    )
    dcfr = read_csv(reference / "results" / "DCFR" / game_name / "data.csv")
    if len(published_all) < len(generated):
        raise SystemExit(
            "author CSV does not cover requested iterations for {}".format(game_name)
        )
    published = published_all[: len(generated)]
    if not generated or not generated[0].get(game_column):
        raise SystemExit("missing exploitability column for {}".format(game_name))
    if any(
        left[iteration_column] != right[iteration_column]
        or left[nodes_column] != right[nodes_column]
        for left, right in zip(generated, published)
    ):
        raise SystemExit("iteration/node-count mismatch for {}".format(game_name))

    generated_curve = curve(generated, game_name)
    published_curve = curve(published, game_name)
    dcfr_curve = curve(dcfr, game_name)
    max_abs_delta = max(abs(value - published_curve[iteration])
                        for iteration, value in generated_curve.items())
    final_value = generated_curve[max(generated_curve)]
    author_final = published_curve[max(published_curve)]
    comparison = {
        "game": game_name,
        "iterations": max(generated_curve),
        "max_abs_exploitability_delta_vs_author_csv": max_abs_delta,
        "exploitability_at_500": generated_curve.get(500),
        "exploitability_at_final": final_value,
        "author_csv_exploitability_at_final": author_final,
        "final_relative_delta_vs_author_csv": (
            (final_value - author_final) / author_final if author_final else None
        ),
        "fixed_dcfr_exploitability_at_500": dcfr_curve.get(500),
        "fixed_dcfr_exploitability_at_final": dcfr_curve.get(max(generated_curve)),
        "generated_rows": len(generated),
    }
    (output / game_name / "comparison.json").write_text(
        json.dumps(comparison, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return comparison


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reference", type=pathlib.Path, required=True)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    parser.add_argument("--reference-revision", required=True)
    parser.add_argument("--iterations", type=int, default=1000)
    parser.add_argument("--games", nargs="+", choices=GAMES, default=list(GAMES))
    args = parser.parse_args()
    if args.iterations <= 0 or args.iterations > REFERENCE_HORIZON:
        parser.error("--iterations must be between 1 and 1000 for the pinned comparisons")

    reference = args.reference.resolve()
    revision = args.reference_revision
    if revision != EXPECTED_REFERENCE_REVISION:
        raise SystemExit("unexpected DDCFR revision: {}".format(revision))

    model_path = reference / "models" / "model.pkl"
    model_hash = sha256_file(model_path)
    if model_hash != EXPECTED_MODEL_SHA256:
        raise SystemExit("unexpected model SHA-256: {}".format(model_hash))

    sys.path.insert(0, str(reference))
    import numpy
    import torch
    from ddcfr.cfr.cfr_env import make_cfr_env
    from ddcfr.es.cfr_model import CFRModel
    from ddcfr.game.game_config import (
        GoofSpiel3,
        KuhnPoker,
        LeducPoker,
        SmallMatrix,
    )
    from ddcfr.utils.logger import Logger

    torch.set_num_threads(1)
    random.seed(0)
    numpy.random.seed(0)
    torch.manual_seed(0)
    configs = {
        "KuhnPoker": KuhnPoker,
        "LeducPoker": LeducPoker,
        "GoofSpiel3": GoofSpiel3,
        "SmallMatrix": SmallMatrix,
    }
    model_load_start = time.perf_counter()
    prototype = make_cfr_env("KuhnPoker")
    model = CFRModel(prototype.observation_space, prototype.action_space, torch.device("cpu"))
    model.load(str(model_path))
    model_load_seconds = time.perf_counter() - model_load_start
    args.output.mkdir(parents=True, exist_ok=True)

    for game_name in args.games:
        # Keep the policy observation normalized against the author's 1,000-
        # iteration horizon even when this run only reproduces a prefix.
        config = configs[game_name](REFERENCE_HORIZON)
        game_dir = args.output / game_name
        game_dir.mkdir(parents=True, exist_ok=True)
        logger = Logger(writer_strings=["csv"], folder=game_dir)
        start = time.perf_counter()
        env = make_cfr_env(config, REFERENCE_HORIZON, logger=logger)
        observation = env.reset()
        base_env = env.unwrapped
        solver = base_env.solver
        inference_seconds = 0.0
        inference_calls = 0
        while solver.num_iterations < args.iterations:
            inference_start = time.perf_counter()
            action = model(observation)
            inference_seconds += time.perf_counter() - inference_start
            inference_calls += 1
            remaining = args.iterations - solver.num_iterations
            selected_tau = int(action["tau"])
            original_tau = base_env.tau_list[selected_tau]
            if original_tau > remaining:
                # Keep this policy decision's coefficients through the cutoff;
                # only truncate its final duration to the requested prefix.
                base_env.tau_list[selected_tau] = remaining
                try:
                    observation, _, done, _ = env.step(action)
                finally:
                    base_env.tau_list[selected_tau] = original_tau
            else:
                observation, _, done, _ = env.step(action)
            if done or solver.num_iterations >= args.iterations:
                break
        elapsed_seconds = time.perf_counter() - start
        logger.close()
        report = {
            "algorithm": "DDCFR learned ES policy",
            "reference_revision": revision,
            "model_sha256": model_hash,
            "game": game_name,
            "iterations": solver.num_iterations,
            "requested_iterations": args.iterations,
            "reference_horizon": REFERENCE_HORIZON,
            "exploitability": solver.conv_history[-1],
            "nodes_touched": solver.num_nodes_touched,
            "elapsed_seconds_including_initialization_and_exact_br": elapsed_seconds,
            "policy_inference_seconds": inference_seconds,
            "policy_inference_calls": inference_calls,
            "model_load_seconds": model_load_seconds,
            "model_bytes": model_path.stat().st_size,
            "peak_rss_kib": peak_rss_kib(),
            "python": sys.version.split()[0],
            "torch": torch.__version__,
            "torch_cuda_runtime": torch.version.cuda,
            "device": "cpu",
            "seed": 0,
        }
        (game_dir / "run.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        comparison = compare_reference(reference, args.output, game_name)
        print(json.dumps({"run": report, "comparison": comparison}, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
