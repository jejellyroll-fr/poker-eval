"""Measured PLO4 high-only prototype benchmark (#358)."""
import argparse
import json
import math
import platform
import random
import statistics
import time
import tracemalloc
from .operator import Hand, direct, sparse
from research.node_lock_wave1.plo4 import DECK, omaha

BOARD = ("2c", "7d", "Th", "Js", "Qc")

def fixture(n, seed, timing=None):
    # nosemgrep
    rng = random.Random(seed)  # nosec B311
    deck = [c for c in DECK if c not in BOARD]
    index = {c: i for i,c in enumerate(DECK)}
    ranges = []
    rank_seconds = 0.
    for _ in range(3):
        seen, hands = set(), []
        while len(hands) < n:
            cards = tuple(sorted(rng.sample(deck, 4)))
            if cards in seen:
                continue
            seen.add(cards)
            mask = sum(1 << index[c] for c in cards)
            weight = (1 + len(hands) % 7) / 7
            tick = time.perf_counter()
            rank = omaha(cards, BOARD)
            rank_seconds += time.perf_counter() - tick
            hands.append(Hand(mask, weight, rank))
        ranges.append(hands)
    if timing is not None:
        timing["rank_seconds"] = rank_seconds
    return ranges, sum(1 << index[c] for c in BOARD)

def measure(n, repeats):
    t = time.perf_counter()
    timing = {}
    ranges, board = fixture(n, 3582026, timing)
    fixture_seconds = time.perf_counter() - t
    rank_seconds = timing["rank_seconds"]
    times = {"direct": [], "sparse": []}
    peak_terms = fallbacks = 0
    max_error = 0.
    reference = None
    for repeat in range(repeats):
        order = ("direct", "sparse") if repeat % 2 == 0 else ("sparse", "direct")
        for mode in order:
            t = time.perf_counter()
            if mode == "direct":
                result = direct(ranges, board, pot=3, invested=1)
            else:
                stats = {}
                result, terms = sparse(ranges, board, pot=3, invested=1, diagnostics=stats)
                peak_terms = max(peak_terms, terms)
                fallbacks = max(fallbacks, stats["direct_fallback_heroes"])
            times[mode].append(time.perf_counter() - t)
            if mode == "direct":
                reference = result
            else:
                if reference is None:
                    reference = direct(ranges, board, pot=3, invested=1)
                max_error = max(max_error, *(abs(x-y) for a,b in zip(result, reference)
                                               for x,y in zip(a,b)))
    scale = max(1., *(abs(x) for row in reference for x in row))
    if max_error > 1e-10 * scale:
        raise ArithmeticError("sparse result exceeds tolerance")
    memory = {}
    for mode in ("direct", "sparse"):
        tracemalloc.start()
        if mode == "direct":
            direct(ranges, board, pot=3, invested=1)
        else:
            sparse(ranges, board, pot=3, invested=1)
        memory[mode] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    medians = {mode: statistics.median(v) for mode,v in times.items()}
    return {"combos_per_seat": n, "rank_precompute_seconds": rank_seconds,
            "fixture_seconds": fixture_seconds, "accuracy_relative_tolerance": 1e-10,
            "seconds": times, "median_seconds": medians,
            "speedup": medians["direct"] / medians["sparse"],
            "peak_moment_keys_both_maps": peak_terms, "peak_traced_bytes": memory,
            "direct_fallback_heroes": fallbacks, "max_abs_error": max_error, "scale": scale}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("positive repeat count required")
    print(json.dumps({"schema": "dsas-plo4-bench/v1", "platform": platform.platform(),
                      "python": platform.python_version(), "seed": 3582026,
                      "board": BOARD, "repeats": args.repeats,
                      "cases": [measure(n, args.repeats) for n in (16,32,64,128)]},
                     indent=2, allow_nan=False))

if __name__ == "__main__":
    main()
