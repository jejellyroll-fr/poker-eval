"""Offline installed-wheel evidence for #796, using independent card enumeration."""
import argparse
from fractions import Fraction as F
from itertools import combinations, product
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research.node_lock_wave1.plo4 import DECK, rank5
from pokereval import PokerEval


def cards(text):
    return tuple(text[i:i+2] for i in range(0, len(text), 2))


def high(hole, board, omaha):
    if omaha:
        return max(rank5(tuple(sorted(h + b))) for h in combinations(hole, 2)
                   for b in combinations(board, 3))
    return max(rank5(tuple(sorted(h))) for h in combinations(hole + board, 5))


def low(hole, board):
    keys = []
    for h in combinations(hole, 2):
        for b in combinations(board, 3):
            ranks = ["A23456789TJQK".index(c[0]) + 1 for c in h + b]
            if len(set(ranks)) == 5 and max(ranks) <= 8:
                keys.append(tuple(sorted(ranks, reverse=True)))
    return min(keys) if keys else None


def shares(values, best=max):
    winner = best(values)
    return tuple(F(int(v == winner), values.count(winner)) for v in values)


def weighted_reference(omaha):
    board = cards("3h6d8c")
    ranges = ((cards("QsQc6s6h"),), (cards("AsAh7h5h"), cards("8d8s2c2s")),
              (cards("AsKsJdTd"), cards("AdKc9h7s")))
    result, total, counts = [F(0)] * 3, F(0), []
    for indices in product(*(range(len(r)) for r in ranges)):
        hands = tuple(ranges[p][i] if omaha else ranges[p][i][:2] for p, i in enumerate(indices))
        used = set(board + sum(hands, ()))
        if len(used) != 3 + sum(map(len, hands)):
            continue
        weight = (1, 2)[indices[1]] * (1, 2)[indices[2]]
        count = 0
        for tail in combinations((c for c in DECK if c not in used), 2):
            values = [high(h, board + tail, omaha) for h in hands]
            for p, share in enumerate(shares(values)):
                result[p] += weight * share
            count += 1
        counts.append(count)
        total += weight * count
    return [v / total for v in result], counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-iterations", type=int, default=40000)
    args = parser.parse_args()
    if args.sample_iterations < 1:
        parser.error("sample iterations must be positive")
    import pokereval, pypokereval
    api = PokerEval()
    report = {"schema": "pe-stabilization-probe/v1", "python": sys.version,
              "wrapper": pokereval.__file__, "extension": pypokereval.__file__,
              "weighted": {}, "routes": {}}
    board = list(cards("3h6d8c"))
    ranges = [["QsQc6s6h"], ["AsAh7h5h{1}", "8d8s2c2s{2}"],
              ["AsKsJdTd{1}", "AdKc9h7s{2}"]]
    for game, omaha in (("omaha", True), ("holdem", False)):
        expected, counts = weighted_reference(omaha)
        reference = (F(599, 2664), F(319, 592), F(1259, 5328)) if omaha else (
            F(27, 301), F(1095, 1204), F(1, 1204))
        if tuple(expected) != reference or counts != [666 if omaha else 903] * 3:
            raise AssertionError(f"{game} independent reference changed")
        hands = ranges if omaha else [["QsQc"], ["AsAh{1}", "8d8s{2}"], ["AsKs{1}", "AdKc{2}"]]
        exact = api.calculate_multiway_equity(game, hands, [100.] * 3,
            board_card_strings=board, use_montecarlo=False)
        exact_shares = [p["equity"] for p in exact["players"]]
        if any(abs(x - float(y)) > 1e-10 for x, y in zip(exact_shares, expected)):
            raise AssertionError(f"{game} exact shares disagree with independent enumeration")
        # Union bound for 18 seat/game/seed comparisons at alpha=0.001.
        tolerance = math.sqrt(math.log(36 / .001) / (2 * args.sample_iterations))
        samples = []
        for seed in (89, 190, 291):
            output = api.calculate_multiway_equity(game, hands, [100.] * 3,
                board_card_strings=board, use_montecarlo=True, iterations=args.sample_iterations, seed=seed)
            observed = [p["equity"] for p in output["players"]]
            if any(abs(x - float(y)) > tolerance for x, y in zip(observed, expected)):
                raise AssertionError(f"{game} sample {seed} exceeds declared tolerance")
            samples.append({"seed": seed, "equity": observed})
        report["weighted"][game] = {"reference": list(map(str, expected)), "runouts_per_assignment": counts,
                                     "exact": exact_shares, "samples": samples,
                                     "iterations": args.sample_iterations, "sample_tolerance": tolerance}
    board = list(cards("2c3d8hKsKd"))
    high_hands = (cards("Kh4cQsJs9hKc"), cards("8c8s9c9sTs4s"), cards("AdAh7s7d3hTc"))
    low_hands = (cards("As4cQsJs9h7c"), cards("Ad4h9c9sTs6h"), cards("KhKc7s7d3hTc"))
    for game, n, hilo in (("omaha", 4, False), ("omaha", 5, False), ("omaha", 6, False),
                          ("omaha8", 4, True), ("omaha8", 5, True), ("omaha8", 6, True),
                          ("omaha5", 5, False), ("omaha6", 6, False),
                          ("omaha85", 5, True), ("omaha86", 6, True),
                          ("omaha5_8", 5, True), ("omaha6_8", 6, True)):
        hands = tuple(h[:n] for h in (low_hands if hilo else high_hands))
        hi = shares([high(h, tuple(board), True) for h in hands])
        lows = [low(h, tuple(board)) for h in hands] if hilo else [None] * 3
        expected = list(hi)
        if any(v is not None for v in lows):
            low_share = shares([v if v is not None else (99,) for v in lows], min)
            expected = [(a + b) / 2 for a, b in zip(hi, low_share)]
        try:
            winners = api.winners(game=game, pockets=[list(h) for h in hands], board=board)
            result = api.poker_eval(game=game, pockets=[list(h) for h in hands], board=board)
            observed = [p["ev"] for p in result["eval"]]
            if any(abs(x / 1000 - float(y)) > .001 for x, y in zip(observed, expected)):
                raise AssertionError(f"{game}/{n} differs from independent showdown")
            report["routes"][f"{game}/{n}"] = {"winners": winners, "eval_ev": observed,
                "reference": list(map(str, expected)), "status": "evaluated"}
        except (RuntimeError, ValueError, TypeError) as error:
            if game in ("omaha", "omaha8"):
                raise
            report["routes"][f"{game}/{n}"] = {"status": "unsupported", "error": str(error),
                                              "reference": list(map(str, expected))}
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
