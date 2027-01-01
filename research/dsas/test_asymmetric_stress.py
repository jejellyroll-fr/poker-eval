import unittest

from .asymmetric_stress import cases
from .operator import direct, sparse


class AsymmetricStressTests(unittest.TestCase):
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
