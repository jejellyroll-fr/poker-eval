"""Compare grouped Python concrete calls with bounded native Omaha sampling."""
import argparse
from bisect import bisect_right
from collections import Counter
import hashlib
from itertools import accumulate
import json
from pathlib import Path
import platform
import random
import resource
import subprocess
import sys
import time

import pypokereval
from pokereval import PokerEval

DECK = tuple(r + s for r in "23456789TJQKA" for s in "cdhs")
BOARD = ("3h", "6d", "8c", "Ks", "2d")
HERO = ("Qs", "Qc", "6s", "6h", "5c", "Jd")


def inputs(size, holes, street, overlap, seed):
    rng = random.Random(seed)
    deck = sorted(set(DECK) - set(HERO[:holes]) - set(BOARD))
    ranges = [[(HERO[:holes], 1)]]
    for _ in range(2):
        hands = {}
        while len(hands) < size:
            if overlap == "heavy" and rng.random() < .9:
                hand = tuple(sorted(("As", *rng.sample([c for c in deck if c != "As"], holes - 1))))
            else:
                hand = tuple(sorted(rng.sample(deck, holes)))
            hands.setdefault(hand, 1 + len(hands) % 3)
        ranges.append(list(hands.items()))
    return BOARD[:street], ranges


def concrete(pe, board, ranges, budget, seed):
    rng = random.Random(seed)
    cumulative = [list(accumulate(w for _, w in seat)) for seat in ranges]
    counts = Counter()
    accepted = attempts = 0
    while accepted < budget and attempts < budget * 50:
        attempts += 1
        hands = tuple(seat[bisect_right(cum, rng.randrange(cum[-1]))][0]
                      for seat, cum in zip(ranges, cumulative))
        cards = tuple(board) + sum(hands, ())
        if len(set(cards)) == len(cards):
            counts[hands] += 1
            accepted += 1
    totals = [0.] * len(ranges)
    for index, (hands, count) in enumerate(counts.items()):
        # The legacy generic evaluator accepts 4-6 hole cards for high.
        result = pe.poker_eval(game="omaha", pockets=[list(h) for h in hands],
                               board=list(board) + ["__"] * (5 - len(board)),
                               iterations=count, seed=seed + index)
        for p, value in enumerate(result["eval"]):
            totals[p] += count * value["ev"] / 1000
    return {"samples": accepted, "attempts": attempts, "native_calls": len(counts),
            "equity": [x / accepted for x in totals] if accepted else None}


def worker(args):
    started = time.perf_counter()
    board, ranges = inputs(args.size, args.holes, args.street, args.overlap, args.seed)
    prep = time.perf_counter() - started
    pe = PokerEval()
    started = time.perf_counter()
    if args.worker == "concrete":
        result = concrete(pe, board, ranges, args.budget, args.seed)
    else:
        game = {4: "omaha", 5: "omaha5", 6: "omaha6"}[args.holes]
        result = pe.sample_weighted_omaha(game, ranges, board, samples=args.budget, seed=args.seed)
    elapsed = time.perf_counter() - started
    profile = None
    if args.worker == "bounded" and args.profile:
        profile = pe.sample_weighted_omaha(game, ranges, board, samples=args.budget,
                                          seed=args.seed, profile=True)["profile_seconds"]
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"route": args.worker, "size": args.size, "holes": args.holes, "street": args.street,
            "overlap": args.overlap, "seed": args.seed, "budget": args.budget,
            "input_seconds": prep, "route_seconds": elapsed,
            "peak_rss_bytes": rss * (1 if sys.platform == "darwin" else 1024),
            "native_profile_seconds": profile, "result": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", choices=["concrete", "bounded"])
    parser.add_argument("--size", type=int)
    parser.add_argument("--holes", type=int)
    parser.add_argument("--street", type=int)
    parser.add_argument("--overlap")
    parser.add_argument("--budget", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=89)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--source-sha")
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--profile", action="store_true")
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args)))
        return
    if args.budget < 1 or args.repeats < 1:
        parser.error("budget and repeats must be positive")
    trials = []
    for size in (10, 100, 1000):
        for holes in (4, 5, 6):
            for street in (3, 4, 5):
                for overlap in ("normal", "heavy"):
                    for repeat in range(args.repeats):
                        for route in ("concrete", "bounded"):
                            cmd = [sys.executable, __file__, "--worker", route, "--size", str(size),
                                   "--holes", str(holes), "--street", str(street), "--overlap", overlap,
                                   "--budget", str(args.budget), "--seed", str(args.seed)]
                            if args.profile:
                                cmd.append("--profile")
                            record = json.loads(subprocess.check_output(cmd, text=True))
                            record["repeat"] = repeat
                            trials.append(record)
    report = {"schema": "bounded-omaha-comparison/v1", "source_sha": args.source_sha,
                      "wheel_sha256": hashlib.sha256(args.wheel.read_bytes()).hexdigest() if args.wheel else None,
                      "extension_sha256": hashlib.sha256(Path(pypokereval.__file__).read_bytes()).hexdigest(),
                      "python": platform.python_version(), "platform": platform.platform(),
                      "notes": ["Each route runs in a fresh process. Route time includes Python conversion.",
                                "Concrete calls return integer thousandths. Both routes use the same synthetic ranges.",
                                "Repeated seeds measure timing variability. Sampling streams differ between routes.",
                                "Optional native profiling uses process CPU clock and runs separately from wall timing."],
                      "trials": trials}
    print_report(report)


def print_report(report):
    """Keep one trial per line for readable evidence diffs."""
    header = {k: v for k, v in report.items() if k != "trials"}
    print(json.dumps(header, indent=2, allow_nan=False)[:-2] + ',\n  "trials": [')
    print(",\n".join("    " + json.dumps(t, separators=(",", ":"), allow_nan=False)
                     for t in report["trials"]))
    print("  ]\n}")


if __name__ == "__main__":
    main()
