import os
import sys
import unittest
import pypokereval

# CTest supplies the source wrapper and the built extension separately.
if os.environ.get("WAVE2_SOURCE_WRAPPER"):
    sys.path.insert(0, os.environ["WAVE2_SOURCE_WRAPPER"])

from pokereval import PokerEval


class ShortDeckProfiles(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()
        self.st = "short_deck_straight_first_v1"
        self.tr = "short_deck_trips_first_v1"

    def test_rank_and_capabilities(self):
        caps = self.pe.ranking_capabilities()["rules"]
        for rule in (self.st, self.tr):
            self.assertTrue(caps[rule]["operations"]["rank"])
            self.assertTrue(caps[rule]["operations"]["exact_equity"])
            self.assertEqual(self.pe.rank(rule, ["As", "Ks"])["status"], "insufficient_cards")
            wheel = self.pe.rank(rule, ["As", "6d", "7h", "8c", "9s"])
            six = self.pe.rank(rule, ["6s", "7d", "8h", "9c", "Ts"])
            self.assertGreater(six["value"], wheel["value"])
            self.assertEqual(len(wheel["cards"]), 5)
            flush = self.pe.rank(rule, ["As", "Ks", "Qs", "Js", "9s"])
            full = self.pe.rank(rule, ["Ah", "Ad", "Ac", "Kh", "Kd"])
            self.assertGreater(flush["value"], full["value"])
        trips = ["As", "Ad", "Ac", "Ks", "Qd", "9h", "8c"]
        straight = ["As", "6d", "7h", "8c", "9s", "Kd", "Qh"]
        self.assertGreater(self.pe.rank(self.tr, trips)["value"], self.pe.rank(self.tr, straight)["value"])
        self.assertLess(self.pe.rank(self.st, trips)["value"], self.pe.rank(self.st, straight)["value"])

    def test_reference_equities(self):
        cases = [
            (["As", "Ad"], ["Kc", "Ks"], ["6s", "7d", "9h"], (339, 24), (339, 16)),
            (["Ah", "Kh"], ["Qs", "Qd"], ["Jh", "Th", "6c"], (244, 0), (229, 0)),
            (["9c", "8c"], ["Ah", "Kd"], ["7c", "6d", "Kh"], (179, 0), (172, 0)),
        ]
        for hero, villain, board, st, tr in cases:
            for rule, (wins, ties) in ((self.st, st), (self.tr, tr)):
                with self.subTest(rule=rule, board=board):
                    r = self.pe.shortdeck_equity(rule, [hero, villain], board)
                    self.assertEqual(r["deals"], 406)
                    self.assertEqual(r["shares"][0], ((2*wins+ties)*1260, 406*2520))
                    self.assertEqual(sum(a for a, _ in r["shares"]), r["shares"][0][1])
                    swapped = self.pe.shortdeck_equity(rule, [villain, hero], board)
                    self.assertEqual(r["shares"], list(reversed(swapped["shares"])))

    def test_board_and_sampling(self):
        board = ["6s", "7d", "9h", "8c", "Ac"]
        r = self.pe.shortdeck_equity(self.tr, [["As", "Ad"], ["Kc", "Ks"]], board)
        self.assertEqual(r["shares"][0][0], r["shares"][0][1])
        players = [["As", "Ad"], ["Kc", "Ks"]]
        flop = board[:3]
        exact = self.pe.shortdeck_equity(self.tr, players, flop)
        mc = self.pe.shortdeck_equity(self.tr, players, flop, samples=100000, seed=7351)
        self.assertEqual(mc, self.pe.shortdeck_equity(self.tr, players, flop, samples=100000, seed=7351))
        fraction = lambda r: r["shares"][0][0] / r["shares"][0][1]
        # Six worst-case standard errors for 100,000 independent draws.
        self.assertLess(abs(fraction(mc)-fraction(exact)), 0.009487)

    def test_native_sampling_arguments(self):
        for samples, seed in ((2**64, 0), (0, -1), (False, 0), (0, True)):
            with self.assertRaises((TypeError, OverflowError)):
                pypokereval.shortdeck_equity_native(1, [[12, 25], [11, 24]], [], [], samples, seed)

    def test_invalid(self):
        for cards in (["2h", "As", "Ks", "Qs", "Js"], ["As"]*5, ["__"]*5):
            with self.assertRaises(ValueError):
                self.pe.rank(self.tr, cards)
        for players, board, dead in [
            ([["As", "Ad"], ["As", "Ks"]], [], []),
            ([["As", "Ad"], ["Kc", "Ks"]], ["As"], []),
            ([["As", "Ad"], ["Kc", "Ks"]], [], ["2h"]),
            ([["As"], ["Kc", "Ks"]], [], []),
        ]:
            with self.assertRaises(ValueError):
                self.pe.shortdeck_equity(self.tr, players, board, dead)
        with self.assertRaises(NotImplementedError):
            self.pe.shortdeck_equity("a5", [["As", "Ad"], ["Kc", "Ks"]])
        with self.assertRaises(NotImplementedError):
            self.pe.rank(self.tr, [], version=2)


if __name__ == "__main__":
    unittest.main()
