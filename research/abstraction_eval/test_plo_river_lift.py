import unittest

from research.abstraction_eval.plo_river_lift import (
    deals, fixture, matrix_value, plans, replay, solve)


class RiverLiftTest(unittest.TestCase):
    def test_identity_and_lift_coverage(self):
        for size in (4, 5, 6):
            for kind in ("identity", "card", "action", "combined"):
                with self.subTest(size=size, kind=kind):
                    result = solve(size, kind)
                    self.assertLessEqual(result["abstract_nashconv_bb"], 1e-8)
                    self.assertEqual(result["missing_original_rows"], 0)
                    self.assertEqual(list(map(len, result["lifted_rows"])), [6, 6])
                    self.assertAlmostEqual(result["abstract_value_bb"], result["original_value_bb"])
                    if kind == "identity":
                        self.assertLessEqual(result["original_nashconv_bb"], 1e-8)
                    if kind == "combined":
                        self.assertGreater(result["original_nashconv_bb"], 1.)

    def test_matrix_matches_direct_tree_for_all_pure_plans(self):
        hands, weights = fixture(4)
        ds, _ = deals(hands, weights)
        buckets = [list(range(3)), list(range(3))]
        for restrict in (False, True):
            p0, p1 = plans(buckets, restrict)
            for a in p0:
                for b in p1:
                    full = [a.copy(), b.copy()]
                    if restrict:
                        full[0].update({("open0", i): 0. for i in range(3)})
                    self.assertAlmostEqual(matrix_value(ds, buckets, a, b, restrict),
                                           replay(ds, buckets, full))

    def test_bad_ranges_refused(self):
        hands, weights = fixture(4)
        weights[0][0] = -1
        with self.assertRaises(ValueError):
            deals(hands, weights)
        with self.assertRaises(ValueError):
            fixture(7)


if __name__ == "__main__":
    unittest.main()
