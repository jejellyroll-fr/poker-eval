from fractions import Fraction as F
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from research.future_game import component_oracle, horizon_sensitivity
from tests.test_future_game_oracle import reference


class ComponentOracleTests(unittest.TestCase):
    def setUp(self):
        self.scenario = json.loads(horizon_sensitivity.FIXTURES.read_text())["scenarios"][0]

    def test_hand_computed_components(self):
        scenario = dict(stacks=[10, 10], payouts=[100, 0], bounties=[20, 30], mode="fixed",
                        policy="relative", weights=[3, 1], button=0,
                        small_blinds=[5], big_blinds=[10], antes=[0])
        zero = component_oracle.evaluate(scenario, 0)
        self.assertEqual(zero["prize_ev"], [50, 50])
        self.assertEqual(zero["bounty_ev"], [0, 0])
        fixed = component_oracle.evaluate(scenario, 1)
        self.assertEqual(fixed["prize_ev"], [75, 25])
        self.assertEqual(fixed["bounty_ev"], [F(45, 2), 5])
        progressive = component_oracle.evaluate(dict(scenario, mode="progressive", cash_fraction="1/2"), 1)
        self.assertEqual(progressive["bounty_ev"], [F(45, 4), F(5, 2)])

    def test_multiway_paths_against_separate_enumerator(self):
        fixtures = json.loads(horizon_sensitivity.FIXTURES.read_text())["scenarios"]
        for scenario in fixtures:
            for h in range(5):
                result = component_oracle.evaluate(scenario, h)
                expected = reference(scenario["stacks"], scenario["payouts"],
                                     scenario.get("bounties", [0] * len(scenario["stacks"])),
                                     scenario["big_blinds"][:h], scenario["antes"][:h],
                                     scenario["button"], scenario["mode"], F(scenario.get("cash_fraction", 0)),
                                     scenario.get("weights"))
                self.assertEqual(result["prize_ev"], expected[0])
                self.assertEqual(result["bounty_ev"], expected[1])
                self.assertEqual(sum(result["prize_ev"]), sum(scenario["payouts"]))

    def test_rejects_invalid_inputs_and_budget(self):
        for field, value in (("stacks", [0, 10]), ("payouts", [0, 100]), ("button", 2),
                             ("weights", [0, 1]), ("mode", "unknown"), ("bounties", [-1, 0]),
                             ("big_blinds", [0] * 4)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                component_oracle.evaluate(dict(self.scenario, **{field: value}), 1)
        with self.assertRaisesRegex(ValueError, "budget"):
            component_oracle.evaluate(self.scenario, 2, 1)

    def test_progressive_simultaneous_elimination(self):
        scenario = dict(stacks=[10, 10, 10], payouts=[60, 30, 10], bounties=[10, 20, 30],
                        mode="progressive", cash_fraction="1/2", policy="relative",
                        weights=[1, 1, 1], button=1, small_blinds=[5], big_blinds=[10], antes=[0])
        result = component_oracle.evaluate(scenario, 1)
        self.assertEqual(result["prize_ev"], [F(100, 3)] * 3)
        self.assertEqual(result["bounty_ev"], [F(25, 3), F(20, 3), 5])

    def test_horizon_rejects_offsetting_component_errors(self):
        wrong = {"players": [{"prize_ev": 38.5, "bounty_ev": -1, "total_ev": 37.5},
                             {"prize_ev": 62.5, "bounty_ev": 0, "total_ev": 62.5}]}
        with patch.object(horizon_sensitivity, "evaluate", return_value=wrong):
            with self.assertRaisesRegex(ArithmeticError, "prize_ev differs"):
                horizon_sensitivity.run(Path("/unused"), horizon_sensitivity.FIXTURES, 10, (1,), 1000)


if __name__ == "__main__":
    unittest.main()
