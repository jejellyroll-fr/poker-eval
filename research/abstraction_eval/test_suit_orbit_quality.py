"""Regression tests for the lossless suit-swap lift."""
import json
from pathlib import Path
import unittest

from research.abstraction_eval import suit_orbit_quality as orbit


class SuitOrbitTests(unittest.TestCase):
    def test_closed_weighted_ranges(self):
        for size in (4, 5, 6):
            hands, weights = orbit.fixture(size)
            buckets = orbit.orbit_map(hands, weights)
            self.assertEqual(buckets, [[0, 0, 1, 1], [0, 0, 1, 1]])
            for seat in hands:
                for hand in seat:
                    self.assertEqual(orbit.swapped(orbit.swapped(hand)), hand)

    def test_reject_invalid_symmetry(self):
        hands, weights = orbit.fixture(4)
        weights[0][0] = 2.
        with self.assertRaisesRegex(ValueError, "closed"):
            orbit.orbit_map(hands, weights)
        hands, weights = orbit.fixture(4)
        hands[0].pop()
        weights[0].pop()
        with self.assertRaisesRegex(ValueError, "closed"):
            orbit.orbit_map(hands, weights)
        hands, weights = orbit.fixture(4)
        with self.assertRaisesRegex(ValueError, "board"):
            orbit.orbit_map(hands, weights, ("2d", "7s", "Js", "Qs", "As"))

    def test_original_responses_match_quotient(self):
        for size in (4, 5, 6):
            result = orbit.run(size)
            self.assertEqual(result["abstract_plan_counts"], [16, 16])
            self.assertEqual(result["original_plan_counts"], [256, 256])
            self.assertLess(result["equilibrium"]["original_nashconv_bb"], 1e-8)
            probe = result["symmetric_probe"]
            self.assertGreater(probe["original_nashconv_bb"], 1.)
            for a, b in zip(probe["abstract_gains_bb"], probe["original_gains_bb"]):
                self.assertAlmostEqual(a, b, places=10)

    def test_recorded_results(self):
        report = json.loads(Path(__file__).with_name("suit_orbit_quality_results.json").read_text())
        self.assertEqual([c["specification"]["hole_cards"] for c in report["cases"]], [4, 5, 6])
        for case in report["cases"]:
            self.assertLess(case["equilibrium"]["original_nashconv_bb"], 1e-8)
            self.assertEqual(case["abstract_plan_counts"], [16, 16])


if __name__ == "__main__":
    unittest.main()
