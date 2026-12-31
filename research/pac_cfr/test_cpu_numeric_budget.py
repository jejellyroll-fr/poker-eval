import json
import os
from pathlib import Path
import shutil
import unittest

from .cpu_numeric_budget import build_and_run, evaluate, reduction_interval
from .numerical_budget import F32


class CpuNumericBudgetTests(unittest.TestCase):
    def test_invalid_operation_bound(self):
        for operations in (0, 2**24):
            with self.assertRaises(ValueError):
                reduction_interval([1], F32, operations)

    def test_out_of_bound_and_unsupported_mode(self):
        observed = {"round_nearest": True, "gradual_f32": True, "gradual_f64": True,
                    "flt_eval_method": 0, "kernels": [
                        {"kernel": "scalar", "dot": "0x1p+0", "positive_sum": "0x1p+0",
                         "normalized": True, "policy": ["0x1p+0"]}]}
        self.assertEqual(evaluate([1.], [1.], observed)["status"], "evaluated")
        observed["kernels"][0]["dot"] = "0x1p+2"
        with self.assertRaises(ValueError):
            evaluate([1.], [1.], observed)
        observed["round_nearest"] = False
        self.assertEqual(evaluate([1.], [1.], observed)["status"], "unsupported_arithmetic_mode")

    def test_recorded_cpu_probe(self):
        report = json.loads(Path(__file__).with_name("cpu_numeric_budget_macos_arm64.json").read_text())
        cases = report["cases"]
        self.assertEqual(cases["positive"]["status"], "evaluated")
        for row in cases["cancellation"]["kernels"]:
            self.assertFalse(row["dot_budget_pass"])
        for row in cases["zero_positive"]["kernels"]:
            self.assertEqual(row["normalization_status"], "zero_mass_refused")

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc"), "POSIX C compiler required")
    def test_native_cpu_probe(self):
        report = build_and_run()
        self.assertEqual(report["cases"]["positive"]["status"], "evaluated")
        self.assertIn("scalar", [r["kernel"] for r in report["cases"]["positive"]["kernels"]])


if __name__ == "__main__":
    unittest.main()
