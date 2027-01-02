import json
import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import hybrid_rule_reach as diagnostic


def assert_report_equal(test, actual, expected):
    if isinstance(expected, dict):
        test.assertEqual(actual.keys(), expected.keys())
        for key in expected:
            assert_report_equal(test, actual[key], expected[key])
    elif isinstance(expected, list):
        test.assertEqual(len(actual), len(expected))
        for a, b in zip(actual, expected):
            assert_report_equal(test, a, b)
    elif isinstance(expected, float):
        test.assertTrue(math.isfinite(actual) and math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-8))
    else:
        test.assertEqual(actual, expected)


class HybridRuleReachTest(unittest.TestCase):
    def test_archived_reach_and_heldout_abstention(self):
        expected = json.loads((ROOT / "research/strategy_generalization/results/hybrid-rule-reach-v1.json").read_text())
        result = diagnostic.report()
        assert_report_equal(self, result, expected)
        self.assertTrue(any(row["reference"]["changed_cell_reach"] > 0
                            for row in result["training"].values()))
        for row in result["heldout"].values():
            self.assertEqual(row["reference"]["changed_cell_reach"], 0)
            self.assertEqual(row["selected"]["reach_weighted_action_tv"], 0)

    def test_weighted_action_change_and_unreachable_cell(self):
        reference = {"decisions": [{"node": 1, "player": 1, "probabilities": [[1, 1], [0, 0]]}]}
        selected = {"decisions": [{"node": 1, "player": 1, "probabilities": [[0.5, 0], [0.5, 1]]}]}
        changed = [{"node": 1, "combo": 0}, {"node": 1, "combo": 1}]
        reach = {"1": {"seat1_combo": [0.4, 0.0]}}
        with patch.object(diagnostic, "apply_rule", return_value=(selected, changed)), \
             patch.object(diagnostic, "joint_policy", return_value={}), \
             patch.object(diagnostic, "traverse", return_value=(0, 0, reach)):
            result = diagnostic.coverage({"board": ""}, reference, {}, {"opponent": {}}, ("", ""), {})
        row = result["opponent"]["reference"]
        self.assertAlmostEqual(row["changed_cell_reach"], 0.4)
        self.assertAlmostEqual(row["reach_weighted_action_tv"], 0.2)
        self.assertAlmostEqual(row["changed_reach_fraction"], 1)


if __name__ == "__main__":
    unittest.main()
