"""Run bounded upstream DDCFR experiments with frozen policy provenance."""

import argparse
import csv
import hashlib
import json
import math
import platform
import sys
import time
from pathlib import Path

from .provider import LearnedDCFR, MODEL_SHA256, Replay, UPSTREAM_COMMIT, load_model, validate
from .upstream import GameConfig, QuietLogger, load_solvers, verified_checkout


def replay_for(method, entries):
    policy_id = MODEL_SHA256 if method == "learned" else f"project-{method}/v1"
    return Replay("dcfr", entries, policy_id=policy_id)


def fixed(name, iteration, horizon):
    if name == "dcfr":
        return (1.5, 0., 2.)
    if name in ("hs15", "hs30"):
        progress = min(iteration / horizon, 1.)
        return (1 + 3 * progress, -1 - 2 * progress,
                (15 if name == "hs15" else 30) - 5 * progress)
    raise ValueError("unknown fixed schedule")


def run_game(solvers, game, horizon, method, model, target, steps=None):
    setup_started = time.perf_counter()
    dcfr, plus = solvers
    config, logger = GameConfig(game), QuietLogger()
    solver = plus(config, logger) if method == "cfr_plus" else dcfr(config, logger)
    solver.num_iterations = 0
    initial = math.log10(solver.calc_conv())
    setup_seconds = time.perf_counter() - setup_started
    current = initial
    remaining = 0
    entries = []
    curve = []
    infer_seconds = solve_seconds = br_seconds = 0.
    started = time.perf_counter()
    first_target = None
    target_seconds = None
    steps = horizon if steps is None else steps
    for t in range(1, steps + 1):
        if method == "learned":
            if remaining == 0:
                stamp = time.perf_counter()
                params, remaining = model.action(t, horizon, current, initial)
                infer_seconds += time.perf_counter() - stamp
            remaining -= 1
        elif method != "cfr_plus":
            params = validate("dcfr", fixed(method, t, horizon))
        else:
            params = ()
        entries.append(tuple(float(v) for v in params))
        solver.num_iterations = t
        stamp = time.perf_counter()
        if method == "cfr_plus":
            solver.iteration()
        else:
            solver.iteration(*params)
        solve_seconds += time.perf_counter() - stamp
        stamp = time.perf_counter()
        conv = solver.calc_conv()
        br_seconds += time.perf_counter() - stamp
        current = math.log10(conv)
        curve.append(conv)
        if first_target is None and conv <= target:
            first_target = t
            target_seconds = time.perf_counter() - started
    elapsed = time.perf_counter() - started
    replay_id = replay_for(method, entries).identity if method != "cfr_plus" else None
    return {"game": game, "method": method, "horizon": horizon, "steps": steps,
            "initial_log10_exploitability": initial, "exploitability": curve,
            "target": target, "first_target_iteration": first_target,
            "time_to_target_seconds": target_seconds,
            "censored": first_target is None, "replay_sha256": replay_id,
            "schedule": entries, "timing_seconds": {"setup": setup_seconds, "solve": solve_seconds,
                "inference": infer_seconds, "br": br_seconds, "total": elapsed}}


