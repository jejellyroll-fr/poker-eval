"""Measure bounded asymmetric and collision-heavy three-seat ranges."""
import argparse
from dataclasses import replace
import json
import math
import platform
import statistics
import time
import tracemalloc

from .benchmark import fixture
from .operator import direct, sparse


def cases(n):
    ranges, board = fixture(n, 3582026)
    hero, opponents, other = ranges
    # Identical opponent support maximizes overlap between these two ranges.
    return board, {
        "asymmetric": (hero[:n//2], opponents[:n//4], other),
        "shared_support": (hero, opponents, opponents[:]),
        "zero_joint_support": (hero, opponents[:1], opponents[:1]),
        "skewed_weights": (hero, [replace(h, weight=10.**(-(i % 7))) for i, h in enumerate(opponents)],
                           [replace(h, weight=1./(i+1)) for i, h in enumerate(other)]),
    }


def measure(ranges, board, repeats):
    if type(repeats) is not int or repeats < 1:
        raise ValueError("positive repeats required")
    times = {"direct": [], "sparse": []}
    reference = direct(ranges, board, pot=3, invested=1)
    if (not reference or any(not row for row in reference) or
            any(not math.isfinite(float(x)) for row in reference for x in row)):
        raise ArithmeticError("invalid reference result shape or value")
    max_error = 0.
    stats = {}
    terms = 0
    for repeat in range(repeats):
        for mode in (("direct", "sparse") if repeat % 2 == 0 else ("sparse", "direct")):
            tick = time.perf_counter()
            if mode == "direct":
                result = direct(ranges, board, pot=3, invested=1)
            else:
                result, terms = sparse(ranges, board, pot=3, invested=1, diagnostics=stats)
            times[mode].append(time.perf_counter() - tick)
            if (len(result) != len(reference) or
                    any(len(a) != len(b) for a, b in zip(result, reference)) or
                    any(not math.isfinite(float(x)) for row in result for x in row)):
                raise ArithmeticError("invalid operator result shape or value")
            max_error = max(max_error, *(abs(float(x)-float(y)) for a, b in zip(result, reference)
                                         for x, y in zip(a, b)))
    scale = max(1., *(abs(float(x)) for row in reference for x in row))
    if max_error > 1e-10 * scale:
        raise ArithmeticError("sparse result exceeds tolerance")
    memory = {}
    for mode in times:
        tracemalloc.start()
        try:
            if mode == "direct":
                direct(ranges, board, pot=3, invested=1)
            else:
                sparse(ranges, board, pot=3, invested=1)
            memory[mode] = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    medians = {mode: statistics.median(values) for mode, values in times.items()}
    return {"range_sizes": [len(r) for r in ranges], "seconds": times,
            "median_seconds": medians, "speedup": medians["direct"]/medians["sparse"],
            "peak_traced_bytes": memory, "peak_moment_keys": terms,
            "fallback_heroes": stats["direct_fallback_heroes"], "max_abs_error": max_error,
            "scale": scale}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("positive repeats required")
    output = []
    for n in (16, 32, 64):
        board, variants = cases(n)
        output.append({"base_size": n, "variants": {name: measure(ranges, board, args.repeats)
                                                     for name, ranges in variants.items()}})
    print(json.dumps({"schema": "dsas-asymmetric-stress/v1", "platform": platform.platform(),
                      "seed": 3582026, "repeats": args.repeats,
                      "rank_precompute": "excluded", "cases": output}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
