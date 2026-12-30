import json
from fractions import Fraction as F
from pathlib import Path
import unittest

from multiway_smoke import Decision, evaluate, solve
from settlement import ModelError


class MultiwaySmokeTests(unittest.TestCase):
    def test_weighted_decision(self):
        key = (0, ("As", "Ad"), ())
        node = Decision(0, key, ((0, 0, 0), (2, -1, -1)))
        self.assertEqual(evaluate(node, {}), (1, F(-1, 2), F(-1, 2)))
        self.assertEqual(evaluate(node, {key: F(1, 4)}), (F(1, 2), F(-1, 4), F(-1, 4)))

    def test_three_seat_fixture(self):
        data = json.loads(Path(__file__).with_name("multiway-smoke-v1.json").read_text())
        result = solve(data)
        self.assertEqual(result["profile_ev"], ["73/32", "139/32", "-53/8"])
        self.assertEqual(result["unilateral_gaps"], ["153/32", "97/32", "37/8"])
        self.assertEqual(result["pure_policies"], [256, 256, 256])
        self.assertEqual(sum(map(F, result["profile_ev"])), 0)
        with self.assertRaises(ModelError):
            solve(data, max_policies=128)
        data["deals"][1]["boards"][0][0] = "5c"
        with self.assertRaises(ModelError):
            solve(data)


if __name__ == "__main__":
    unittest.main()