def verify_replay(solvers, result):
    """Rebuild at a checkpoint boundary and verify the full measured curve."""
    replay = replay_for(result["method"], result["schedule"])
    if replay.identity != result["replay_sha256"]:
        raise ValueError("recorded replay identity does not match schedule")
    if len(result["exploitability"]) != len(replay.entries):
        raise ValueError("recorded curve length does not match schedule")
    split = max(1, len(replay.entries) // 2)
    checkpoint = replay.checkpoint(split + 1)
    solver = solvers[0](GameConfig(result["game"]), QuietLogger())
    # Reconstruct the solver from the recorded prefix after a restart.
    cursor = replay.resume(checkpoint)
    for t in range(1, cursor):
        solver.num_iterations = t
        solver.iteration(*replay.at(t))
        if not math.isclose(solver.calc_conv(), result["exploitability"][t - 1],
                            rel_tol=1e-12, abs_tol=1e-14):
            raise ValueError(f"replayed curve differs at iteration {t}")
    for t in range(cursor, len(replay.entries) + 1):
        solver.num_iterations = t
        solver.iteration(*replay.at(t))
        if not math.isclose(solver.calc_conv(), result["exploitability"][t - 1],
                            rel_tol=1e-12, abs_tol=1e-14):
            raise ValueError(f"replayed curve differs at iteration {t}")
    final = solver.calc_conv()
    if not math.isclose(final, result["exploitability"][-1], rel_tol=1e-12, abs_tol=1e-14):
        raise ValueError("replayed solver does not match the recorded result")
    return {"checkpoint": checkpoint, "final_exploitability": final,
            "resume_method": "rebuild solver from recorded prefix"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--game", choices=("kuhn_poker", "leduc_poker"), required=True)
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--steps", type=int, help="Evaluate a prefix of the declared horizon")
    parser.add_argument("--verify-replay", action="store_true")
    parser.add_argument("--target", type=float, default=1e-3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    steps = args.iterations if args.steps is None else args.steps
    if not 1 <= steps <= args.iterations <= 1000 or not math.isfinite(args.target) or args.target <= 0:
        parser.error("invalid horizon or target")
    load_started = time.perf_counter()
    solvers = load_solvers(args.upstream)
    checkout = verified_checkout()
    model_path = checkout / "models/model.pkl"
    model = LearnedDCFR(load_model(model_path))
    model_load_seconds = time.perf_counter() - load_started
    results = [run_game(solvers, args.game, args.iterations, method, model, args.target, steps)
               for method in ("learned", "dcfr", "hs15", "hs30", "cfr_plus")]
    label = "KuhnPoker" if args.game == "kuhn_poker" else "LeducPoker"
    reference = checkout / "results/DDCFR_es_model" / label / "data.csv"
    with reference.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    published = {int(row[label + "/iters"]): float(row[label + "/conv"]) for row in rows}
    expected = published[steps]
    measured = results[0]["exploitability"][-1]
    comparable = args.iterations == 1000
    matched = all(math.isclose(value, published[t], rel_tol=1e-5, abs_tol=1e-10)
                  for t, value in enumerate(results[0]["exploitability"], 1)) if comparable else None
    if comparable and not matched:
        raise ValueError(f"published reference mismatch {expected} vs {measured}")
    replay_check = verify_replay(solvers, results[0]) if args.verify_replay else None
    import numpy
    import pyspiel
    from importlib.metadata import version
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        rss_bytes = int(rss if sys.platform == "darwin" else rss * 1024)
    except ImportError:
        rss_bytes = None
    report = {"schema": "pe-learned-schedule-experiment/v1",
              "upstream_commit": UPSTREAM_COMMIT, "model_sha256": MODEL_SHA256,
              "numpy": numpy.__version__, "open_spiel": version("open-spiel"),
              "environment": {"platform": platform.platform(), "python": platform.python_version(),
                              "peak_process_rss_bytes": rss_bytes},
              "model": {"archive_bytes": model_path.stat().st_size,
                        "parameter_count": sum(v.size for v in model.weights.values()),
                        "load_seconds": model_load_seconds},
              "published_reference": {"sha256": hashlib.sha256(reference.read_bytes()).hexdigest(),
                                      "iteration": steps, "exploitability": expected,
                                      "matched": matched,
                                      "curve_verified_iterations": steps if matched else 0},
              "replay_verification": replay_check,
              "game_role": "training game" if args.game == "kuhn_poker" else "held out",
              "training_cost": "unavailable for published checkpoint",
              "scope": "upstream DCFR and CFR+; HS schedules use project formulas",
              "decision": "no integration pending repeated matched PLO4 evidence",
              "results": results}
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    for result in results:
        print(result["method"], result["exploitability"][-1], result["timing_seconds"])


if __name__ == "__main__":
    main()
