"""Independent bit-mask Omaha-high showdown oracle for bounded turn fixtures."""
from collections import Counter
from fractions import Fraction
from functools import lru_cache
from itertools import combinations, product

RANKS = "23456789TJQKA"
SUITS = "cdhs"
CARDS = {r + s: (i, j) for i, r in enumerate(RANKS) for j, s in enumerate(SUITS)}


@lru_cache(maxsize=200000)
def five_score(cards):
    """Encode a five-card rank as a category and five base-13 kickers."""
    if len(cards) != 5 or len(set(cards)) != 5 or any(c not in CARDS for c in cards):
        raise ValueError("five distinct cards required")
    ranks = [CARDS[c][0] for c in cards]
    counts = [0] * 13
    mask = 0
    for rank in ranks:
        counts[rank] += 1
        mask |= 1 << rank
    flush = len({CARDS[c][1] for c in cards}) == 1
    straight = -1
    for high in range(12, 3, -1):
        if mask == 31 << (high-4):
            straight = high
            break
    if mask == (1 << 12) | 15:
        straight = 3  # wheel, below six-high
    groups = sorted(((n, r) for r, n in enumerate(counts) if n), reverse=True)
    descending = sorted(ranks, reverse=True)
    if flush and straight >= 0:
        category, kickers = 8, [straight]
    elif groups[0][0] == 4:
        category, kickers = 7, [groups[0][1], groups[1][1]]
    elif [n for n, _ in groups] == [3, 2]:
        category, kickers = 6, [groups[0][1], groups[1][1]]
    elif flush:
        category, kickers = 5, descending
    elif straight >= 0:
        category, kickers = 4, [straight]
    elif groups[0][0] == 3:
        category, kickers = 3, [groups[0][1]] + sorted((r for n, r in groups if n == 1), reverse=True)
    elif groups[0][0] == groups[1][0] == 2:
        category, kickers = 2, [groups[0][1], groups[1][1], groups[2][1]]
    elif groups[0][0] == 2:
        category, kickers = 1, [groups[0][1]] + sorted((r for n, r in groups if n == 1), reverse=True)
    else:
        category, kickers = 0, descending
    score = category
    for rank in kickers + [0] * (5-len(kickers)):
        score = score * 13 + rank
    return score


@lru_cache(maxsize=10000)
def omaha_score(hole, board):
    if len(hole) not in (4, 5, 6) or len(board) != 5 or len(set(hole + board)) != len(hole) + 5:
        raise ValueError("invalid Omaha cards")
    return max(five_score(tuple(sorted(private + public)))
               for private in combinations(hole, 2) for public in combinations(board, 3))


def deals(spec):
    """Enumerate weighted compatible private pairs and ordered public cards."""
    hands, flop, turns, rivers = spec["hands"], tuple(spec["flop"]), spec["turns"], spec["rivers"]
    size = spec["hole_cards"]
    if (size not in (4, 5, 6) or len(hands) != 2 or len(flop) != 3 or len(set(flop)) != 3
            or any(c not in CARDS for c in (*flop, *turns, *rivers))
            or any(len(set(x)) != len(x) or set(x) & set(flop) for x in (turns, rivers))):
        raise ValueError("invalid public fixture")
    for seat in hands:
        if not seat or any(len(h) != size or len(set(h)) != size or set(h) & set(flop)
                           or any(c not in CARDS for c in h) for h in seat):
            raise ValueError("invalid private fixture")
    rows = []
    for i, j in product(range(len(hands[0])), range(len(hands[1]))):
        a, b = tuple(hands[0][i]), tuple(hands[1][j])
        if set(a) & set(b):
            continue
        dead = set(flop + a + b)
        legal_turns = [c for c in turns if c not in dead]
        if not legal_turns:
            raise ValueError("no legal turns")
        for turn in legal_turns:
            legal_rivers = [c for c in rivers if c not in dead and c != turn]
            if not legal_rivers:
                raise ValueError("no legal rivers")
            weight = (Fraction(str(spec["weights"][0][i])) * Fraction(str(spec["weights"][1][j]))
                      / len(legal_turns) / len(legal_rivers))
            if weight <= 0:
                raise ValueError("nonpositive private weight")
            for river in legal_rivers:
                board = flop + (turn, river)
                x, y = omaha_score(a, board), omaha_score(b, board)
                rows.append((i, j, turn, river, 1. if x > y else 0. if x < y else .5, weight))
    total = sum((r[5] for r in rows), Fraction())
    if not total:
        raise ValueError("no compatible deals")
    return [(*r[:5], float(r[5] / total)) for r in rows]


def category_counts():
    """Exhaustive five-card category counts, useful as an offline control."""
    counts = Counter()
    for hand in combinations(CARDS, 5):
        counts[five_score(hand) // (13 ** 5)] += 1
    return [counts[i] for i in range(9)]


def exhaustive_comparison():
    """Check every five-card hand against the training ranker and known counts."""
    from research.node_lock_wave1.plo4 import rank5
    counts, ordering = Counter(), {}
    for hand in combinations(CARDS, 5):
        score = five_score.__wrapped__(hand)
        reference = rank5.__wrapped__(tuple(sorted(hand)))
        counts[score // (13 ** 5)] += 1
        if score in ordering and ordering[score] != reference:
            raise ValueError("different reference ranks for one score")
        ordering[score] = reference
    expected = [1302540, 1098240, 123552, 54912, 10200, 5108, 3744, 624, 40]
    ordered = [ordering[k] for k in sorted(ordering)]
    if ([counts[i] for i in range(9)] != expected or len(ordered) != 7462
            or any(a >= b for a, b in zip(ordered, ordered[1:]))):
        raise ValueError("five-card category counts or rank ordering differs")
    return {"hands": sum(counts.values()), "distinct_ranks": len(ordered), "category_counts": expected}


if __name__ == "__main__":
    import json
    print(json.dumps(exhaustive_comparison(), indent=2))
