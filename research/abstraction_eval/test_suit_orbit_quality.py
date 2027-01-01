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
            orbit.make_deals(hands, weights, orbit.BOARD[:-1])
        with self.assertRaisesRegex(ValueError, "board"):
            orbit.orbit_map(hands, weights, ("2d", "7s", "Js", "Qs", "As"))

    def test_weight_rescaling(self):
        hands, weights = orbit.fixture(4)
        baseline, _ = orbit.make_deals(hands, weights)
        scaled, _ = orbit.make_deals(hands, [[w * 1e200 for w in seat] for seat in weights])
        for a, b in zip(baseline, scaled):
            self.assertEqual(a[:3], b[:3])
            self.assertAlmostEqual(a[3], b[3])

    def test_recorded_comparisons(self):
        report = json.loads(Path(__file__).with_name("suit_orbit_quality_results.json").read_text())
        self.assertEqual([(r["hole_cards"], r["variant"]) for r in report["comparisons"]],
                         [(size, variant) for size in (4, 5, 6)
                          for variant in ("exact", "lossless_suit", "lossy_card", "action", "combined")])
        for r in report["comparisons"]:
            self.assertGreater(r["traced_peak_bytes"], 0)
            self.assertGreater(r["matrix_bytes"], 0)
            if r["variant"] in ("exact", "lossless_suit"):
                self.assertLess(r["original_nashconv_bb"], 1e-8)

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
            self.assertEqual(case, json.loads(json.dumps(orbit.run(case["specification"]["hole_cards"]))))
            self.assertLess(case["equilibrium"]["original_nashconv_bb"], 1e-8)
            self.assertEqual(case["abstract_plan_counts"], [16, 16])


if __name__ == "__main__":
    unittest.main()
