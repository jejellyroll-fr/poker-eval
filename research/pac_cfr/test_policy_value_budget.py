from fractions import Fraction
import os
import shutil
import unittest

from .cpu_numeric_budget import build_and_run
from .policy_value_budget import policy_value, report_values


def kernel(policy, normalized=True):
    return {"normalized": normalized, "policy": [float(p).hex() for p in policy]}


class PolicyValueBudgetTests(unittest.TestCase):
    def test_exact_projection_and_bound(self):
        result = policy_value([1., 1., -2.], [1., 3., 100.], kernel([.5, .5, 0]))
        self.assertEqual(Fraction(result["reference"]), 2)
        self.assertEqual(Fraction(result["observed"]), 2)
        self.assertTrue(result["observed_budget_pass"])
        self.assertTrue(result["budget_pass"])
        low, high = map(Fraction, result["bound"])
        self.assertLessEqual(low, 2)
        self.assertGreaterEqual(high, 2)

    def test_zero_thin_and_invalid_support(self):
        self.assertEqual(policy_value([-1.], [2.], kernel([], False))["status"], "zero_mass_refused")
        self.assertEqual(policy_value([2.**-149], [2.], kernel([1.]))["status"], "unverified_thin_mass")
        self.assertEqual(policy_value([2.**-150], [2.], kernel([], False))["status"], "input_support_lost")
        with self.assertRaisesRegex(ValueError, "zero positive support"):
            policy_value([1., -1.], [1., 2.], kernel([1., 2.**-149]))
        with self.assertRaisesRegex(ValueError, "normalization bound"):
            policy_value([1., 1.], [1., 2.], kernel([.6, .4]))
        with self.assertRaises(ValueError):
            policy_value([1.], [float("inf")], kernel([1.]))

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc"), "POSIX C compiler required")
    def test_native_report_projection(self):
        report = build_and_run()
        result = report_values(report)
        self.assertEqual(result["cases"]["positive"]["scalar"]["status"], "bounded")
        self.assertEqual(result["cases"]["zero_positive"]["scalar"]["status"], "zero_mass_refused")
        thin = result["cases"]["thin_mass"]["scalar"]
        self.assertEqual(thin["status"], "bounded")
        self.assertFalse(thin["budget_pass"])


if __name__ == "__main__":
    unittest.main()
