import os
from pathlib import Path
import unittest

from research.population_calibration.plo4_observation_impact import evaluate, fixture, score


class ObservationImpactTests(unittest.TestCase):
    def test_equal_frequency_and_distinct_hidden_assignments(self):
        spec = fixture()
        for model in spec["models"]:
            self.assertAlmostEqual(sum(w*p for w, p in zip(
                (.2, .8), model["fold_predictions"])), .8)
            self.assertAlmostEqual(sum(model["baseline_reach"]), 1.)
            self.assertAlmostEqual(sum(model["candidate_reach"]), 1.)
        a, b = spec["hands"][:2]
        self.assertEqual((a["candidate"]["fold"] + b["candidate"]["fold"]) / 2, .5)
        # Swapping the two equally weighted assignments preserves frequency.
        original = (a["ev"]["fold"] + b["ev"]["call"]) / 2
        swapped = (a["ev"]["call"] + b["ev"]["fold"]) / 2
        self.assertNotEqual(original, swapped)

    def test_scoring_and_zero_exposure(self):
        result = score([.5], [[2, 4]])
        self.assertAlmostEqual(result["brier"], .25)
        with self.assertRaises(ValueError):
            score([.5], [[0, 0]])
        with self.assertRaises(ValueError):
            score([1.], [[1, 1]])

    @unittest.skipUnless(os.environ.get("PE_POPULATION_ROBUST"), "native evaluator not supplied")
    def test_paired_native_impact_and_shift_abstention(self):
        report = evaluate(Path(os.environ["PE_POPULATION_ROBUST"]))
        self.assertAlmostEqual(report["models"]["nominal"]["paired_delta"], -3.)
        self.assertAlmostEqual(report["models"]["shifted"]["paired_delta"], -2.8)
        self.assertAlmostEqual(report["nominal_paired_delta_bb"], -2.96)
        self.assertAlmostEqual(report["worst_paired_delta_bb"], -3.)
        self.assertAlmostEqual(report["mix_total_variation"], .2)
        self.assertTrue(report["abstain"])
        self.assertLess(report["models"]["shifted"]["held_out_score"]["brier"],
                        report["models"]["nominal"]["held_out_score"]["brier"])


if __name__ == "__main__":
    unittest.main()
