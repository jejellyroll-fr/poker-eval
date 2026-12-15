"""Typed Omaha hand features and eval_hand validation in the Python binding.

Covers issue #618: PLO4/PLO5/PLO6 features through ``_pokereval`` and
``PokerEval`` (two-hole/three-board rule, nuts, draws, blockers, private
structure, batch, refusals), the feature/version marker, and ``eval_hand``
raising on every input that used to return ``[0, ['Nothing']]`` silently.
"""
import os
import sys
import unittest

try:
    # An installed wheel ships pokereval.py next to the extension.
    import pokereval  # noqa: F401
except ImportError:
    # A CMake build only has pypokereval on PYTHONPATH; take the wrapper
    # from the source tree.
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bindings", "python"))
import pypokereval as native  # noqa: E402
from pokereval import PokerEval  # noqa: E402


# Enum values from include/poker_eval/solver/pe_hand_features.h.
MADE_HIGH_CARD = 0
MADE_PAIR = 1
MADE_TWO_PAIR = 2
MADE_TRIPS = 3
MADE_STRAIGHT = 4
MADE_FLUSH = 5

DETAIL_OVERPAIR = 1
DETAIL_TOP_SET = 8

FLUSH_DRAW_NONE = 0
FLUSH_DRAW_BACKDOOR = 1
FLUSH_DRAW_NUT = 3

STRAIGHT_DRAW_NONE = 0
STRAIGHT_DRAW_GUTSHOT = 1
STRAIGHT_DRAW_WRAP = 3

CONNECT_RUNDOWN = 1
CONNECT_MEDIUM = 3

BLOCKS_NUT_FLUSH = 1
BLOCKS_NUT_STRAIGHT = 2
BLOCKS_BOARD_PAIR = 4
BLOCKS_TOP_CARD = 8


