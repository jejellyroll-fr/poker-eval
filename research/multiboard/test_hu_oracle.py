import json
import unittest
from fractions import Fraction as F
from pathlib import Path

from hu_oracle import best_responses, solve
from settlement import ModelError


class HuOracleTests(unittest.TestCase):
    def test_independent_pure_responses(self):
        deals = [(0, 0, F(1), F(2), F(6))]
        # Check, then fold to a jam. Calling instead gains 7 chips.
        value, gains = best_responses(deals, [[(F(0), F(0))], [(F(1), F(1))]], 1)
        self.assertEqual(value, -1)
        self.assertEqual(gains, (7, 0))
        # Check through. A deviation to a jam makes seat 0 fold.
        value, gains = best_responses(deals, [[(F(0), F(0))], [(F(0), F(0))]], 1)
        self.assertEqual(value, 2)
        self.assertEqual(gains, (0, 3))

    def test_hidden_types_are_not_observed_by_best_response(self):
        deals = [(0, 0, F(1), F(2), F(6)), (0, 1, F(1), F(-2), F(-6))]
        value, gains = best_responses(deals, [[(F(0), F(0))], [(F(0), F(1)), (F(0), F(1))]], 1)
        self.assertEqual(value, 0)
        self.assertEqual(gains[0], 0)

    def test_reduced_deck_fixture_and_refusal(self):
        data = json.loads(Path(__file__).with_name("hu-oracle-v1.json").read_text())
        result = solve(data)
        self.assertEqual(result["joint_deals"], 6720)
        self.assertEqual(result["compatible_type_pairs"], 4)
        self.assertEqual(result["player0_ev"], "347/189")
        self.assertEqual(result["unilateral_gains"], ["611/378", "677/756"])
        self.assertTrue(all(F(x) >= 0 for x in result["unilateral_gains"]))
        with self.assertRaises(ModelError):
            solve(data, max_deals=6719)
        data["policies"][0][0]["facing"] = "2"
        with self.assertRaises(ModelError):
            solve(data)


if __name__ == "__main__":
    unittest.main()
