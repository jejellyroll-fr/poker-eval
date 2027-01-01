"""Exercise the compiled extension's two 2-7 draw routes and their aliases."""
from collections import Counter
import math
import random
import unittest

try:
    from pokereval import PokerEval
except ImportError:
    import os
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bindings", "python"))
    from pokereval import PokerEval


GAMES = ("lowball27", "l27", "27_triple_draw", "27td")
DECK = tuple(r + s for r in "23456789TJQKA" for s in "cdhs")


def key27(cards):
    """Independent five-card key, smallest wins, with aces always high."""
    ranks = ["23456789TJQKA".index(c[0]) + 2 for c in cards]
    counts = Counter(ranks)
    ordered = tuple(sorted(counts, key=lambda r: (counts[r], r), reverse=True))
    shape = tuple(sorted(counts.values(), reverse=True))
    flush = len({c[1] for c in cards}) == 1
    straight = len(counts) == 5 and max(ranks) - min(ranks) == 4
    if straight and flush:
        return 8, (max(ranks),)
    if shape == (4, 1):
        return 7, ordered
    if shape == (3, 2):
        return 6, ordered
    if flush:
        return 5, ordered
    if straight:
        return 4, (max(ranks),)
    if shape == (3, 1, 1):
        return 3, ordered
    if shape == (2, 2, 1):
        return 2, ordered
    if shape == (2, 1, 1, 1):
        return 1, ordered
    return 0, ordered


def winners_for(hands):
    keys = [key27(hand) for hand in hands]
    return [i for i, key in enumerate(keys) if key == min(keys)]


class Low27RoutingTest(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()

    def test_complete_hands_and_seats(self):
        pair = ["Kc", "Kd", "3h", "4s", "6s"]
        wheel = ["As", "2d", "3c", "4h", "5s"]
        suited = ["As", "2s", "3s", "4s", "5s"]
        suited_pair = ["Kc", "Kd", "3h", "4c", "6s"]
        for hand, opponent, winner in ((wheel, pair, 0), (suited, suited_pair, 1)):
            self.assertEqual(key27(hand)[0], 0 if winner == 0 else 5)
            for game in GAMES:
                for hands, expected in (([hand, opponent], winner), ([opponent, hand], 1 - winner)):
                    with self.subTest(game=game, hands=hands):
                        self.assertEqual(self.pe.winners(game=game, pockets=hands, board=[])["low"], [expected])
                        result = self.pe.poker_eval(game=game, pockets=hands, board=[])
                        self.assertEqual(result["info"], (1, 1, 0))
                        self.assertEqual(result["eval"][expected]["winlo"], 1)
                        self.assertEqual(result["eval"][1 - expected]["loselo"], 1)
        # Standard high retains the wheel as a straight.
        self.assertEqual(self.pe.winners(game="5draw_std", pockets=[wheel, pair], board=[])["hi"], [0])

    def test_seeded_complete_hands(self):
        rng = random.Random(756)
        for _ in range(150):
            cards = rng.sample(DECK, 15)
            hands = [cards[i:i + 5] for i in range(0, 15, 5)]
            expected = winners_for(hands)
            for game in GAMES:
                with self.subTest(game=game, hands=hands):
                    self.assertEqual(self.pe.winners(game=game, pockets=hands, board=[])["low"], expected)

    def test_exhaustive_and_sampling_respect_dead_and_unknown(self):
        first = ["As", "2d", "3c", "4h"]
        second = ["Kc", "Kd", "3h", "4s", "6s"]
        available = ["5s", "Ac", "2c", "4d"]
        dead = [c for c in DECK if c not in first + second + available]
        # Enumerating one unknown produces one sample for each available card.
        outcomes = [winners_for([first + [c], second]) for c in available]
        wins = sum(0 in w and len(w) == 1 for w in outcomes)
        ties = sum(len(w) == 2 for w in outcomes)
        p = wins / len(outcomes)
        iterations = 25000
        # Six binomial standard deviations, chosen before sampling.
        tolerance = 6 * math.sqrt(iterations * p * (1 - p))
        for game in GAMES:
            for unknown in (first + ["__"], first + [255], first):
                args = dict(game=game, pockets=[unknown, second], board=[], dead=dead)
                exact = self.pe.poker_eval(**args)
                self.assertEqual(exact["info"][0], len(available))
                self.assertEqual(exact["eval"][0]["winlo"], wins)
                self.assertEqual(exact["eval"][0]["tielo"], ties)
                sampled = self.pe.poker_eval(**args, iterations=iterations, seed=756)
                self.assertEqual(sampled["info"][0], iterations)
                self.assertLessEqual(abs(sampled["eval"][0]["winlo"] - iterations * p), tolerance)
                self.assertEqual(sampled, self.pe.poker_eval(**args, iterations=iterations, seed=756))

    def test_invalid_inputs(self):
        hand = ["As", "2d", "3c", "4h", "5s"]
        for game in GAMES:
            for pockets, board, dead in (
                ([hand + ["6d"]], [], []),
                ([hand], ["Kh"], []),
                ([hand, ["As", "Kc", "Kd", "3h", "6s"]], [], []),
                ([["As", "As", "3c", "4h", "5s"]], [], []),
                ([hand], [], ["As"]),
                ([hand], [], ["__"]),
                ([["As", "2d", "3c", "4h", 52]], [], []),
                ([["As", "2d", "3c", "4h", -1]], [], []),
                ([["As", "2d", "3c", "4h", 2**64]], [], []),
                ([hand] * 13, [], []),
            ):
                with self.subTest(game=game, pockets=pockets, board=board, dead=dead):
                    with self.assertRaises((ValueError, TypeError, RuntimeError, OverflowError)):
                        self.pe.poker_eval(game=game, pockets=pockets, board=board, dead=dead)


if __name__ == "__main__":
    unittest.main()
