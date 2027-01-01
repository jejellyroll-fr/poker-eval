"""Certify a suit-orbit abstraction on a bounded weighted PLO river game."""
import argparse
import hashlib
from itertools import combinations, product
import json
from pathlib import Path

from research.abstraction_eval import plo_river_lift as river
from research.abstraction_eval.matched_original_quality import original_gains

BOARD = ("2s", "7s", "Js", "Qs", "As")


def swap_card(card):
    return card[0] + {"d": "h", "h": "d"}.get(card[1], card[1])


def canonical(hand):
    return tuple(sorted(hand))


def swapped(hand):
    return canonical(map(swap_card, hand))


def fixture(size):
    if size not in (4, 5, 6):
        raise ValueError("unsupported hole-card count")
    base = [(("Ad", "Kh", "9d", "8h"), ("3d", "4h", "Td", "Jh")),
            (("5d", "6h", "8d", "9h"), ("Kd", "Th", "7d", "4h"))]
    hands = []
    for player, representatives in enumerate(base):
        extra = (("3c", "4c") if player == 0 else ("5c", "6c"))[:size-4]
        seat = []
        for hand in representatives:
            h = canonical(hand + extra)
            seat.extend((h, swapped(h)))
        hands.append(seat)
    return hands, [[1., 1., 2., 2.], [3., 3., 1., 1.]]


def orbit_map(hands, weights, board=BOARD):
    """Require a board-preserving involution and equal weights within each orbit."""
    if (len(board) != 5 or len(set(board)) != 5 or any(c not in river.DECK for c in board)
            or set(map(swap_card, board)) != set(board)) or len(hands) != 2 or len(weights) != 2:
        raise ValueError("board or ranges do not support the suit swap")
    widths = {len(hand) for seat in hands for hand in seat}
    if len(widths) != 1 or not widths.issubset({4, 5, 6}):
        raise ValueError("consistent PLO4/5/6 hands required")
    result = []
    for seat, prior in zip(hands, weights):
        if not seat or len(seat) != len(prior):
            raise ValueError("invalid weighted range")
        lookup = {canonical(h): i for i, h in enumerate(seat)}
        if len(lookup) != len(seat):
            raise ValueError("duplicate hand")
        representatives, buckets = {}, []
        for hand, weight in zip(seat, prior):
            if (len(set(hand)) != len(hand) or set(hand).intersection(board)
                    or any(c not in river.DECK for c in hand) or not 0 < weight < float("inf")):
                raise ValueError("invalid hand or weight")
            other = lookup.get(swapped(hand))
            if other is None or prior[other] != weight:
                raise ValueError("range is not closed under the weighted suit swap")
            key = min(canonical(hand), swapped(hand))
            buckets.append(representatives.setdefault(key, len(representatives)))
        result.append(buckets)
    return result


def make_deals(hands, weights, board=BOARD):
    orbit_map(hands, weights, board)
    scales = [max(seat) for seat in weights]
    weights = [[w / scale for w in seat] for seat, scale in zip(weights, scales)]
    def rank(hand):
        return max(river.rank5(tuple(sorted(h + b))) for h in combinations(hand, 2)
                   for b in combinations(board, 3))
    ranks = [[rank(h) for h in seat] for seat in hands]
    deals = []
    for i, j in product(range(len(hands[0])), range(len(hands[1]))):
        if set(hands[0][i]).intersection(hands[1][j]):
            continue
        a, b = ranks[0][i], ranks[1][j]
        deals.append((i, j, 1. if a > b else 0. if a < b else .5,
                      weights[0][i] * weights[1][j]))
    mass = sum(d[3] for d in deals)
    if not mass:
        raise ValueError("no compatible deals")
    return [(i, j, share, weight / mass) for i, j, share, weight in deals], ranks


def lift(profile, buckets, original):
    return [{(node, hand): profile[p][(node, buckets[p][hand])]
             for node in river.NODES[p] for hand in original[p]} for p in (0, 1)]


def compare_profile(deals, buckets, original, profile):
    lifted = lift(profile, buckets, original)
    abstract_value, abstract_gains = original_gains(deals, buckets, profile, river.plans(buckets))
    value, gains = original_gains(deals, original, lifted, river.plans(original))
    if abs(value - abstract_value) > 1e-8 or any(
            abs(a-b) > 1e-8 for a, b in zip(gains, abstract_gains)):
        raise ArithmeticError("suit-orbit lift changed value or best-response gains")
    return {"value_bb": value, "abstract_gains_bb": abstract_gains,
            "original_gains_bb": gains, "original_nashconv_bb": sum(gains)}


