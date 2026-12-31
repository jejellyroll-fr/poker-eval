"""Sparse three-player high-only payoff experiment (#358).

Ranks are supplied by a caller's exact evaluator. Outputs are unnormalized
counterfactual masses and utilities for each hero hand.
"""
from dataclasses import dataclass
from fractions import Fraction
import math

@dataclass(frozen=True)
class Hand:
    mask: int
    weight: object
    rank: object

class SupportLimit(ValueError):
    """The sparse moment map exceeded the caller's explicit support cap."""

def subsets(mask):
    s = mask
    while True:
        yield s
        if not s:
            break
        s = (s-1) & mask

def finite_number(x):
    return type(x) in (int, Fraction) or (type(x) is float and math.isfinite(x))

def validate(ranges, board):
    if type(board) is not int or board < 0 or len(ranges) != 3:
        raise ValueError("three ranges and a nonnegative board mask required")
    width = None
    rank_kind = None
    for hands in ranges:
        seen = set()
        for h in hands:
            if type(h.mask) is not int or h.mask <= 0 or h.mask & board:
                raise ValueError("invalid or board-blocked hand")
            if width is None:
                width = h.mask.bit_count()
            if h.mask.bit_count() != width or width > 6 or h.mask in seen:
                raise ValueError("inconsistent width or duplicate hand")
            if not finite_number(h.weight) or h.weight < 0:
                raise ValueError("invalid weight")
            rank = h.rank if isinstance(h.rank, tuple) else (h.rank,)
            kind = isinstance(h.rank, tuple)
            if rank_kind is None:
                rank_kind = kind
            if kind != rank_kind or not rank or any(
                    not finite_number(x)
                    for x in rank):
                raise ValueError("invalid or inconsistent rank")
            seen.add(h.mask)
    return width

def relation(other, hero):
    return 0 if other < hero else 1 if other == hero else 2

def share(b, c):
    return 0 if b == 2 or c == 2 else Fraction(1, 1 + (b == 1) + (c == 1))

def moments(hands, hero, cap):
    result = {}
    for hand in hands:
        if hand.mask & hero.mask or not hand.weight:
            continue
        category = relation(hand.rank, hero.rank)
        for subset in subsets(hand.mask):
            if subset not in result:
                if len(result) >= cap:
                    raise SupportLimit("moment support exceeds cap")
                result[subset] = [[], [], []]
            result[subset][category].append(hand.weight)
    return {key: [math.fsum(cell) if any(type(x) is float for x in cell) else sum(cell)
                  for cell in row] for key, row in result.items()}

def sparse(ranges, board=0, pot=1, invested=0, cap=1000000, diagnostics=None):
    """Return mass, hero share mass and net utility mass for each hero.

    The inclusion-exclusion sign is over subsets shared by both opponents.
    A cap failure is explicit; callers may choose the direct oracle. Floating
    point cells with severe cancellation use the direct walk for that hero.
    """
    validate(ranges, board)
    if type(cap) is not int or cap < 1:
        raise ValueError("positive support cap required")
    out, peak, fallbacks = [], 0, 0
    exact = all(not isinstance(h.weight, float) for r in ranges for h in r)
    for hero in ranges[0]:
        try:
            b = moments(ranges[1], hero, cap)
            c = moments(ranges[2], hero, cap)
        except OverflowError:
            exact_ranges = [[Hand(h.mask, Fraction(h.weight), h.rank) for h in r] for r in ranges]
            out.extend(direct(([hero], exact_ranges[1], exact_ranges[2]), board, pot, invested))
            fallbacks += 1
            continue
        peak = max(peak, len(b) + len(c))
        common = b.keys() & c.keys()
        def terms(i, j):
            for subset in common:
                sign = -1 if subset.bit_count() % 2 else 1
                yield sign * b[subset][i] * c[subset][j]
        add = sum if exact else math.fsum
        cells = []
        unstable = False
        for i in range(3):
            row = []
            for j in range(3):
                if exact:
                    value = sum(terms(i, j))
                else:
                    values = list(terms(i, j))
                    try:
                        value = math.fsum(values)
                        magnitude = math.fsum(abs(x) for x in values)
                    except (OverflowError, ValueError):
                        unstable = True
                        value = magnitude = 0
                    unstable |= magnitude > 0 and abs(value) <= 1e-12 * magnitude
                row.append(value)
            cells.append(row)
        if unstable:
            exact_ranges = [[Hand(h.mask, Fraction(h.weight), h.rank) for h in r] for r in ranges]
            out.extend(direct(([hero], exact_ranges[1], exact_ranges[2]), board, pot, invested))
            fallbacks += 1
            continue
        try:
            mass = add(x for row in cells for x in row)
            win = add(cells[i][j] * share(i, j) for i in range(3) for j in range(3))
        except (OverflowError, ValueError):
            exact_ranges = [[Hand(h.mask, Fraction(h.weight), h.rank) for h in r] for r in ranges]
            out.extend(direct(([hero], exact_ranges[1], exact_ranges[2]), board, pot, invested))
            fallbacks += 1
            continue
        out.append((mass, win, pot*win - invested*mass))
    if diagnostics is not None:
        diagnostics["direct_fallback_heroes"] = fallbacks
    return out, peak

def direct(ranges, board=0, pot=1, invested=0):
    """Independent exhaustive legal triples, including split ties."""
    validate(ranges, board)
    out = []
    for hero in ranges[0]:
        mass = win = 0
        for b in ranges[1]:
            if b.mask & hero.mask:
                continue
            for c in ranges[2]:
                if c.mask & (hero.mask | b.mask):
                    continue
                w = b.weight * c.weight
                mass += w
                if b.rank <= hero.rank and c.rank <= hero.rank:
                    win += w * Fraction(1, 1 + (b.rank == hero.rank) + (c.rank == hero.rank))
        out.append((mass, win, pot*win - invested*mass))
    return out
