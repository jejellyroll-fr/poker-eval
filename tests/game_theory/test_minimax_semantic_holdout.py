import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import minimax_semantic_holdout as minimax


class MinimaxSemanticHoldoutTests(unittest.TestCase):
    def test_concealed_and_observed_selection(self):
        matrix = {"a": {"x": 10, "y": 0}, "b": {"x": 0, "y": 10}}
        solution = minimax.fit(matrix, check_independent=True)
        score = minimax.assess(matrix, solution["weights"])
        self.assertEqual(Fraction(score["concealed_worst_regret"]), 5)
        self.assertEqual(Fraction(score["observed_worst_regret"]), 10)
        self.assertEqual(Fraction(score["concealed_mixing_gain"]), 5)

    def test_fixed_oracle_and_invalid_matrix(self):
        matrix = {"a": {"x": 1, "y": 2}, "b": {"x": 4, "y": 1}}
        result = minimax.fit({"a": matrix["a"]}, minimax.oracle_for(matrix))
        self.assertEqual(Fraction(result["max_regret_chips"]), 3)
        with self.assertRaises(ValueError):
            minimax.fit(matrix, {"x": 0, "y": 2})
        with self.assertRaises(ValueError):
            minimax.assess(matrix, {"a": "-1", "b": "2"})
        with self.assertRaises(ValueError):
            minimax.oracle_for({"a": {"x": float("nan")}})

    def test_frozen_report_reproduces(self):
        data = ROOT / "research/strategy_generalization/results"
        source = json.loads((data / "safety-semantic-holdout-v1/report.json").read_text())
        expected = json.loads((data / "minimax-semantic-holdout-v1/report.json").read_text())
        actual = minimax.analyze(source)
        expected.pop("source_report_sha256")
        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
