import unittest
import json
from pathlib import Path

from settlement import ModelError
from showdown import five_score, hand_score, showdown

DECK = [r + s for r in "23456789TJQKA" for s in "cdhs"]


class ShowdownTests(unittest.TestCase):
    def test_five_card_order_and_wheel(self):
        self.assertEqual(five_score(["As", "2s", "3s", "4s", "5s"]), (8, 5))
        self.assertGreater(five_score(["Ac", "Ad", "Ah", "As", "2c"]),
                           five_score(["Kc", "Kd", "Kh", "2s", "2c"]))
        self.assertGreater(five_score(["Ac", "Ad", "Kh", "Qs", "Jc"]),
                           five_score(["Ac", "Ad", "Kh", "Qs", "Tc"]))

    def test_omaha_uses_exactly_two_hole_cards(self):
        board = ["As", "Ks", "Qs", "Js", "Ts"]
        self.assertLess(hand_score(["2c", "3d", "4h", "5c"], board, "plo4"), (8, 14))
        self.assertEqual(hand_score(["9s", "8s", "6d", "7h"], board, "plo4"), (8, 12))

    def test_independent_side_pot_and_refund(self):
        result = showdown(DECK, [["As", "Ad"], ["Ks", "Kd"], ["Qs", "Qd"]], [],
                          [["2c", "3d", "4h", "8s", "9c"], ["Kc", "Kh", "4s", "8c", "9d"]],
                          [10, 20, 30], [], 0, "nlhe")
        # Aces win the first half of the 30-chip main pot, kings the rest
        # and both halves of the 20-chip side pot. Ten chips are uncalled.
        self.assertEqual(result["awards"], [15, 35, 10])
        self.assertEqual(result["refunds"], [0, 0, 10])
        self.assertEqual(sum(result["awards"]), 60)

    def test_folded_cards_block_and_invalid_states_fail(self):
        private = [["As", "Ad"], ["Ks", "Kd"], ["Qs", "Qd"]]
        boards = [["2c", "3d", "4h", "8s", "9c"], ["Kc", "Kh", "4s", "8c", "9d"]]
        result = showdown(DECK, private, [], boards, [10, 10, 10], [2], 0, "nlhe")
        self.assertEqual(result["awards"], [15, 15, 0])
        for dead, contributions, folded in [(["Qs"], [10, 10, 10], [2]),
                                            ([], [10, 10, 20], [2]),
                                            ([], [10, 10, 10], [0, 1, 2])]:
            with self.assertRaises(ModelError):
                showdown(DECK, private, dead, boards, contributions, folded, 0, "nlhe")

    def test_folded_threshold_does_not_repeat_odd_chip_splits(self):
        result = showdown(DECK, [["As", "Ad"], ["Ks", "Kd"], ["Qs", "Qd"]], [],
                          [["2c", "3d", "4h", "5s", "6c"],
                           ["2d", "3h", "4s", "5c", "6d"]],
                          [2, 2, 1], [2], 0, "nlhe")
        self.assertEqual(result["awards"], [2, 3, 0])
        self.assertEqual(len(result["pots"]), 1)

    def test_six_player_plo4_fixture(self):
        data = json.loads(Path(__file__).with_name("six-player-plo4-v1.json").read_text())
        self.assertEqual(data.pop("schema"), "pe-multiboard-showdown/v1")
        result = showdown(**data)
        self.assertEqual(result["awards"], [220, 40, 30, 0, 0, 90])
        self.assertEqual(sum(result["awards"]), sum(data["contributions"]))


if __name__ == "__main__":
    unittest.main()
