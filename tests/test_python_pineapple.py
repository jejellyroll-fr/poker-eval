"""Pineapple variants use the core dealing and showdown rules."""
import os
import sys
import unittest

sys.path.insert(0, os.environ.get("POKER_PYTHON_WRAPPER", "bindings/python"))
from pokereval import PokerEval, _pokereval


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

    def test_crazy_streets_and_range_routes(self):
        # The turn and river sort before some flop cards in the native mask.
        boards = (["As", "Kh", "Qd", "2c", "3c"],
                  ["As", "Kh", "Qd", "2c"],
                  ["2c", "Kh", "Qd", "As", "3c"])
        pockets = [["Jh", "Th", "9d"], ["Ac", "Ad", "7s"]]
        ranges = [["".join(hand)] for hand in pockets]
        for board in boards:
            for game in ("pineapple_crazy", "pineapple-crazy", "pa_crazy"):
                with self.subTest(board=board, game=game):
                    direct = self.poker.poker_eval(game=game, pockets=pockets, board=board)
                    ranged = self.poker.calculate_range_equity(game, ranges, board_card_strings=board)
                    multi = self.poker.calculate_multiway_equity(game, ranges, [1, 1], board_card_strings=board)
                    for seat in range(2):
                        expected = direct["eval"][seat]["ev"] / 1000
                        # Direct poker_eval reports integer permille EV.
                        self.assertAlmostEqual(expected, ranged["eval"][seat]["ev"], delta=0.0011)
                        self.assertAlmostEqual(ranged["eval"][seat]["ev"], multi["players"][seat]["equity"])

    def test_crazy_requires_flop_in_all_routes(self):
        ranges = [["".join(hand)] for hand in self.pockets]
        for board in ([], self.board[:1], self.board[:2]):
            with self.subTest(board=board):
                with self.assertRaises(ValueError):
                    self.poker.poker_eval(game="pineapple_crazy", pockets=self.pockets, board=board)
                with self.assertRaises(ValueError):
                    self.poker.calculate_range_equity("pineapple_crazy", ranges, board_card_strings=board)
                with self.assertRaises(ValueError):
                    self.poker.calculate_multiway_equity("pineapple_crazy", ranges, [1, 1], board_card_strings=board)

    def test_native_ranges_reject_nonfinite_weights(self):
        ranges = self.poker._expand_player_ranges("pineapple", [["AsAdKc", "3c5d6h"], ["QsQdJh"]],
                                                 self.board, [])
        first, second = ranges[0]
        for entries in ([(first, float("nan"))], [(first, float("inf"))],
                        [(first, float("-inf"))], [(first, 1e308), (second, 1e308)]):
            payload = [entries, ranges[1]]
            with self.subTest(entries=entries):
                with self.assertRaisesRegex(ValueError, "finite"):
                    _pokereval.calculate_equity_for_ranges("pineapple", payload, self.board, 0, 0, 0, [], 0)
                with self.assertRaisesRegex(ValueError, "finite"):
                    _pokereval.calculate_multiway_equity("pineapple", payload, [1., 1.], self.board, [], 0, 0, 0, 0)
        for weight in (1e200, 1e-200):
            payload = [[(first, weight)], [(ranges[1][0], weight)]]
            with self.subTest(weight=weight):
                with self.assertRaisesRegex(ValueError, "Combined range weight"):
                    _pokereval.calculate_equity_for_ranges("pineapple", payload, self.board, 0, 0, 0, [], 0)
                with self.assertRaisesRegex(ValueError, "Combined range weight"):
                    _pokereval.calculate_multiway_equity("pineapple", payload, [1., 1.], self.board, [], 0, 0, 0, 0)

    def test_same_board_mask_different_flop_changes_discard(self):
        pockets = [["4d", "2d", "Js"], ["3h", "As", "7c"]]
        ranges = [["".join(hand)] for hand in pockets]
        boards = (["Qs", "2c", "Qh", "Ts", "7d"], ["Ts", "7d", "Qs", "2c", "Qh"])
        for board, expected in zip(boards, (1.0, 0.0)):
            direct = self.poker.poker_eval(game="pineapple_crazy", pockets=pockets, board=board)
            ranged = self.poker.calculate_range_equity("pineapple_crazy", ranges, board_card_strings=board)
            multi = self.poker.calculate_multiway_equity("pineapple_crazy", ranges, [1, 1], board_card_strings=board)
            self.assertEqual(direct["eval"][0]["ev"] / 1000, expected)
            self.assertEqual(ranged["eval"][0]["ev"], expected)
            self.assertEqual(multi["players"][0]["equity"], expected)


if __name__ == "__main__":
    unittest.main()
