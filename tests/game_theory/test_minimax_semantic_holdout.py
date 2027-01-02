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

    def test_exact_oracle_and_selected_witness(self):
        matrix = {"a": {"x": 2**53, "y": 0}, "b": {"x": 2**53 + 1, "y": 1}}
        independent = minimax.independent_minimax_regret(matrix, exact_certificate=True)
        self.assertEqual(Fraction(independent["exact_certificate"]["regret_chips"]), 0)
        result = minimax.fit({"a": {"x": 0.3}, "b": {"x": 0.5}}, {"x": 1.0})
        self.assertEqual(result["weights"], {"b": "1"})
        self.assertEqual(result["feasibility_witness"]["weights"], {"a": "0", "b": "1"})
        self.assertEqual(Fraction(result["regret_by_full_oracle"]["x"]), Fraction(1, 2))

    def test_source_validation_rejects_identity_and_numeric_drift(self):
        import copy
        data = ROOT / "research/strategy_generalization/results"
        source = json.loads((data / "safety-semantic-holdout-v1/report.json").read_text())
        rebuilt = copy.deepcopy(source)
        rebuilt["training_ev"]["r0"][next(iter(rebuilt["training_ev"]["r0"]))] += 1e-10
        minimax.validate_source(source, rebuilt)
        rebuilt["training_tree"] = "changed"
        with self.assertRaises(ValueError):
            minimax.validate_source(source, rebuilt)
        rebuilt = copy.deepcopy(source)
        rebuilt["training_ev"]["r0"][next(iter(rebuilt["training_ev"]["r0"]))] += 0.01
        with self.assertRaises(ValueError):
            minimax.validate_source(source, rebuilt)

    def test_frozen_report_reproduces(self):
        data = ROOT / "research/strategy_generalization/results"
        source = json.loads((data / "safety-semantic-holdout-v1/report.json").read_text())
        expected = json.loads((data / "minimax-semantic-holdout-v2/report.json").read_text())
        actual = minimax.analyze(source)
        expected.pop("source_report_sha256")
        self.assertEqual(actual, expected)
        self.assertEqual(Fraction(actual["heldout_mixing_penalty_vs_training_pure_chips"]), 0)
        self.assertGreater(Fraction(actual["heldout_mixing_penalty_vs_hindsight_pure_chips"]), 0)
        self.assertEqual(len(actual["prior_point_mass_sensitivity"]), 8)


if __name__ == "__main__":
    unittest.main()
