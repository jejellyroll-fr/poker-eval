import unittest
from pathlib import Path

from native_hu_fixture import render
from showdown import showdown


class NativeFixtureTests(unittest.TestCase):
    def test_native_header_matches_board_oracle(self):
        header = Path(__file__).resolve().parents[2] / "tests" / "multiboard_hu_fixture.h"
        self.assertEqual(header.read_text(), render())

    def test_board_oracle_side_pots_and_uncalled_chips(self):
        deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]
        result = showdown(deck, [["As", "Ad"], ["Ks", "Kd"], ["Qs", "Qd"]],
                          [], [["2c", "3d", "4h", "8s", "9c"],
                               ["Kc", "Kh", "4s", "8c", "9d"]],
                          [10, 20, 30], [], 0, "nlhe")
        self.assertEqual(result["awards"], [15, 35, 10])
        self.assertEqual(result["refunds"], [0, 0, 10])
        self.assertEqual(len(result["pots"]), 2)
        self.assertEqual(sum(result["awards"]), 60)


if __name__ == "__main__":
    unittest.main()
