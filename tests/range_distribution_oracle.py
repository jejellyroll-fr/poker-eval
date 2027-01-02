"""Test-only independent oracle for range distribution categories.

Standard five-card high ranking is shared with the existing blocked PLO4
oracle. This adapter adds Short Deck ordering and independent low selection.
"""
from functools import lru_cache
from itertools import combinations

from plo4_blocked_oracle import five

RANKS = "23456789TJQKA"
HIGH = ("high_card", "pair", "two_pair", "trips", "straight", "flush",
        "full_house", "quads", "straight_flush")


@lru_cache(maxsize=131072)
def _five(cards, profile):
    value = five(cards)
    category = value[0]
    if not profile:
        return value, category
    ranks = {c[0] for c in cards}
    if ranks == set("A6789"):
        category = 8 if len({c[1] for c in cards}) == 1 else 4
        value = (category, 9)
    strength = [0, 1, 2, 4, 3, 6, 5, 7, 8] if profile.endswith("trips_first_v1") else [0, 1, 2, 3, 4, 6, 5, 7, 8]
    return (strength[category], *value[1:]), category


def classify(variant, profile, hand, board):
    if variant.startswith("plo"):
        candidates = ((*h, *b) for h in combinations(hand, 2) for b in combinations(board, 3))
    else:
        candidates = combinations((*hand, *board), 5)
    best = None
    category = None
    low = None
    hilo = variant.endswith("hi_lo_8")
    for candidate in candidates:
        value, made = _five(tuple(sorted(candidate)), profile)
        if best is None or value > best:
            best, category = value, made
        if hilo:
            ranks = {1 if c[0] == "A" else RANKS.index(c[0]) + 2 for c in candidate}
            if len(ranks) == 5 and max(ranks) <= 8:
                candidate_low = tuple(sorted(ranks, reverse=True))
                if low is None or candidate_low < low:
                    low = candidate_low
    return HIGH[category], (str(low[0]) if low else "no_low") if hilo else None
