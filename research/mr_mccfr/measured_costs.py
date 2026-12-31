"""Measure correction costs and compare past-only allocation on frozen PLO4."""
import argparse
import json
import platform
import random
import statistics
import time
import tracemalloc

from .adaptive_benchmark import run
from .benchmark import clear_caches, fixture, P
from .estimator import moments, summarize


def profile(n, draws, repeats):
    """Time incremental correction evaluations with fresh caches per repeat."""
    rng = random.Random(360415)  # nosec B311
    indices = [rng.randrange(n) for _ in range(draws)]
    measurements = [[], []]
    for rep in range(repeats):
        for correction in ((0, 1) if rep % 2 == 0 else (1, 0)):
            clear_caches()
            level = fixture(n)
            tick = time.perf_counter()
            for index in indices:
                # The base is already available in either correction path.
                level(index, 1)
                if correction == 1:
                    level(index, 2)
            measurements[correction].append((time.perf_counter() - tick) / draws)
    return measurements


def measure(n, draws, repeats):
    costs = profile(n, draws, repeats)
    measured = tuple(statistics.median(values) for values in costs)
    clear_caches()
    level = fixture(n)
    levels = [[level(i, l) for l in range(3)] for i in range(n)]
    target = moments(levels, P)["target"]
    plain = [sum((row[2][a] - target[a])**2 for row in levels) / n for a in range(2)]
    fixed = moments(levels, P)["variance"]
    modes = ("plain", "fixed", "proxy", "measured")
    samples = {mode: [] for mode in modes}
    for rep in range(repeats):
        for mode in modes[rep % 4:] + modes[:rep % 4]:
            method = "adaptive" if mode in ("proxy", "measured") else mode
            seconds, rows, used, _ = run(n, draws, method, 3600 + 2*rep,
                                        measured if mode == "measured" else (1., 4.))
            variance = plain if mode == "plain" else fixed if mode == "fixed" else [
                sum(count * moments(levels, p)["variance"][a] for p, count in used.items()) / draws
                for a in range(2)]
            mean, _ = summarize(rows)
            samples[mode].append({"seconds": seconds, "conditional_variance": variance,
                                  "mean": mean, "probabilities": [
                                      {"p": list(p), "draws": count} for p, count in sorted(used.items())]})
    memory = {}
    for mode in modes:
        method = "adaptive" if mode in ("proxy", "measured") else mode
        tracemalloc.start()
        try:
            run(n, draws, method, 3600, measured if mode == "measured" else (1., 4.))
            memory[mode] = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    median = {mode: statistics.median(r["seconds"] for r in rows) for mode, rows in samples.items()}
    variance = {mode: [statistics.mean(r["conditional_variance"][a] for r in rows) for a in range(2)]
                for mode, rows in samples.items()}
    ratios = {mode: [plain[a]*median["plain"]/(variance[mode][a]*median[mode])
                     if variance[mode][a] else None for a in range(2)] for mode in modes[1:]}
    return {"opponent_combos": n, "incremental_seconds_per_draw": costs,
            "allocation_costs": measured, "target": target, "samples": samples,
            "median_seconds": median, "peak_traced_bytes": memory,
            "plain_over_variance_cost": ratios}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draws", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.draws < 2 or args.repeats < 1:
        parser.error("at least two draws and one repeat required")
    print(json.dumps({"schema": "mr-measured-costs/v1", "platform": platform.platform(),
                      "draws": args.draws, "repeats": args.repeats,
                      "correction_costs": ["level 1", "levels 1 and 2"],
                      "cases": [measure(n, args.draws, args.repeats) for n in (32, 128, 512)]},
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
