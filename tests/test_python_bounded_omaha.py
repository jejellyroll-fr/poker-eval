"""Independent checks for bounded weighted Omaha sampling."""
from fractions import Fraction
from functools import lru_cache
from itertools import combinations, product
import math
import unittest

from pokereval import PokerEval
from plo4_blocked_oracle import five

RANKS = "23456789TJQKA"
DECK = set(r + s for r in RANKS for s in "cdhs")


@lru_cache(None)
def rank_hand(hand, board, hilo):
    high, low = None, None
    for hole in combinations(hand, 2):
        for public in combinations(board, 3):
            cards = hole + public
            value = five(cards)
            high = value if high is None or value > high else high
            ranks = {1 if c[0] == "A" else RANKS.index(c[0]) + 2 for c in cards}
            if hilo and len(ranks) == 5 and max(ranks) <= 8:
                value = tuple(sorted(ranks, reverse=True))
                low = value if low is None or value < low else low
    return high, low


def exact(ranges, board, dead, hilo):
    totals = [Fraction(0)] * len(ranges)
    mass = Fraction(0)
    for assignment in product(*ranges):
        hands = [tuple(h) for h, _ in assignment]
        cards = tuple(board) + tuple(dead) + sum(hands, ())
        if len(set(cards)) != len(cards):
            continue
        weight = math.prod(Fraction(w) for _, w in assignment)
        runouts = list(combinations(sorted(DECK - set(cards)), 5 - len(board)))
        for runout in runouts:
            values = [rank_hand(h, tuple(board) + runout, hilo) for h in hands]
            best = max(v[0] for v in values)
            high = [i for i, v in enumerate(values) if v[0] == best]
            lows = [v[1] for v in values if v[1] is not None]
            low = [i for i, v in enumerate(values) if lows and v[1] == min(lows)]
            for i in high:
                totals[i] += weight * Fraction(1, (2 if low else 1) * len(high) * len(runouts))
            for i in low:
                totals[i] += weight * Fraction(1, 2 * len(low) * len(runouts))
        if runouts:
            mass += weight
    return [float(v / mass) for v in totals]


class BoundedOmaha(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()

    def test_weighted_blocked_turn_and_river(self):
        board = ("2c", "3d", "4h", "Ks")
        dead = ("Tc", "Th")
        pockets = (("As", "5s", "9c", "9d", "7c", "6c"),
                   ("Kc", "Kh", "Qc", "Qh", "Jc", "Jh"),
                   ("Ad", "5d", "8c", "8d", "7h", "6h"),
                   ("As", "6s", "Tc", "Td", "Jd", "Qd"))
        for game, n, hilo in (("omaha", 4, False), ("omaha8", 4, True),
                              ("omaha5", 5, False), ("omaha85", 5, True),
                              ("omaha6", 6, False), ("omaha86", 6, True)):
            with self.subTest(game=game):
                # The fourth pocket is dead-card blocked at four cards.
                ranges = [[(pockets[0][:n], 2), (pockets[3][:n], 1),
                           (("Ac", "2s", "Qd", "Td", "7d", "6d")[:n], 4)],
                          [(pockets[1][:n], 1)], [(pockets[2][:n], 3)]]
                expected = exact(ranges, board, dead, hilo)
                for seed in (89, 177, 7351):
                    result = self.pe.sample_weighted_omaha(
                        game, ranges, board, dead, samples=12000, seed=seed)
                    self.assertEqual(result["status"], "complete")
                    self.assertEqual(result["samples"], 12000)
                    self.assertEqual(result["attempts"], result["samples"] + result["rejected"])
                    self.assertAlmostEqual(sum(result["equity"]), 1., places=10)
                    for i, share in enumerate(expected):
                        self.assertAlmostEqual(result["equity"][i], share, delta=.025)
                        self.assertGreaterEqual(result["stderr"][i], 0.)

    def test_quartering_and_last_card(self):
        board = "2c3d4hKsKd"
        hands = ("As5s9c9d7c6c", "KcKhQcQhJcJh", "Ad5d8c8d7h6h")
        for game, n in (("omaha8", 4), ("omaha85", 5), ("omaha86", 6)):
            ranges = [[(h[:2*n], 1)] for h in hands]
            result = self.pe.sample_weighted_omaha(game, ranges, board, samples=20)
            self.assertEqual(result["equity"], [.25, .5, .25])
        for game, hero in (("omaha85", "9c9dJsAs5s"), ("omaha86", "9c9dJsTcAs5s")):
            villain = hands[1][:len(hero)]
            good = self.pe.sample_weighted_omaha(game, [[(hero, 1)], [(villain, 1)]], board, samples=20)
            bad = self.pe.sample_weighted_omaha(game, [[(hero[:-2] + "Qs", 1)], [(villain, 1)]],
                                                 board, samples=20)
            self.assertEqual(good["equity"], [.5, .5])
            self.assertEqual(bad["equity"], [0., 1.])

    def test_budget_reproducibility_and_invalid(self):
        pe = self.pe.sample_weighted_omaha
        ranges = [[("AsKsQhJh", 1)], [("AsKdQcJc", 1)]]
        a = pe("omaha", ranges, samples=10, max_attempts=30, seed=7)
        self.assertEqual(a["status"], "attempt_limit")
        self.assertEqual((a["samples"], a["attempts"], a["rejected"]), (0, 30, 30))
        self.assertEqual(a["equity"], [None, None])
        ranges[1] = [("AdKdQcJc", 2), ("AcKhQdJd", 1)]
        a = pe("omaha", ranges, "2c3d8hKsKd".replace("Ks", "Ts"), samples=100, seed=7)
        self.assertEqual(a, pe("omaha", ranges, "2c3d8hTsKd", samples=100, seed=7))
        profiled = pe("omaha", ranges, "2c3d8hTsKd", samples=100, seed=7, profile=True)
        timings = profiled.pop("profile_seconds")
        self.assertEqual(a, profiled)
        self.assertTrue(all(v >= 0 for v in timings.values()))
        for bad in ([("AsAsQhJh", 1)], [("AsKsQh", 1)], [("AsKsQhJh", -1)],
                    [("AsKsQhJh", float("nan"))], [("AsKsQhJh", 0)],
                    [("AsKsQhJh", 1), ("JhQhKsAs", 2)]):
            with self.assertRaises((ValueError, OverflowError)):
                pe("omaha", [bad, [("AdKdQcJc", 1)]], samples=10)
        with self.assertRaises(ValueError):
            pe("omaha", ranges, board="2c2c", samples=10)
        with self.assertRaises(ValueError):
            pe("omaha", ranges, board="2c", dead="2c", samples=10)
        with self.assertRaises(ValueError):
            pe("omaha", ranges, samples=10, max_attempts=9)
        with self.assertRaises(ValueError):
            pe("holdem", ranges, samples=10)


if __name__ == "__main__":
    unittest.main()
