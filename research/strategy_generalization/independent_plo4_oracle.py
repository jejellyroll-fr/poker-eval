"""Small transparent reference evaluator for bounded PLO4 verification.

This module intentionally has no dependency on the repository Omaha ranker.
Ranks are lexicographic tuples: category (0 high card through 8 straight
flush), followed by category-specific kickers.
"""
from __future__ import annotations

from collections import Counter
from itertools import combinations

RANKS = "23456789TJQKA"


def _five(cards: tuple[str, ...]) -> tuple[int, ...]:
    if len(cards) != 5 or len(set(cards)) != 5:
        raise ValueError("five distinct cards required")
    values = sorted((RANKS.index(card[0].upper()) for card in cards), reverse=True)
    counts = Counter(values)
    groups = sorted(((count, rank) for rank, count in counts.items()), reverse=True)
    flush = len({card[1].lower() for card in cards}) == 1
    distinct = sorted(counts, reverse=True)
    straight_high = distinct[0] if len(distinct) == 5 and distinct[0] - distinct[-1] == 4 else 0
    if distinct == [12, 3, 2, 1, 0]:
        straight_high = 3
    if flush and straight_high:
        return (8, straight_high)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if [g[0] for g in groups] == [3, 2]:
        return (6, groups[0][1], groups[1][1])
    if flush:
        return (5, *values)
    if straight_high:
        return (4, straight_high)
    if groups[0][0] == 3:
        kickers = sorted((rank for rank, count in counts.items() if count == 1), reverse=True)
        return (3, groups[0][1], *kickers)
    pairs = sorted((rank for rank, count in counts.items() if count == 2), reverse=True)
    if len(pairs) == 2:
        kicker = next(rank for rank, count in counts.items() if count == 1)
        return (2, *pairs, kicker)
    if len(pairs) == 1:
        kickers = sorted((rank for rank, count in counts.items() if count == 1), reverse=True)
        return (1, pairs[0], *kickers)
    return (0, *values)


def plo4_rank(hole: tuple[str, ...] | list[str], board: tuple[str, ...] | list[str]) -> tuple[int, ...]:
    """Best rank from exactly two of four hole cards and three board cards."""
    if len(hole) != 4 or len(board) != 5:
        raise ValueError("PLO4 requires four private and five public cards")
    all_cards = tuple(hole) + tuple(board)
    if len(set(all_cards)) != 9:
        raise ValueError("private and public cards must be distinct")
    return max(_five(tuple(h) + tuple(b)) for h in combinations(hole, 2)
               for b in combinations(board, 3))


def showdown_payoff(rank0: tuple[int, ...], rank1: tuple[int, ...], pot: float,
                    invested0: float, invested1: float) -> tuple[float, float]:
    if rank0 > rank1:
        return pot - invested0, -invested1
    if rank1 > rank0:
        return -invested0, pot - invested1
    return pot * 0.5 - invested0, pot * 0.5 - invested1


def compatible(hole0: tuple[str, ...], hole1: tuple[str, ...], board: tuple[str, ...]) -> bool:
    return not (set(hole0) & set(hole1) or set(hole0) & set(board) or set(hole1) & set(board))
