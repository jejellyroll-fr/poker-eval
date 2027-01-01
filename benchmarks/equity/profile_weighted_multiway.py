"""Profile FPDB-style concrete calls and the installed native range route.

Workers are isolated so peak RSS is per trial. Inputs are synthetic and seeded.
The native range route may exceed the requested budget when the Cartesian
product is larger than the budget. It is skipped above a configurable limit.
"""
import argparse
from bisect import bisect_right
from collections import Counter
import hashlib
import json
from itertools import accumulate
from pathlib import Path
import platform
import random
import resource
import subprocess
import sys
import time

import pypokereval
from pokereval import PokerEval

HERO = ("Qs", "Qc", "6s", "6h")
BOARD = ("3h", "6d", "8c", "Ks", "2d")
DECK = tuple(r + s for r in "23456789TJQKA" for s in "cdhs")


def inputs(size, street, overlap, seed):
    rng = random.Random(seed)
    board = BOARD[:street]
    deck = sorted(set(DECK) - set(HERO) - set(BOARD))
    ranges = []
    for _ in range(2):
        hands = {}
        while len(hands) < size:
            if overlap == "impossible":
                hand = tuple(sorted(("As", "Js", "Ts", "9s")))
            elif overlap == "heavy" and rng.random() < .9:
                hand = tuple(sorted(("As", *rng.sample([c for c in deck if c != "As"], 3))))
            else:
                hand = tuple(sorted(rng.sample(deck, 4)))
            hands.setdefault(hand, 1 + len(hands) % 3)
            if overlap == "impossible":
                break
        # The legacy four-card parser can read a trailing Ts/Qs as a suit
        # suffix. Keep those cards first when passing concrete strings.
        ranges.append([(tuple(sorted(h, key=lambda c: (c not in ("Ts", "Qs"), c))), w)
                       for h, w in hands.items()])
    return board, [[(HERO, 1)], *ranges]


def sample_joint(ranges, board, budget, seed, max_attempts):
    rng = random.Random(seed)
    cumulative = [list(accumulate(w for _, w in seat)) for seat in ranges]
    counts = Counter()
    attempts = accepted = 0
    while accepted < budget and attempts < max_attempts:
        attempts += 1
        hands = tuple(seat[bisect_right(cum, rng.randrange(cum[-1]))][0]
                      for seat, cum in zip(ranges, cumulative))
        cards = tuple(board) + tuple(c for hand in hands for c in hand)
        if len(set(cards)) == len(cards):
            counts[hands] += 1
            accepted += 1
    return counts, attempts


def worker(args):
    started = time.perf_counter()
    board, ranges = inputs(args.size, args.street, args.overlap, args.seed)
    preparation = time.perf_counter() - started
    pe = PokerEval()
    result = {"route": args.worker, "size": args.size, "board": board,
              "overlap": args.overlap, "seed": args.seed, "budget": args.budget,
              "range_sizes": list(map(len, ranges)), "input_seconds": preparation}
    if args.worker == "concrete":
        started = time.perf_counter()
        counts, attempts = sample_joint(ranges, board, args.budget, args.seed, args.budget * 50)
        result["joint_sampling_seconds"] = time.perf_counter() - started
        result.update(attempts=attempts, rejected=attempts - sum(counts.values()),
                      effective_samples=sum(counts.values()), native_calls=len(counts))
        started = time.perf_counter()
        outputs = []
        for index, (hands, count) in enumerate(counts.items()):
            value = pe.poker_eval(game="omaha", pockets=[list(h) for h in hands],
                                  board=list(board) + ["__"] * (5 - len(board)),
                                  iterations=count, seed=(args.seed + index) % (2**64))
            outputs.append((count, [v["ev"] for v in value["eval"]]))
        result["native_calls_seconds"] = time.perf_counter() - started
        started = time.perf_counter()
        total = sum(n for n, _ in outputs)
        result["equity"] = [sum(n * ev[p] / 1000 for n, ev in outputs) / total
                            for p in range(len(ranges))] if total else None
        result["aggregation_seconds"] = time.perf_counter() - started
        result["status"] = "complete" if total == args.budget else "attempt_limit"
    else:
        product = 1
        for seat in ranges:
            product *= len(seat)
        result["cartesian_upper_bound"] = product
        if product > args.native_max_product:
            result["status"] = "skipped_product_limit"
        else:
            started = time.perf_counter()
            strings = [["".join(h) + "{" + str(w) + "}" for h, w in seat] for seat in ranges]
            masks = pe._expand_player_ranges("omaha", strings, list(board), [])
            result["range_expansion_seconds"] = time.perf_counter() - started
            started = time.perf_counter()
            montecarlo = len(board) < 5
            raw = pypokereval.calculate_equity_for_ranges(
                "omaha", masks, list(board), 5 - len(board), int(montecarlo), args.budget, [], 0, args.seed)
            result["native_range_seconds"] = time.perf_counter() - started
            result.update(status="complete" if raw[0][0] else "no_joint_support",
                          evaluation_mode="sampled" if montecarlo else "exhaustive",
                          valid_matchups=raw[0][0], equity=[v[7] for v in raw[1:]],
                          estimated_board_samples=raw[0][0] * (max(1, args.budget // product) if montecarlo else 1),
                          weighted_hi_counts=[sum(v[1:4]) for v in raw[1:]])
    result["peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (
        1 if sys.platform == "darwin" else 1024)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[10, 100, 1000])
    parser.add_argument("--streets", nargs="+", choices=["flop", "turn", "river"], default=["flop", "turn", "river"])
    parser.add_argument("--overlaps", nargs="+", choices=["normal", "heavy", "impossible"], default=["normal", "heavy"])
    parser.add_argument("--budget", type=int, default=20000)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=89)
    parser.add_argument("--native-max-product", type=int, default=10000)
    parser.add_argument("--source-sha")
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--worker", choices=["concrete", "native"])
    parser.add_argument("--size", type=int)
    parser.add_argument("--street", type=int)
    parser.add_argument("--overlap")
    args = parser.parse_args()
    if args.budget < 1 or args.repeats < 1 or args.native_max_product < 1 or any(n < 1 for n in args.sizes):
        parser.error("sizes, budget and repeats must be positive")
    if args.worker:
        print(json.dumps(worker(args)))
        return
    results = []
    for size in args.sizes:
        for street in args.streets:
            for overlap in args.overlaps:
                for repeat in range(args.repeats):
                    for route in ("concrete", "native"):
                        command = [sys.executable, __file__, "--worker", route, "--size", str(size),
                                   "--street", str({"flop": 3, "turn": 4, "river": 5}[street]),
                                   "--overlap", overlap, "--budget", str(args.budget),
                                   "--seed", str(args.seed), "--native-max-product", str(args.native_max_product)]
                        record = json.loads(subprocess.check_output(command, text=True))
                        record["repeat"] = repeat
                        results.append(record)
    print(json.dumps({"schema": "weighted-multiway-profile/v1", "python": platform.python_version(),
                      "platform": platform.platform(), "machine": platform.machine(),
                      "source_sha": args.source_sha,
                      "wheel_sha256": hashlib.sha256(args.wheel.read_bytes()).hexdigest() if args.wheel else None,
                      "extension_sha256": hashlib.sha256(Path(pypokereval.__file__).read_bytes()).hexdigest(),
                      "notes": ["Concrete route approximates FPDB-style grouped calls.",
                                "Native route stratifies across legal matchups on partial boards; complete boards are exhaustive.",
                                "Native internal validation, collision handling and evaluation are timed together.",
                                "RSS includes interpreter and input generation. Repeats use identical seeded inputs."],
                      "trials": results}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
