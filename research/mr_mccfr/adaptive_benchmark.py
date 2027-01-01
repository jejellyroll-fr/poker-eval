"""Compare past-only adaptive allocation on frozen PLO4 actions."""
import argparse
from collections import Counter
import json
import platform
import random
import statistics
import time
import tracemalloc

from .adaptive import Allocator
from .benchmark import fixture, clear_caches, P
from .estimator import estimate, moments, summarize


def run(n, draws, mode, seed, costs=(1., 4.)):
    clear_caches()
    level = fixture(n)
    # nosemgrep
    deals, choices = random.Random(seed), random.Random(seed+1)  # nosec B311
    allocator = Allocator(costs=costs)
    used, samples = Counter(), []
    tick = time.perf_counter()
    for _ in range(draws):
        index = deals.randrange(n)
        if mode == "plain":
            row = level(index, 2)
        elif mode == "fixed":
            row = estimate(level, index, P, choices)
        elif mode == "adaptive":
            row, _, p = allocator.sample(level, index, choices)
            used[p] += 1
        else:
            raise ValueError("invalid mode")
        samples.append(row)
    return time.perf_counter()-tick, samples, used, allocator.state()


def measure(n, draws, repeats):
    clear_caches()
    level = fixture(n)
    levels = [[level(i,l) for l in range(3)] for i in range(n)]
    target = moments(levels, P)["target"]
    plain = [sum((row[2][a]-target[a])**2 for row in levels)/n for a in range(2)]
    fixed = moments(levels, P)["variance"]
    samples = {m: [] for m in ("plain", "fixed", "adaptive")}
    for rep in range(repeats):
        order = tuple(samples)
        for mode in order[rep % 3:] + order[:rep % 3]:
            seconds, rows, used, state = run(n, draws, mode, 3600+2*rep)
            mean, variance = summarize(rows)
            conditional = fixed if mode == "fixed" else plain
            if mode == "adaptive":
                conditional = [sum(count*moments(levels, p)["variance"][a]
                                  for p,count in used.items())/draws for a in range(2)]
            samples[mode].append({"seconds": seconds, "sample_mean": mean,
                "sample_variance": variance, "mean_conditional_variance": conditional,
                "probability_vectors": [{"p": list(p), "draws": count} for p,count in sorted(used.items())],
                "final_allocator": state if mode == "adaptive" else None})
    memory = {}
    for mode in samples:
        tracemalloc.start()
        run(n, draws, mode, 3600)
        memory[mode] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    med = {m: statistics.median(r["seconds"] for r in rows) for m,rows in samples.items()}
    variance = {m: [statistics.mean(r["mean_conditional_variance"][a] for r in rows)
                    for a in range(2)] for m,rows in samples.items()}
    ratios = [plain[a]*med["plain"]/(variance["adaptive"][a]*med["adaptive"])
              if variance["adaptive"][a] else None for a in range(2)]
    return {"opponent_combos": n, "target": target, "samples": samples,
            "median_seconds": med, "peak_traced_bytes": memory,
            "plain_over_adaptive_variance_cost": ratios}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draws", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.draws < 2 or args.repeats < 1:
        parser.error("at least two draws and one repeat required")
    print(json.dumps({"schema": "mr-adaptive-frozen/v1", "platform": platform.platform(),
        "draws": args.draws, "repeats": args.repeats, "cost_proxies": [1,4],
        "correction_budget": .6, "floor": .01, "block": 64,
        "cases": [measure(n,args.draws,args.repeats) for n in (32,128,512)]},
        indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
