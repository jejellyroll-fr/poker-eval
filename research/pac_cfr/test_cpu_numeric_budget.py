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

    def test_invalid_vectors_and_probe_results_are_rejected(self):
        def observation(**changes):
            kernel = {"kernel": "scalar", "dot": "0x1p+0", "positive_sum": "0x1p+0",
                      "normalized": True, "policy": ["0x1p+0"]}
            kernel.update(changes)
            return {"round_nearest": True, "gradual_f32": True, "gradual_f64": True,
                    "flt_eval_method": 0, "kernels": [kernel]}

        for left, right in (([], []), ([1.], []), ([float("nan")], [1.]),
                            ([1.], [float("inf")]), ([1e300], [1.])):
            with self.subTest(left=left, right=right), self.assertRaises(ValueError):
                evaluate(left, right, observation())
        for changes in ({"dot": "nan"}, {"positive_sum": "inf"}, {"policy": ["nan"]},
                        {"policy": []}, {"policy": ["-0x1p-1"]},
                        {"normalized": 1}, {"normalized": False, "policy": ["0x0p+0"]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                evaluate([1.], [1.], observation(**changes))

        # A tiny fabricated positive mass can fit the conservative reduction
        # interval, but cannot arise from an exactly zero positive support.
        with self.assertRaises(ValueError):
            evaluate([0.], [1.], observation(dot="0x0p+0", positive_sum="0x1p-149"))

    def test_thin_mass_still_validates_policy_shape_and_finiteness(self):
        observed = {"round_nearest": True, "gradual_f32": True, "gradual_f64": True,
                    "flt_eval_method": 0, "kernels": [
                        {"kernel": "scalar", "dot": "0x1p-149", "positive_sum": "0x1p-149",
                         "normalized": True, "policy": ["0x1p+0"]}]}
        result = evaluate([2.**-149], [1.], observed)
        self.assertEqual(result["kernels"][0]["normalization"][0]["status"], "unverified_thin_mass")
        observed["kernels"][0]["policy"] = ["inf"]
        with self.assertRaises(ValueError):
            evaluate([2.**-149], [1.], observed)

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
