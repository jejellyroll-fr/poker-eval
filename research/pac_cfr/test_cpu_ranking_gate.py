import copy
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import unittest

from .cpu_ranking_gate import assess, rank
from .cpu_numeric_budget import PRECISION_PATH, build_and_run
from .numerical_budget import Interval, within_tolerance


class CpuRankingGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(Path(__file__).with_name("cpu_numeric_updates_macos_arm64.json").read_text())

    def test_recorded_cases_and_precision_paths(self):
        self.assertEqual(assess(self.report, "positive", "scalar"), [])
        self.assertEqual(assess(self.report, "zero_positive", "scalar"), [])
        self.assertIn("dot_budget", assess(self.report, "cancellation", "scalar"))
        self.assertIn("normalization_budget", assess(self.report, "thin_mass", "scalar"))
        report = dict(self.report, precision_path=PRECISION_PATH)
        base = {"case": "positive", "kernel": "scalar", "precision_path": PRECISION_PATH,
                "binary_sha256": self.report["binary_sha256"], "elapsed_ns": 20}
        measurements = [base, dict(base, elapsed_ns=10), dict(base, case="cancellation", elapsed_ns=1),
                        dict(base, precision_path="f32->f64"), dict(base, binary_sha256="other")]
        result = rank({PRECISION_PATH: report}, measurements)
        self.assertEqual([r["elapsed_ns"] for r in result["rankings"]["positive"]], [10, 20])
        self.assertEqual(len(result["rejected"]), 3)
        escalated = dict(base, precision_path="f32->f64")
        result = rank({PRECISION_PATH: report, "f32->f64": report}, [base, escalated])
        self.assertEqual(len(result["rankings"]["positive"]), 1)
        self.assertEqual(result["rejected"][0]["reasons"], ["precision_path_mismatch"])
        escalated_report = dict(report, precision_path="f32->f64", binary_sha256="test-build")
        result = rank({PRECISION_PATH: report, "f32->f64": escalated_report},
                      [base, dict(escalated, binary_sha256="test-build")])
        self.assertEqual(len(result["rankings"]["positive"]), 2)

    def test_incomplete_nonfinite_and_failed_evidence(self):
        for change in ("nan", "missing", "update", "shape", "arithmetic"):
            report = copy.deepcopy(self.report)
            case = report["cases"]["positive"]
            row = case["kernels"][0]
            if change == "nan":
                row["dot_observed"] = float("nan")
            elif change == "missing":
                del row["dot_budget_pass"]
            elif change == "update":
                row["updates"][0]["bound_budget_pass"] = False
            elif change == "shape":
                row["normalization"].pop()
            else:
                case["arithmetic"]["gradual_f32"] = False
            with self.subTest(change=change):
                self.assertTrue(assess(report, "positive", row["kernel"]))

    def test_declared_budgets_at_both_sides_of_boundary(self):
        for absolute, relative in (("1e-12", "1e-12"), ("1e-6", "1e-5")):
            reference = Fraction(3, 2)
            limit = Fraction(absolute) + Fraction(relative) * reference
            epsilon = limit / 1000
            for sign in (-1, 1):
                for error, expected in ((limit - epsilon, True), (limit, True), (limit + epsilon, False)):
                    with self.subTest(absolute=absolute, sign=sign, error=error):
                        point = Interval.point(reference + sign * error)
                        self.assertEqual(within_tolerance(point, reference, absolute=absolute,
                                                          relative=relative), expected)

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc"), "POSIX C compiler required")
    def test_native_report_identifies_path(self):
        report = build_and_run()
        self.assertEqual(report["precision_path"], PRECISION_PATH)
        self.assertEqual(assess(report, "positive", "scalar"), [])


if __name__ == "__main__":
    unittest.main()
