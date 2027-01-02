"""Pineapple variants use the core dealing and showdown rules."""
import os
import sys
import unittest

sys.path.insert(0, os.environ.get("POKER_PYTHON_WRAPPER", "bindings/python"))
from pokereval import PokerEval


class PineappleTests(unittest.TestCase):
    def setUp(self):
        self.poker = PokerEval()
        self.board = ["2c", "4d", "7h", "9s", "Jc"]
        self.pockets = [["As", "Ad", "Kc"], ["Qs", "Qd", "Jh"]]

    def test_exact_and_seeded_routes(self):
        for game in ("pineapple", "pineapple8", "pineapple_crazy", "pineapple_lazy",
                     "pa", "pa8", "pacrazy", "palazy"):
            with self.subTest(game=game):
                result = self.poker.poker_eval(game=game, pockets=self.pockets, board=self.board)
                self.assertEqual([p["ev"] for p in result["eval"]], [1000, 0])
                args = dict(game=game, pockets=self.pockets, board=self.board[:3],
                            iterations=500, seed=17)
                self.assertEqual(self.poker.poker_eval(**args), self.poker.poker_eval(**args))

    def test_multiway_range_matches_explicit_showdown(self):
        pockets = [["As", "Ad", "Kc"], ["Qs", "Qd", "Jh"], ["Tc", "Td", "3h"]]
        for game in ("pineapple", "pineapple8", "pineapple_crazy", "pineapple_lazy"):
            with self.subTest(game=game):
                direct = self.poker.poker_eval(game=game, pockets=pockets, board=self.board)
                ranges = [["".join(pocket)] for pocket in pockets]
                result = self.poker.calculate_multiway_equity(
                    game, ranges, [1, 1, 1], board_card_strings=self.board)
                for expected, observed in zip(direct["eval"], result["players"]):
                    self.assertAlmostEqual(expected["ev"] / 1000, observed["equity"])

    def test_weighted_ranges_and_invalid_pockets(self):
        for game in ("pineapple", "pineapple8", "pineapple_crazy", "pineapple_lazy"):
            with self.subTest(game=game):
                result = self.poker.calculate_range_equity(
                    game, [["AsAdKc{25%}", "3c5d6h{75%}"], ["QsQdJh"]],
                    board_card_strings=self.board)
                # In Hi/Lo the 3c5d6h hand wins the low half with 2-3-4-5-7.
                expected = 0.625 if game == "pineapple8" else 0.25
                self.assertAlmostEqual(result["eval"][0]["ev"], expected)
                self.assertAlmostEqual(result["eval"][1]["ev"], 1 - expected)
                with self.assertRaises(ValueError):
                    self.poker.calculate_range_equity(
                        game, [["AsAd"], ["QsQdJh"]], board_card_strings=self.board)


if __name__ == "__main__":
    unittest.main()
