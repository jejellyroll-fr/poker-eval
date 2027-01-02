import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import minimax_joint_risk as risk
import minimax_tail_certificate as tail_certificate

RESULTS = MODULE / "results"


class JointRiskTest(unittest.TestCase):
    def test_column_shifts_negative_values_and_near_degenerate_prior(self):
        matrix = {"a": {"x": -4, "y": -1}, "b": {"x": -1, "y": -4}}
        tiny = F(1, 10**12)
        prior = {"x": tiny, "y": 1 - tiny}
        weights = {"a": F(1, 2), "b": F(1, 2)}
        shifted = {c: {"x": row["x"] + 17, "y": row["y"] - 23}
                   for c, row in matrix.items()}
        result = risk.joint_risk(matrix, weights, prior, 2, F(1, 4))
        self.assertEqual(result, risk.joint_risk(shifted, weights, prior, 2, F(1, 4)))
        self.assertEqual(result["joint"], {"mean": "3/2", "variance": "9/4",
                                           "tail_mean": "3", "exceedance": "1/2"})

    def test_multiple_equivalent_optima_and_invalid_probabilities(self):
        matrix = {"a": {"x": 1, "y": 1}, "b": {"x": 1, "y": 1},
                  "dominated": {"x": -1, "y": -1}}
        prior = {"x": "1/3", "y": "2/3"}
        first = risk.joint_risk(matrix, {"a": 1}, prior, 0, "1/2")
        self.assertEqual(first, risk.joint_risk(matrix, {"a": "2/5", "b": "3/5"}, prior, 0, "1/2"))
        for weights, model_prior in (({"a": -1, "b": 2}, prior),
                                     ({"a": 1}, {"x": 1, "y": 1}),
                                     ({"unknown": 1}, prior)):
            with self.assertRaises(ValueError):
                risk.joint_risk(matrix, weights, model_prior, 0, "1/2")

    def test_order_renaming_scaling_and_duplicate_candidates(self):
        matrix = {"a": {"x": -2, "y": 2}, "b": {"x": 2, "y": -2},
                  "dominated": {"x": -3, "y": -3}}
        prior = {"x": "1/2", "y": "1/2"}
        original = risk.joint_risk(matrix, {"a": "3/4", "b": "1/4"}, prior, 1, "1/2")
        renamed = {"z": {"y": 2, "x": -2}, "b": matrix["b"], "d": matrix["dominated"]}
        self.assertEqual(original, risk.joint_risk(renamed, {"z": "3/4", "b": "1/4"}, prior, 1, "1/2"))
        duplicated = dict(matrix, copy=matrix["a"])
        self.assertEqual(original, risk.joint_risk(
            duplicated, {"a": "1/2", "copy": "1/4", "b": "1/4"}, prior, 1, "1/2"))
        scaled = {c: {m: 3 * v for m, v in row.items()} for c, row in matrix.items()}
        result = risk.joint_risk(scaled, {"a": "3/4", "b": "1/4"}, prior, 3, "1/2")
        for key in ("mean", "tail_mean"):
            self.assertEqual(F(result["joint"][key]), 3 * F(original["joint"][key]))
        self.assertEqual(F(result["joint"]["variance"]), 9 * F(original["joint"]["variance"]))
        self.assertEqual(result["joint"]["exceedance"], original["joint"]["exceedance"])

    def test_exact_joint_distribution_and_variance(self):
        matrix = {"a": {"x": 4, "y": 0}, "b": {"x": 0, "y": 4}}
        result = risk.joint_risk(matrix, {"a": "3/4", "b": "1/4"},
                                 {"x": "3/4", "y": "1/4"}, 1, "1/2")
        self.assertEqual(result["joint"], {"mean": "3/2", "variance": "15/4",
                                          "tail_mean": "3", "exceedance": "3/8"})
        self.assertEqual(result["within_model_draw_variance"], "3")
        self.assertEqual(result["between_model_mean_variance"], "3/4")
        with self.assertRaises(ValueError):
            risk.joint_risk(matrix, {"a": 1}, {"x": 1}, 1, 1)

    def test_point_priors_recover_conditional_risk(self):
        matrix = {"a": {"x": 4, "y": 0}, "b": {"x": 0, "y": 4}}
        result = risk.joint_risk(matrix, {"a": "1/4", "b": "3/4"},
                                 {"x": 1, "y": 0}, 4, "1/2")
        self.assertEqual(F(result["joint"]["mean"]), 3)
        self.assertEqual(result["joint"]["exceedance"], "0")
        self.assertEqual(result["between_model_mean_variance"], "0")

    def test_worst_tail_can_require_a_mixed_model_prior(self):
        matrix = {"a": {"x": -2, "y": -10}, "b": {"x": -2, "y": 0},
                  "reference": {"x": 0, "y": 0}}
        weights = {"a": "1/10", "b": "9/10"}
        certificate = risk.worst_prior_tail(matrix, weights, "1/2")
        self.assertEqual(certificate["tail_mean"], "26/9")
        self.assertEqual(certificate["attaining_prior"], {"x": "4/9", "y": "5/9"})
        for model in ("x", "y"):
            prior = {m: int(m == model) for m in ("x", "y")}
            self.assertLess(F(risk.joint_risk(matrix, weights, prior, 0, "1/2")["joint"]["tail_mean"]),
                            F(certificate["tail_mean"]))
        self.assertEqual(risk.worst_prior_tail(matrix, weights, 1)["tail_mean"], "2")
        with self.assertRaises(ValueError):
            risk.worst_prior_tail(matrix, weights, 0)

    def test_independent_tail_certificate_rejects_tampering(self):
        matrix = {"a": {"x": -2, "y": -10}, "b": {"x": -2, "y": 0},
                  "reference": {"x": 0, "y": 0}}
        weights = {"a": "1/10", "b": "9/10"}
        certificate = risk.worst_prior_tail(matrix, weights, "1/2")
        self.assertTrue(tail_certificate.verify(matrix, weights, "1/2", certificate)["verified"])
        for field, value in (("tail_mean", "3"), ("attaining_prior", {"x": "1", "y": "0"}),
                             ("threshold_dual", {"0": "1"}), ("threshold_dual", {"0": "2"}),
                             ("attaining_prior", {"x": "-1", "y": "2"})):
            broken = dict(certificate, **{field: value})
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                tail_certificate.verify(matrix, weights, "1/2", broken)

    def test_frozen_report(self):
        source = (RESULTS / "safety-semantic-holdout-v1/report.json").read_bytes()
        selection = (RESULTS / "minimax-semantic-holdout-v1/report.json").read_bytes()
        expected = json.loads((RESULTS / "minimax-joint-risk-v3.json").read_text())
        self.assertEqual(risk.build_report(source, selection, 1, "1/5"), expected)
        self.assertTrue(expected["best_training_pure_candidates"])
        self.assertIn("uniform", expected["splits"]["heldout"]["scenarios"])
        audited = tail_certificate.audit_report(source, selection, json.dumps(expected).encode())
        self.assertTrue(all(result["verified"] for result in audited.values()))
        with self.assertRaisesRegex(ValueError, "identity"):
            risk.build_report(source + b" ", selection, 1, "1/5")
        with self.assertRaisesRegex(ValueError, "identity"):
            tail_certificate.audit_report(source + b" ", selection, json.dumps(expected).encode())


if __name__ == "__main__":
    unittest.main()
