"""Independent exact pot-share reference for explicit weighted pockets.

No poker-eval or FPDB calls. Cards use two-character rank/suit strings.
"""
from fractions import Fraction
from functools import lru_cache
from itertools import combinations, product
from math import lcm

from plo4_blocked_oracle import five

RANKS = "23456789TJQKA"
DECK = frozenset(r + s for r in RANKS for s in "cdhs")


@lru_cache(maxsize=250000)
def high5(cards):
    return five(cards)


@lru_cache(maxsize=250000)
def low5(cards):
    ranks = {1 if c[0] == "A" else RANKS.index(c[0]) + 2 for c in cards}
    return tuple(sorted(ranks, reverse=True)) if len(ranks) == 5 and max(ranks) <= 8 else None


@lru_cache(maxsize=100000)
def hand_ranks(hand, board, variant):
    if variant == "holdem":
        candidates = combinations(hand + board, 5)
    else:
        candidates = (h + b for h in combinations(hand, 2) for b in combinations(board, 3))
    high, low = None, None
    for cards in candidates:
        cards = tuple(sorted(cards))
        h = high5(cards)
        if high is None or h > high:
            high = h
        if variant in ("omaha8", "omaha85", "omaha86"):
            l = low5(cards)
            if l is not None and (low is None or l < low):
                low = l
    return high, low


def pot_units(hands, board, variant):
    """Integer units of a pot, split equally among tied winners."""
    values = [hand_ranks(tuple(sorted(h)), tuple(sorted(board)), variant) for h in hands]
    unit = 2 * lcm(*range(1, len(hands) + 1))
    high = max(v[0] for v in values)
    lows = [v[1] for v in values if v[1] is not None]
    hi = [i for i, v in enumerate(values) if v[0] == high]
    lo = [i for i, v in enumerate(values) if lows and v[1] == min(lows)]
    shares = [0] * len(hands)
    for i in hi:
        shares[i] += (unit // 2 if lo else unit) // len(hi)
    for i in lo:
        shares[i] += (unit // 2) // len(lo)
    assert sum(shares) == unit
    return shares, unit


def enumerate_shares(ranges, board, variant, dead=()):
    """Return exact fractions and per-assignment evidence.

    Each range contains (pocket, positive weight) pairs. Legal joint mass is
    proportional to the product of seat weights. Board runouts are uniform.
    """
    if len(ranges) < 2:
        raise ValueError("at least two seats required")
    if variant not in ("holdem", "omaha", "omaha8", "omaha5", "omaha85",
                       "omaha6", "omaha86"):
        raise ValueError("unsupported variant")
    size = 2 if variant == "holdem" else 5 if variant in ("omaha5", "omaha85") else 6 if variant in ("omaha6", "omaha86") else 4
    board, dead = tuple(board), tuple(dead)
    if len(board) > 5 or len(set(board + dead)) != len(board + dead) or not set(board + dead) <= DECK:
        raise ValueError("invalid board or dead cards")
    for seat in ranges:
        for hand, weight in seat:
            if len(hand) != size or len(set(hand)) != size or not set(hand) <= DECK or Fraction(weight) < 0:
                raise ValueError("invalid pocket or weight")
    totals = [Fraction(0) for _ in ranges]
    mass = Fraction(0)
    evidence = []
    for assignment in product(*ranges):
        hands = [tuple(h) for h, _ in assignment]
        weight = Fraction(1)
        for _, w in assignment:
            weight *= Fraction(w)
        cards = board + dead + tuple(c for h in hands for c in h)
        if not weight or len(set(cards)) != len(cards):
            continue
        remaining = sorted(DECK - set(cards))
        units = [0] * len(hands)
        count = 0
        for extra in combinations(remaining, 5 - len(board)):
            split, unit = pot_units(hands, board + extra, variant)
            for i, amount in enumerate(split):
                units[i] += amount
            count += 1
        if not count:
            continue
        shares = [Fraction(x, count * unit) for x in units]
        evidence.append({"weight": str(weight), "runouts": count,
                         "shares": [str(x) for x in shares]})
        for i, share in enumerate(shares):
            totals[i] += weight * share
        mass += weight
    if not mass:
        raise ValueError("no legal joint support")
    return [x / mass for x in totals], evidence