def run(size):
    import numpy as np
    hands, weights = fixture(size)
    buckets = orbit_map(hands, weights)
    original = [list(range(len(seat))) for seat in hands]
    deals, ranks = make_deals(hands, weights)
    # Check the joint distribution and payoff under the same global permutation.
    perm = [[{canonical(h): i for i, h in enumerate(seat)}[swapped(h)]
             for h in seat] for seat in hands]
    table = {(i, j): (share, w) for i, j, share, w in deals}
    for (i, j), (share, weight) in table.items():
        other = table.get((perm[0][i], perm[1][j]))
        if other is None or abs(other[0]-share) > 1e-12 or abs(other[1]-weight) > 1e-12:
            raise ArithmeticError("joint game is not invariant under suit swap")
    pure = river.plans(buckets)
    matrix = np.asarray([[river.matrix_value(deals, buckets, a, b, False)
                          for b in pure[1]] for a in pure[0]])
    x, y, value = river.equilibrium(matrix)
    converted = [river.behavior(v, pure[p], p, buckets, False) for p, v in enumerate((x, y))]
    equilibrium = compare_profile(deals, buckets, original, [c[0] for c in converted])
    if abs(equilibrium["value_bb"] - value) > 1e-8 or equilibrium["original_nashconv_bb"] > 1e-8:
        raise ArithmeticError("lifted equilibrium failed original-game verification")
    # A non-equilibrium symmetric policy also checks both unilateral deviations.
    profile = [{(node, b): (.2 if (i+b+p) % 2 else .8)
                for i, node in enumerate(river.NODES[p]) for b in set(buckets[p])}
               for p in (0, 1)]
    probe = compare_profile(deals, buckets, original, profile)
    spec = {"hole_cards": size, "board": BOARD, "hands": hands, "weights": weights,
            "buckets": buckets, "ranks": ranks, "pot_bb": 10, "bet_bb": 10,
            "sunk_bb": 5, "rake": 0}
    return {"specification": spec, "fixture_sha256": hashlib.sha256(
                json.dumps(spec, sort_keys=True).encode()).hexdigest(),
            "legal_deals": len(deals), "abstract_plan_counts": list(map(len, pure)),
            "original_plan_counts": list(map(len, river.plans(original))),
            "equilibrium": equilibrium, "symmetric_probe": probe}


def measure_variant(size, variant):
    """Measure an identical original game under each abstraction."""
    import time
    import tracemalloc
    import numpy as np

    if variant not in ("exact", "lossless_suit", "lossy_card", "action", "combined"):
        raise ValueError("unknown variant")
    tracemalloc.start()
    try:
        start = time.perf_counter()
        hands, weights = fixture(size)
        loaded = time.perf_counter()
        deals, ranks = make_deals(hands, weights)
        original = [list(range(len(seat))) for seat in hands]
        buckets = [list(b) for b in original]
        if variant == "lossless_suit":
            buckets = orbit_map(hands, weights)
        if variant in ("lossy_card", "combined"):
            for p in (0, 1):
                strongest = max(original[p], key=lambda i: ranks[p][i])
                buckets[p] = [int(i == strongest) for i in original[p]]
        restrict = variant in ("action", "combined")
        pure = river.plans(buckets, restrict)
        matrix = np.asarray([[river.matrix_value(deals, buckets, a, b, restrict)
                              for b in pure[1]] for a in pure[0]])
        prepared = time.perf_counter()
        x, y, value = river.equilibrium(matrix)
        solved = time.perf_counter()
        converted = [river.behavior(v, pure[p], p, buckets, restrict) for p, v in enumerate((x, y))]
        lifted = lift([c[0] for c in converted], buckets, original)
        actual, gains = original_gains(deals, original, lifted, river.plans(original))
        if abs(actual - value) > 1e-8:
            raise ArithmeticError("lifted value differs from matrix value")
        if variant in ("exact", "lossless_suit") and sum(gains) > 1e-8:
            raise ArithmeticError("lossless equilibrium failed original-game verification")
        verified = time.perf_counter()
        _, peak = tracemalloc.get_traced_memory()
        return {"hole_cards": size, "variant": variant, "legal_deals": len(deals),
                "bucket_counts": [len(set(b)) for b in buckets],
                "plan_counts": list(map(len, pure)), "value_bb": actual,
                "original_gains_bb": gains, "original_nashconv_bb": sum(gains),
                "load_seconds": loaded - start, "preprocessing_seconds": prepared - loaded,
                "solve_seconds": solved - prepared, "verification_seconds": verified - solved,
                "wall_seconds": verified - start, "traced_peak_bytes": peak,
                "matrix_bytes": matrix.nbytes}
    finally:
        tracemalloc.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = {"schema": "pe-plo-suit-orbit-quality/v1",
              "scope": "finite heads-up single-bet river; exact original responses",
              "symmetry": "global diamond/heart swap fixing the board",
              "cases": [run(size) for size in (4, 5, 6)],
              "memory_scope": "tracemalloc peak for Python-traced allocations; native solver memory may be excluded",
              "comparisons": [measure_variant(size, variant) for size in (4, 5, 6)
                              for variant in ("exact", "lossless_suit", "lossy_card", "action", "combined")]}
    with args.output.open("x") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
