import json
from pathlib import Path
import unittest

from research.abstraction_eval import matched_original_quality as quality
from research.abstraction_eval import plo_river_lift as river


class MatchedOriginalQualityTest(unittest.TestCase):
    def test_recorded_curves_and_censoring(self):
        path = Path(__file__).with_name("matched_original_quality_results.json")
        recorded = json.loads(path.read_text())
        self.assertEqual(len(recorded["runs"]), 12)
        self.assertEqual(len(recorded["matched_comparisons"]), 36)
        self.assertEqual(quality.matched_comparisons(recorded["runs"]),
                         recorded["matched_comparisons"])
        for expected in recorded["runs"]:
            actual = quality.run(expected["hole_cards"], expected["abstraction"])
            self.assertEqual(actual["fixture_sha256"], expected["fixture_sha256"])
            self.assertEqual(actual["abstract_pure_plan_counts"], expected["abstract_pure_plan_counts"])
            for a, b in zip(actual["checkpoints"], expected["checkpoints"]):
                self.assertEqual(a["iteration"], b["iteration"])
                self.assertAlmostEqual(a["original_nashconv_bb"], b["original_nashconv_bb"], places=8)
                self.assertAlmostEqual(a["abstract_nashconv_bb"], b["abstract_nashconv_bb"], places=8)
                self.assertEqual(a["missing_original_rows"], 0)
            for a, b in zip(actual["targets"], expected["targets"]):
                hit_a, hit_b = a["first_observed"], b["first_observed"]
                self.assertEqual(hit_a["iteration"] if hit_a else None,
                                 hit_b["iteration"] if hit_b else None)
            if expected["abstraction"] == "identity":
                self.assertTrue(all(t["first_observed"] for t in expected["targets"]))
            else:
                self.assertTrue(all(t["first_observed"] is None for t in expected["targets"]))
        for comparison in recorded["matched_comparisons"]:
            if comparison["abstraction"] != "identity":
                self.assertEqual(comparison["status"], "target_not_observed")
                self.assertIsNone(comparison["solve_speedup"])

    def test_invalid_controls(self):
        for checkpoints in ((), (0,), (10, 10), (100, 10)):
            with self.assertRaises(ValueError):
                quality.run(4, "identity", checkpoints)
        with self.assertRaises(ValueError):
            quality.run(4, "identity", (1,), (float("nan"),))
        with self.assertRaises(ValueError):
            quality.run(4, "unknown", (1,))

    def test_identity_against_lp_and_lossy_counterexample(self):
        exact = river.solve(4, "identity")
        identity = quality.run(4, "identity")["checkpoints"][-1]
        self.assertAlmostEqual(exact["abstract_nashconv_bb"], 0., places=8)
        self.assertAlmostEqual(exact["original_nashconv_bb"], 0., places=8)
        self.assertLess(abs(identity["original_value_bb"] - exact["original_value_bb"]), .02)
        self.assertLess(abs(identity["original_nashconv_bb"] - exact["original_nashconv_bb"]), .02)
        lossy = quality.run(4, "card")["checkpoints"][-1]
        self.assertLess(lossy["abstract_nashconv_bb"], .02)
        self.assertGreater(lossy["original_nashconv_bb"], 1.)


if __name__ == "__main__":
    unittest.main()
