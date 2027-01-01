import json
import unittest
from pathlib import Path

from native_hu_fixture import render
from showdown import showdown
from test_hilo_oracle import oracle


class NativeFixtureTests(unittest.TestCase):
    def test_native_header_matches_board_oracle(self):
        header = Path(__file__).resolve().parents[2] / "tests" / "multiboard_hu_fixture.h"
        self.assertEqual(header.read_text(), render())

    def test_hilo_header_and_payoffs_against_independent_chip_oracle(self):
        root = Path(__file__).resolve().parents[2]
        data = json.loads((Path(__file__).parent / "hu-hilo-native-payoffs-v1.json").read_text())
        self.assertEqual((root / "tests/multiboard_hu_hilo_fixture.h").read_text(), render(True))
        deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]
        expected_called = [[3, 3], [-3, 3]]
        flags_seen = set()
        for i, a in enumerate(data["types"][0]):
            for j, b in enumerate(data["types"][1]):
                for committed in (data["ante"], data["stack"]):
                    expected, flags = oracle([a, b], data["boards"], [committed] * 2, data["button"])
                    actual = showdown(deck, [a, b], [], data["boards"], [committed] * 2,
                                      [], data["button"], data["variant"])
                    self.assertEqual(actual["awards"], expected)
                    self.assertEqual(sum(expected), 2 * committed)
                    if committed == data["stack"]:
                        self.assertEqual(expected[0] - committed, expected_called[i][j])
                    flags_seen.update(flags)
        self.assertIn("scoop", flags_seen)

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
