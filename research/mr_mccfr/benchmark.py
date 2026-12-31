"""Frozen PLO4 river action-value experiment for #360."""
import argparse
import json
import platform
import random
import statistics
import time
import tracemalloc
from .estimator import estimate, moments
from research.node_lock_wave1.plo4 import DECK, RANKS, rank5, omaha, _omaha_sorted

BOARD = ("2c", "7d", "Th", "Js", "Qc")
HERO = ("As", "Ks", "2h", "2s")
P = (0.35, 0.25)

def fixture(n):
    # nosemgrep
    rng = random.Random(3602026)  # nosec B311
    deck = [c for c in DECK if c not in BOARD]
    hands, seen = [], set()
    while len(hands) < n:
        hand = tuple(sorted(rng.sample(deck, 4), key=lambda c: (RANKS.index(c[0]), c[1]), reverse=True))
        if hand not in seen:
            seen.add(hand)
            hands.append(hand)
    weights = [(1+i%7)/7 for i in range(n)]
    mass = sum(w for h,w in zip(hands, weights) if not set(h).intersection(HERO))
    if not mass:
        raise ValueError("empty legal support")
    def score(hand, level):
        if level == 0:
            return tuple(sorted((RANKS.index(c[0]) for c in hand), reverse=True))
        if level == 1:
            return rank5(tuple(sorted((*hand[:2], *BOARD[:3]))))
        return omaha(hand, BOARD)
    hero_scores = [score(HERO, l) for l in range(3)]
    def value(i, level):
        hand = hands[i]
        if set(hand).intersection(HERO):
            return [0., 0.]
        other = score(hand, level)
        q = 1. if hero_scores[level] > other else 0. if hero_scores[level] < other else 0.5
        call = 0.2 + 0.6*(i%7)/6
        weight = n*weights[i]/mass
        return [weight*(10*q-5), weight*((1-call)*5+call*(20*q-10))]
    return value

def clear_caches():
    _omaha_sorted.cache_clear()
    rank5.cache_clear()

def measure(n, draws, repeats):
    value = fixture(n)
    levels = [[value(i,l) for l in range(3)] for i in range(n)]
    multi = moments(levels, P)
    target = multi["target"]
    plain_var = [sum((row[2][a]-target[a])**2 for row in levels)/n for a in range(2)]
    times = {"plain": [], "multilevel": []}
    observations = {"plain": [], "multilevel": []}
    level_costs = []
    for level in range(3):
        tick = time.perf_counter()
        for i in range(n):
            value(i, level)
        level_costs.append((time.perf_counter()-tick)/n)
    def sample(mode, value, rep):
        # nosemgrep
        deal_rng, level_rng = random.Random(100+rep), random.Random(200+rep)  # nosec B311
        totals = [0., 0.]
        for _ in range(draws):
            i = deal_rng.randrange(n)
            row = value(i, 2) if mode == "plain" else estimate(value, i, P, level_rng)
            for a in range(2):
                totals[a] += row[a]
        return totals
    for rep in range(repeats):
        for mode in (("plain", "multilevel") if rep%2 == 0 else ("multilevel", "plain")):
            clear_caches()
            value = fixture(n)
            tick = time.perf_counter()
            totals = sample(mode, value, rep)
            observations[mode].append([x/draws for x in totals])
            times[mode].append(time.perf_counter()-tick)
    memory = {}
    for mode in ("plain", "multilevel"):
        clear_caches()
        value = fixture(n)
        tracemalloc.start()
        sample(mode, value, 0)
        memory[mode] = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    med = {mode: statistics.median(v) for mode,v in times.items()}
    ratios = [plain_var[a]*med["plain"]/(multi["variance"][a]*med["multilevel"])
              if multi["variance"][a] else None for a in range(2)]
    return {"opponent_combos": n, "target": target, "plain_variance": plain_var,
            "multilevel_variance": multi["variance"], "mean_residual":
            max(abs(a-b) for a,b in zip(multi["mean"], target)),
            "level_seconds_per_hand": level_costs, "level_cost_cache_state": "warm", "deal_seed_base": 100, "level_seed_base": 200,
            "sample_means": observations,
            "observed_bias": {mode: [[x-y for x,y in zip(row,target)] for row in rows]
                              for mode,rows in observations.items()},
            "seconds": times, "median_seconds": med, "peak_traced_bytes": memory,
            "variance_cost_ratio_plain_over_multilevel": ratios}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--draws", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.draws < 1 or args.repeats < 1:
        parser.error("positive draws and repeats required")
    print(json.dumps({"schema": "mr-mccfr-frozen/v1", "platform": platform.platform(),
                      "python": platform.python_version(), "board": BOARD, "hero": HERO,
                      "seed": 3602026, "probabilities": P, "draws": args.draws,
                      "repeats": args.repeats, "cases": [measure(n,args.draws,args.repeats)
                                                        for n in (32,128,512)]},
                     indent=2, allow_nan=False))

if __name__ == "__main__":
    main()
