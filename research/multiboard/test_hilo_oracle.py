"""Exhaustive reduced-deck PLO8 comparison against a separate chip oracle."""
from collections import Counter
from itertools import combinations, permutations
import unittest

from showdown import showdown


def five_high(cards):
    ranks = [int("23456789TJQKA".index(c[0])) + 2 for c in cards]
    counts = Counter(ranks)
    ordered = sorted(counts, key=lambda r: (counts[r], r), reverse=True)
    distinct = sorted(counts)
    straight = 0
    if len(distinct) == 5:
        if distinct[-1] - distinct[0] == 4:
            straight = distinct[-1]
        elif distinct == [2, 3, 4, 5, 14]:
            straight = 5
    flush = len({c[1] for c in cards}) == 1
    multiplicities = sorted(counts.values(), reverse=True)
    if flush and straight:
        return (8, straight)
    if multiplicities == [4, 1]:
        return (7, *ordered)
    if multiplicities == [3, 2]:
        return (6, *ordered)
    if flush:
        return (5, *sorted(ranks, reverse=True))
    if straight:
        return (4, straight)
    category = {(3, 1, 1): 3, (2, 2, 1): 2, (2, 1, 1, 1): 1,
                (1, 1, 1, 1, 1): 0}[tuple(multiplicities)]
    return (category, *ordered)


def scores(hole, board):
    high, low = [], []
    for pair in combinations(hole, 2):
        for triple in combinations(board, 3):
            cards = pair + triple
            high.append(five_high(cards))
            ranks = {("23456789TJQKA".index(c[0]) + 2) % 14 or 14 for c in cards}
            # Aces are low in the qualifying low hand.
            ranks = {1 if r == 14 else r for r in ranks}
            if len(ranks) == 5 and max(ranks) <= 8:
                low.append(tuple(sorted(ranks, reverse=True)))
    return max(high), min(low) if low else None


def oracle(private, boards, contributions, button):
    n = len(private)
    evaluated = [[scores(hole, board) for hole in private] for board in boards]
    awards = [0] * n
    flags = set()
    previous = 0
    for level in sorted(set(contributions) - {0}):
        eligible = [p for p in range(n) if contributions[p] >= level]
        amount = (level - previous) * len(eligible)
        previous = level
        if len(eligible) == 1:
            awards[eligible[0]] += amount
            continue
        for board, values in enumerate(evaluated):
            high = max(values[p][0] for p in eligible)
            high_winners = [p for p in eligible if values[p][0] == high]
            low = min((values[p][1] for p in eligible if values[p][1] is not None), default=None)
            low_winners = [p for p in eligible if low is not None and values[p][1] == low]
            if not low_winners:
                flags.add("no-low")
            if len(low_winners) > 1:
                flags.add("low-tie")
            if len(high_winners) == len(low_winners) == 1 and high_winners == low_winners:
                flags.add("scoop")
            # Allocate each chip independently using the declared board,
            # high/low and clockwise priority rules.
            for chip in range(amount):
                if chip % len(boards) != board:
                    continue
                board_chip = chip // len(boards)
                winners = (low_winners if low_winners and board_chip % 2 else high_winners)
                half_chip = board_chip // 2 if low_winners else board_chip
                clockwise = sorted(winners, key=lambda p: (p - button - 1) % n)
                awards[clockwise[half_chip % len(clockwise)]] += 1
    return awards, flags


class HiloOracleTests(unittest.TestCase):
    def test_all_ordered_reduced_deck_rivers(self):
        private = [["Ac", "2c", "Kh", "Qh"], ["Ad", "2d", "Ks", "Qs"],
                   ["3c", "4c", "Jc", "Tc"]]
        prefixes = [["3h", "4h", "5d", "9s"], ["Kd", "Jd", "9d", "Ts"]]
        rivers = ["6c", "7d", "8h", "Th", "As", "5s"]
        deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]
        seen = set()
        for first, second in permutations(rivers, 2):
            boards = [prefixes[0] + [first], prefixes[1] + [second]]
            for contributions in ([5, 8, 8], [8, 5, 8], [8, 8, 5]):
                for button in range(3):
                    expected, flags = oracle(private, boards, contributions, button)
                    result = showdown(deck, private, [], boards, contributions, [], button, "plo4_hilo8")
                    self.assertEqual(result["awards"], expected, (boards, contributions, button))
                    self.assertEqual(sum(result["awards"]), sum(contributions))
                    seen.update(flags)
        self.assertTrue({"no-low", "low-tie", "scoop"}.issubset(seen), seen)


if __name__ == "__main__":
    unittest.main()
