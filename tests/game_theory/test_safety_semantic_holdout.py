import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import safety_semantic_holdout as holdout


class SafetySemanticHoldoutTests(unittest.TestCase):
    def test_categories_and_action_families(self):
        self.assertEqual([holdout.category_band(i) for i in range(9)],
                         ["low", "low", "middle", "middle", "middle",
                          "high", "high", "high", "high"])
        self.assertEqual(holdout.action_family("call-all-in"), "call")
        self.assertEqual(holdout.action_family("raise:0.5"), "raise")
        with self.assertRaises(ValueError):
            holdout.category_band(9)

    def test_frozen_report_reproduces_with_native_evidence(self):
        expected = json.loads((ROOT / "research/strategy_generalization/results/"
                               "safety-semantic-holdout-v1/report.json").read_text())
        actual = holdout.run(ROOT)
        self.assertEqual(actual, expected)
        self.assertEqual(actual["training_solutions"]["regret_0.6"]["status"], "infeasible")
        self.assertEqual(actual["training_solutions"]["regret_1.5"]["status"], "optimal")
        self.assertTrue(any(row["changed_cells"] for row in actual["heldout_policies"].values()))
        self.assertTrue(all(all(row["native_certificate_sha256"].values())
                            for row in actual["heldout_policies"].values()))

    def test_invalid_frozen_mixture_rejected(self):
        matrix = {"r0": {"m": 0.0}, "r1": {"m": 1.0}}
        with self.assertRaises(ValueError):
            holdout.score(matrix, {"status": "optimal", "weights": {"r0": "2", "r1": "-1"}},
                          "r0", Fraction(1))
        self.assertIsNone(holdout.score(matrix, {"status": "infeasible"}, "r0", Fraction(1)))


if __name__ == "__main__":
    unittest.main()