class TestHandFeaturesAPI(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()

    def test_feature_marker_exists(self):
        self.assertEqual(native.hand_features_version(), 1)
        self.assertEqual(self.pe.hand_features_version(), 1)
        self.assertTrue(callable(native.hand_features))
        self.assertTrue(callable(native.hand_features_batch))
        self.assertTrue(callable(native.hand_features_board))

    def test_plo4_private_structure_without_board(self):
        f = self.pe.hand_features([], ["As", "Ah", "Ks", "Kh"])
        self.assertEqual(f["hole_count"], 4)
        self.assertEqual(f["evaluated"], 0)
        self.assertEqual(f["paired_ranks"], 2)
        self.assertEqual(f["trips_ranks"], 0)
        self.assertEqual(f["broadway_count"], 4)
        self.assertEqual(f["suit_shape"], [2, 2, 0, 0])
        self.assertEqual(f["suited_groups"], 2)
        self.assertEqual(f["connectivity"], CONNECT_RUNDOWN)

    def test_plo4_overpair_and_blockers(self):
        f = self.pe.hand_features(["Ks", "7d", "2c"], ["As", "Ah", "8c", "9d"])
        self.assertEqual(f["hole_count"], 4)
        self.assertEqual(f["evaluated"], 1)
        self.assertEqual(f["made"], MADE_PAIR)
        self.assertEqual(f["made_name"], "pair")
        self.assertEqual(f["detail"], DETAIL_OVERPAIR)
        self.assertEqual(f["detail_name"], "overpair")
        self.assertEqual(f["is_nuts"], 0)
        self.assertEqual(f["flush_draw"], FLUSH_DRAW_NONE)
        self.assertEqual(f["straight_draw"], STRAIGHT_DRAW_NONE)
        self.assertEqual(f["suit_shape"], [1, 1, 1, 1])
        # As blocks the backdoor nut spade flush on a one-spade flop.
        self.assertEqual(f["blockers"], BLOCKS_NUT_FLUSH)
        self.assertEqual(f["blocker_names"], ["nut_flush"])

    def test_plo4_top_set_is_nuts_with_backdoor_draw(self):
        f = self.pe.hand_features(["Ks", "7d", "2c"], ["Kh", "Kd", "5s", "6s"])
        self.assertEqual(f["made"], MADE_TRIPS)
        self.assertEqual(f["detail"], DETAIL_TOP_SET)
        self.assertEqual(f["is_nuts"], 1)
        self.assertEqual(f["flush_draw"], FLUSH_DRAW_BACKDOOR)
        self.assertEqual(f["flush_draw_name"], "backdoor")
        self.assertTrue(f["blockers"] & BLOCKS_TOP_CARD)
        self.assertEqual(f["blockers"], BLOCKS_TOP_CARD)

    def test_plo4_two_hole_three_board_straight_rule(self):
        # Two hole cards make the straight; the one hole rank on 5678 does not.
        f = self.pe.hand_features(["9s", "8d", "7c"], ["Jh", "Tc", "2d", "2s"])
        self.assertEqual(f["made"], MADE_STRAIGHT)
        self.assertEqual(f["is_nuts"], 1)
        self.assertEqual(f["redraw"], 1)
        self.assertEqual(f["straight_draw"], STRAIGHT_DRAW_GUTSHOT)
        self.assertEqual(f["straight_outs"], 4)
        self.assertTrue(f["blockers"] & BLOCKS_NUT_STRAIGHT)

        g = self.pe.hand_features(["5s", "6d", "7c", "8h"], ["Kh", "Kd", "2c", "2s"])
        self.assertEqual(g["made"], MADE_PAIR)
        self.assertEqual(g["detail"], DETAIL_OVERPAIR)
        self.assertEqual(g["straight_draw"], STRAIGHT_DRAW_NONE)
        self.assertEqual(g["straight_outs"], 0)

    def test_plo4_monotone_nut_and_non_nut_flush(self):
        nut = self.pe.hand_features(["Ks", "9s", "4s"], ["As", "Qs", "5d", "5c"])
        self.assertEqual(nut["made"], MADE_FLUSH)
        self.assertEqual(nut["nut_flush"], 1)
        self.assertEqual(nut["is_nuts"], 1)

        second = self.pe.hand_features(["Ks", "9s", "4s"], ["Qs", "Js", "5d", "5c"])
        self.assertEqual(second["made"], MADE_FLUSH)
        self.assertEqual(second["nut_flush"], 0)
        self.assertEqual(second["is_nuts"], 0)

        blocker = self.pe.hand_features(["Ks", "9s", "4s"], ["As", "Qd", "7d", "2c"])
        self.assertEqual(blocker["made"], MADE_HIGH_CARD)
        self.assertTrue(blocker["blockers"] & BLOCKS_NUT_FLUSH)

    def test_plo4_wrap_and_combo_draw(self):
        wrap = self.pe.hand_features(["9s", "8d", "2c"], ["Jh", "Tc", "7d", "6s"])
        self.assertEqual(wrap["made"], MADE_HIGH_CARD)
        self.assertEqual(wrap["straight_draw"], STRAIGHT_DRAW_WRAP)
        self.assertEqual(wrap["straight_draw_name"], "wrap")
        self.assertEqual(wrap["straight_outs"], 20)
        self.assertEqual(wrap["straight_draw_to_nuts"], 1)
        self.assertEqual(wrap["combo_draw"], 0)
        self.assertEqual(wrap["rank_gaps"], 2)
        self.assertEqual(wrap["connectivity"], CONNECT_MEDIUM)
        self.assertEqual(wrap["longest_run"], 2)
        self.assertEqual(wrap["rank_components"], 2)

        combo = self.pe.hand_features(["9s", "8s", "2c"], ["As", "Ts", "7d", "6h"])
        self.assertEqual(combo["straight_draw"], STRAIGHT_DRAW_WRAP)
        self.assertEqual(combo["straight_outs"], 17)
        self.assertEqual(combo["flush_draw"], FLUSH_DRAW_NUT)
        self.assertEqual(combo["combo_draw"], 1)
        self.assertTrue(combo["blockers"] & BLOCKS_NUT_FLUSH)

    def test_plo4_river_has_no_draws(self):
        f = self.pe.hand_features(["Ks", "9d", "4c", "2h", "7s"],
                                 ["Jh", "Tc", "8d", "6s"])
        self.assertEqual(f["flush_draw"], FLUSH_DRAW_NONE)
        self.assertEqual(f["straight_draw"], STRAIGHT_DRAW_NONE)
        self.assertEqual(f["straight_outs"], 0)
        self.assertEqual(f["redraw"], 0)

    def test_plo5_double_nut_flush_draw(self):
        f = self.pe.hand_features(["Ks", "9s", "4d", "8d"],
                                 ["As", "Qs", "Ad", "Jd", "3c"])
        self.assertEqual(f["hole_count"], 5)
        self.assertEqual(f["double_flush_draw"], 1)
        self.assertEqual(f["flush_draw"], FLUSH_DRAW_NUT)
        self.assertEqual(f["suit_shape"], [2, 2, 1, 0])

    def test_plo6_six_spades_and_private_trips(self):
        f = self.pe.hand_features(["2s", "3s", "4d"],
                                 ["As", "Ks", "Qs", "Js", "Ts", "9s"])
        self.assertEqual(f["hole_count"], 6)
        self.assertEqual(f["suit_shape"], [6, 0, 0, 0])
        self.assertEqual(f["suited_groups"], 1)
        self.assertEqual(f["flush_draw"], FLUSH_DRAW_NUT)
        self.assertEqual(f["double_flush_draw"], 0)
        self.assertEqual(f["connectivity"], CONNECT_RUNDOWN)
        self.assertEqual(f["longest_run"], 6)
        self.assertEqual(f["broadway_count"], 5)

        trips = self.pe.hand_features([], ["7s", "7h", "7d", "Kc", "Qh", "2s"])
        self.assertEqual(trips["hole_count"], 6)
        self.assertEqual(trips["evaluated"], 0)
        self.assertEqual(trips["trips_ranks"], 1)
        self.assertEqual(trips["paired_ranks"], 0)

    def test_board_context(self):
        b = self.pe.hand_features_board(["Ks", "9s", "4s"])
        self.assertEqual(b["card_count"], 3)
        self.assertEqual(b["monotone"], 1)
        self.assertEqual(b["flush_possible"], 1)
        self.assertEqual(b["paired"], 0)
        self.assertEqual(b["max_suit"], 3)
        self.assertEqual(b["distinct_ranks"], 3)
        self.assertEqual(b["top_rank"], 11)    # king
        self.assertEqual(b["second_rank"], 7)  # nine
        self.assertEqual(b["bottom_rank"], 2)  # four
        # Highest card of each suit not on the board, modern card indexing:
        # Ac, Ad, Ah, As.
        self.assertEqual(b["nut_flush_card"], [12, 25, 38, 51])

        empty = self.pe.hand_features_board([])
        self.assertEqual(empty["card_count"], 0)
        self.assertEqual(empty["distinct_ranks"], 0)

    def test_batch_matches_scalar(self):
        board = ["Ks", "9s", "4d", "8d"]
        hands = [
            ["As", "Qs", "Ad", "Jd", "3c"],
            ["Qh", "Jh", "7c", "6c"],
        ]
        batch = self.pe.hand_features_batch(board, hands)
        self.assertEqual(len(batch), 2)
        self.assertEqual(batch[0], self.pe.hand_features(board, hands[0]))
        self.assertEqual(batch[1], self.pe.hand_features(board, hands[1]))
        self.assertEqual(self.pe.hand_features_batch(board, []), [])

    def test_feature_refusals(self):
        cases = [
            (["2h", "5h", "8h"], ["Ah", "Kd", "Qc"]),               # 3 hole
            (["2h", "5h", "8h"], ["Ah", "Kd", "Qc", "Js", "Ts", "9s", "8s"]),  # 7 hole
            (["2h", "5h"], ["Ah", "Kd", "Qc", "Js"]),               # 2-card board
            (["2h", "5h", "8h"], ["Ah", "Ah", "Qc", "Js"]),         # duplicate hole
            (["2h", "5h", "5h"], ["Ah", "Kd", "Qc", "Js"]),         # duplicate board
            (["2h", "5h", "8h"], ["2h", "Ad", "Qc", "Js"]),         # shared card
            (["2h", "5h", "__"], ["Ah", "Kd", "Qc", "Js"]),         # placeholder board
            (["2h", "5h", "8h"], ["__", "Kd", "Qc", "Js"]),         # placeholder hand
        ]
        for board, hand in cases:
            with self.subTest(board=board, hand=hand):
                with self.assertRaises(ValueError):
                    self.pe.hand_features(board, hand)

        with self.assertRaises(ValueError):
            self.pe.hand_features(["2h", "5h", "8h", "9h", "Ts", "Jd"],
                                  ["Ah", "Kd", "Qc", "Js"])
        with self.assertRaises(ValueError):
            self.pe.hand_features_board(["2h"])
        with self.assertRaises(ValueError):
            self.pe.hand_features_board(["2h", "5h", "__"])
        with self.assertRaises(TypeError):
            self.pe.hand_features(["2h", "5h", "8h"], "AhKdQcJs")

    def test_batch_reports_failing_index(self):
        board = ["Ks", "9s", "4d"]
        valid = ["Qh", "Jh", "7c", "6c"]
        # Duplicate card in the second hand is caught while parsing.
        with self.assertRaises(ValueError) as ctx:
            self.pe.hand_features_batch(board, [valid, ["Ah", "Ah", "Qc", "Js"]])
        self.assertIn("hand 1", str(ctx.exception))
        # A card shared with the board is caught by the native batch call.
        with self.assertRaises(ValueError) as ctx:
            self.pe.hand_features_batch(board, [valid, ["Ks", "Ah", "Qc", "Js"]])
        self.assertIn("index 1", str(ctx.exception))


class TestEvalHandValidation(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()

    def test_valid_omaha_example(self):
        value, best = self.pe.best(
            "hi",
            ["Ah", "Kd", "Qc", "Js"],
            ["2h", "5h", "8h", "9h", "Ts"],
        )
        self.assertGreater(value, 0)
        self.assertEqual(best[0], "Straight")

    def test_five_and_six_hole_cards_accepted(self):
        board = ["2h", "5h", "8h", "9h", "Ts"]
        for hand in (
            ["Ah", "Kd", "Qc", "Js", "3c"],
            ["Ah", "Kd", "Qc", "Js", "3c", "4d"],
        ):
            with self.subTest(hand=hand):
                result = native.eval_hand("hi", hand, board)
                self.assertEqual(result[1][0], "Straight")

    def test_low_side_still_works(self):
        result = native.eval_hand(
            "low", ["Ac", "2d", "3h", "4s"], ["5c", "7d", "8h"]
        )
        self.assertEqual(len(result), 2)
        self.assertIsInstance(result[1], list)

    def test_invalid_inputs_raise_instead_of_returning_nothing(self):
        cases = [
            ("two hole cards with a board",
             ["Ah", "Kd"], ["2h", "5h", "8h"]),
            ("three hole cards with a board",
             ["Ah", "Kd", "Qc"], ["2h", "5h", "8h"]),
            ("seven hole cards",
             ["Ah", "Kh", "Qh", "Jh", "Th", "9h", "8h"], ["2h", "5h", "8h"]),
            ("board of two cards",
             ["Ah", "Kd", "Qc", "Js"], ["2h", "5h"]),
            ("board of six cards",
             ["Ah", "Kd", "Qc", "Js"], ["2h", "5h", "8h", "9h", "Ts", "Jd"]),
            ("card in hole and on board",
             ["Ah", "Kd", "Qc", "Js"], ["Ah", "5h", "8h"]),
            ("same card twice in hole",
             ["Ah", "Ah", "Qc", "Js"], ["2h", "5h", "8h"]),
            ("placeholder in hole",
             ["Ah", "Kd", "__", "Js"], ["2h", "5h", "8h"]),
            ("placeholder on board",
             ["Ah", "Kd", "Qc", "Js"], ["2h", "5h", "8h", "__", "__"]),
            ("duplicate on board",
             ["Ah", "Kd", "Qc", "Js"], ["2h", "5h", "5h"]),
        ]
        for name, hand, board in cases:
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    native.eval_hand("hi", hand, board)

    def test_invalid_side_raises(self):
        hand = ["Ah", "Kd", "Qc", "Js"]
        board = ["2h", "5h", "8h", "9h", "Ts"]
        for side in ("holdem", "omaha", "high", "LOW"):
            with self.subTest(side=side):
                with self.assertRaises(ValueError):
                    native.eval_hand(side, hand, board)
                with self.assertRaises(ValueError):
                    self.pe.best(side, hand, board)


if __name__ == "__main__":
    unittest.main()
