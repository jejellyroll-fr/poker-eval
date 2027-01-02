"""Compare turn/river abstractions at matched original-game NashConv."""
import argparse
import hashlib
import inspect
import json
import multiprocessing
import os
import platform
import statistics
import sys
import time
from pathlib import Path

try:
    import resource
except ImportError:  # Windows does not provide process peak RSS via resource.
    resource = None

from research.abstraction_eval import plo_multicard_turn as multi
from research.abstraction_eval import plo_turn_quality as game

TARGETS = (.5, .1, .02)


def source_digest(path):
    """Hash source text consistently across Git LF and CRLF checkouts."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def specification(size):
    return {"hole_cards": size, "hands": multi.fixture(size), "flop": game.FLOP,
            "turns": game.TURNS, "rivers": game.RIVERS, "weights": game.WEIGHTS,
            "pot_bb": 10, "contribution_bb": 5, "bet": "pot", "raises": False, "rake": 0,
            "chance": "ordered turn and river, conditional on compatible private cards",
            "evaluator_sha256": source_digest(inspect.getsourcefile(game)),
            "rank_source_sha256": source_digest(inspect.getsourcefile(inspect.unwrap(game.rank5))),
            "fixture_source_sha256": source_digest(inspect.getsourcefile(multi))}


def digest(spec):
    return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def encode_policy(policy):
    """Canonical information-set order shared with the frozen policy archive."""
    return [{"player": p, "public": list(public), "history": history, "hand": hand,
             "probability": probability}
            for (p, public, history, hand), probability in sorted(policy.items())]


def crossing(records, target):
    previous = None
    for row in records:
        if row["original_nashconv_bb"] <= target:
            return {"lower_iteration": previous, "upper_iteration": row["iteration"],
                    "solve_seconds": row["solve_seconds"],
                    "verification_seconds": row["verification_seconds"], "censored": False}
        previous = row["iteration"]
    return {"lower_iteration": previous, "upper_iteration": None, "censored": True}


def worker(pipe, size, mode, checkpoints):
    try:
        started = time.perf_counter()
        spec = specification(size)
        rows = multi.make_deals(spec["hands"])
        preprocessing = time.perf_counter() - started
        policy_hashes = {}
        def observe(iteration, policy):
            policy_hashes[iteration] = digest(encode_policy(policy))
        records = game.train(rows, mode, checkpoints, timing=True, policy_observer=observe)
        for record in records:
            record["policy_sha256"] = policy_hashes[record["iteration"]]
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        pipe.send((True, {"fixture_sha256": digest(spec), "legal_deals": len(rows),
                          "preprocessing_seconds": preprocessing,
                          "peak_rss_bytes": int(peak if sys.platform == "darwin" else peak * 1024),
                          "checkpoints": records,
                          "targets": {str(t): crossing(records, t) for t in TARGETS}}))
    except Exception as exc:
        pipe.send((False, repr(exc)))
    finally:
        pipe.close()


def isolated(size, mode, checkpoints):
    if resource is None:
        raise RuntimeError("peak RSS measurement requires the resource module")
    ctx = multiprocessing.get_context("spawn")
    receive, send = ctx.Pipe(duplex=False)
    process = ctx.Process(target=worker, args=(send, size, mode, checkpoints))
    process.start()
    send.close()
    try:
        ok, result = receive.recv()
    finally:
        receive.close()
        process.join()
    if not ok or process.exitcode:
        raise RuntimeError(f"turn worker failed: {result}")
    return result


def comparisons(runs):
    """Use only matching original games and observed crossings in every repeat."""
    references = {r["size"]: r for r in runs if r["mode"] == "identity"}
    result = []
    for candidate in runs:
        reference = references.get(candidate["size"])
        if reference is None:
            continue
        if candidate["fixture_sha256"] != reference["fixture_sha256"]:
            raise ValueError("different original games")
        for target in map(str, TARGETS):
            def times(run):
                hits = [r["targets"][target] for r in run["repetitions"]]
                if not hits or any(h["censored"] for h in hits):
                    return None
                return {"solve": statistics.median(h["solve_seconds"] for h in hits),
                        "end_to_end": statistics.median(
                            r["preprocessing_seconds"] + h["solve_seconds"] + h["verification_seconds"]
                            for r, h in zip(run["repetitions"], hits))}
            a, b = times(reference), times(candidate)
            result.append({"size": candidate["size"], "mode": candidate["mode"],
                           "target_original_nashconv_bb": float(target),
                           "status": "matched" if a and b else "target_not_observed_in_all_repeats",
                           "solve_speedup": a["solve"] / b["solve"] if a and b and b["solve"] else None,
                           "end_to_end_speedup": a["end_to_end"] / b["end_to_end"]
                           if a and b and b["end_to_end"] else None})
    return result


def run(sizes=(4, 5, 6), checkpoints=(10, 100, 500), repeats=3):
    if (not sizes or any(s not in (4, 5, 6) for s in sizes) or len(set(sizes)) != len(sizes)
            or not checkpoints or checkpoints[0] < 1 or tuple(sorted(set(checkpoints))) != tuple(checkpoints)
            or not 1 <= repeats <= 10):
        raise ValueError("invalid experiment configuration")
    runs = []
    for size in sizes:
        for mode in game.MODES:
            repetitions = [isolated(size, mode, checkpoints) for _ in range(repeats)]
            hashes = {r["fixture_sha256"] for r in repetitions}
            if len(hashes) != 1:
                raise ValueError("fixture changed between repetitions")
            runs.append({"size": size, "mode": mode, "fixture_sha256": hashes.pop(),
                         "specification": specification(size), "repetitions": repetitions})
    return {"schema": "pe-matched-turn-quality/v2", "platform": platform.platform(),
            "python": platform.python_version(), "logical_cpus": os.cpu_count(),
            "workers_per_case": 1, "checkpoints": checkpoints, "repeats": repeats,
            "metric": "sum of original unilateral gains in BB",
            "timing": "cold preprocessing, solve and cumulative verification including policy hashing; process startup excluded",
            "runs": runs, "matched_comparisons": comparisons(runs)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", choices=(4, 5, 6), default=(4, 5, 6))
    parser.add_argument("--checkpoints", type=int, nargs="+", default=(10, 100, 500))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output must be a new path")
    report = run(args.sizes, args.checkpoints, args.repeats)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
