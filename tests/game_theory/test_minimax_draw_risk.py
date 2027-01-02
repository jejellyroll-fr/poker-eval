import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import minimax_draw_risk as risk

RESULTS = ROOT / "research/strategy_generalization/results"


class DrawRiskTest(unittest.TestCase):
    def test_tail_splits_boundary_atom(self):
        self.assertEqual(risk.tail_mean([(10, Fraction(1, 4)), (2, Fraction(3, 4))], Fraction(1, 2)), 6)
        with self.assertRaises(ValueError):
            risk.tail_mean([(1, 1)], 0)
        with self.assertRaises(ValueError):
            risk.tail_mean([(1, Fraction(1, 2))], 1)

    def test_sparse_mixture_and_observed_risk(self):
        matrix = {"a": {"x": 4, "y": 0}, "b": {"x": 0, "y": 4}, "c": {"x": 1, "y": 1}}
        result = risk.assess(matrix, {"a": "1/2", "b": "1/2"}, 2, "1/4")
        self.assertEqual(result["worst_model_mean_regret"], "2")
        self.assertEqual(result["worst_model_tail_mean_regret"], "4")
        self.assertEqual(result["observed_draw_mean_regret"], "4")
        self.assertEqual(result["models"]["x"]["probability_above_threshold"], "1/2")
        with self.assertRaises(ValueError):
            risk.assess(matrix, {"missing": 1}, 2, 1)

    def test_archived_report_and_source_binding(self):
        source = (RESULTS / "safety-semantic-holdout-v1/report.json").read_bytes()
        selection = json.loads((RESULTS / "minimax-semantic-holdout-v1/report.json").read_text())
        expected = json.loads((RESULTS / "minimax-draw-risk-v1.json").read_text())
        self.assertEqual(risk.report(source, selection, "1", "1/5"), expected)
        with self.assertRaisesRegex(ValueError, "identity"):
            risk.report(source + b" ", selection, "1", "1/5")

    def test_rejects_forged_selection_and_training_digest(self):
        source = (RESULTS / "safety-semantic-holdout-v1/report.json").read_bytes()
        selection = json.loads((RESULTS / "minimax-semantic-holdout-v1/report.json").read_text())
        selection["training_solution"]["weights"] = {"r0": "1"}
        with self.assertRaisesRegex(ValueError, "risk mismatch|not minimax"):
            risk.report(source, selection, "1", "1/5")
        source_data = json.loads(source)
        source_data["training_ev"]["r0"][next(iter(source_data["training_ev"]["r0"]))] += 1
        changed = json.dumps(source_data).encode()
        import hashlib
        selection["source_report_sha256"] = hashlib.sha256(changed).hexdigest()
        with self.assertRaisesRegex(ValueError, "matrix digest"):
            risk.report(changed, selection, "1", "1/5")


if __name__ == "__main__":
    unittest.main()
