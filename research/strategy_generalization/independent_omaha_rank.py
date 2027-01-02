"""Independent five-card rank oracle for bounded PLO4 policy audits."""

from collections import Counter
from functools import lru_cache
from itertools import combinations

RANKS = "23456789TJQKA"
SUITS = "cdhs"


def five_card_rank(cards):
    if len(cards) != 5 or len(set(cards)) != 5 or any(
        len(c) != 2 or c[0] not in RANKS or c[1] not in SUITS for c in cards
    ):
        raise ValueError("expected five distinct cards")
    ranks = sorted((RANKS.index(c[0]) + 2 for c in cards), reverse=True)
    counts = Counter(ranks)
    groups = sorted(((count, rank) for rank, count in counts.items()), reverse=True)
    flush = len({c[1] for c in cards}) == 1
    straight = 0
    if len(counts) == 5:
        if ranks[0] - ranks[4] == 4:
            straight = ranks[0]
        elif ranks == [14, 5, 4, 3, 2]:
            straight = 5
    if flush and straight:
        return (8, straight)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if [n for n, _ in groups] == [3, 2]:
        return (6, groups[0][1], groups[1][1])
    if flush:
        return (5, *ranks)
    if straight:
        return (4, straight)
    if groups[0][0] == 3:
        return (3, *(rank for _, rank in groups))
    if groups[0][0] == groups[1][0] == 2:
        return (2, *(rank for _, rank in groups))
    if groups[0][0] == 2:
        return (1, *(rank for _, rank in groups))
    return (0, *ranks)


@lru_cache(maxsize=4096)
def _omaha_rank(hole, board):
    if len(hole) != 4 or len(board) != 5 or len(set(hole + board)) != 9:
        raise ValueError("expected four private and five distinct board cards")
    return max(five_card_rank(private + public)
               for private in combinations(hole, 2) for public in combinations(board, 3))


def omaha_rank(hole, board):
    return _omaha_rank(tuple(hole), tuple(board))
