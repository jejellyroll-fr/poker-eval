import unittest

from .asymmetric_stress import cases, measure
from .operator import direct, sparse


class AsymmetricStressTests(unittest.TestCase):
    def test_measure_rejects_truncated_or_nonfinite_results(self):
        from unittest.mock import patch
        board, variants = cases(8)
        ranges = variants["asymmetric"]
        for bad in ([], [(float("nan"), 0, 0)] * len(ranges[0])):
            with self.subTest(result=bad), patch("research.dsas.asymmetric_stress.sparse",
                                                 return_value=(bad, 0)):
                with self.assertRaisesRegex(ArithmeticError, "shape or value"):
                    measure(ranges, board, 1)
            with self.subTest(reference=bad), patch("research.dsas.asymmetric_stress.direct", return_value=bad):
                with self.assertRaisesRegex(ArithmeticError, "reference result"):
                    measure(ranges, board, 1)
        with self.assertRaises(ValueError):
            measure(ranges, board, 0)

    def test_collisions_and_asymmetry(self):
        board, variants = cases(8)
        for name, ranges in variants.items():
            expected = direct(ranges, board, pot=3, invested=1)
            actual, _ = sparse(ranges, board, pot=3, invested=1)
            for a, b in zip(actual, expected):
                for x, y in zip(a, b):
                    self.assertAlmostEqual(float(x), float(y), delta=1e-10 * max(1., abs(float(y))))
            if name == "zero_joint_support":
                self.assertTrue(all(row == (0, 0, 0) for row in actual))


if __name__ == "__main__":
    unittest.main()
