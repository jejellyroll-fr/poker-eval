import json
import os
from pathlib import Path
import shutil
import subprocess  # nosec B404
import tempfile
import unittest

from .cpu_numeric_budget import KERNEL, ROOT, SOURCE, build_and_run, evaluate, evaluate_updates, reduction_interval
from .numerical_budget import F32


class CpuNumericBudgetTests(unittest.TestCase):
    def test_update_clipping_discount_and_invalid_observations(self):
        updates = []
        for weighted in (False, True):
            for clamp in (False, True):
                regret = (-0.5 if weighted else -1.5)
                average = 0.0 if weighted else -1.5
                updates.append({"weighted": weighted, "clamp": clamp,
                                "regrets": [(max(0.0, regret) if clamp else regret).hex()],
                                "averages": [average.hex()]})
        rows = evaluate_updates([-2.0], [0.5], updates)
        self.assertTrue(all(row["observed_budget_pass"] for row in rows))
        for invalid in (updates[:-1], updates + updates[:1],
                        [dict(updates[0], regrets=["nan"]), *updates[1:]],
                        [dict(updates[0], averages=["0x1p+0"]), *updates[1:]],
                        [dict(updates[0], clamp=0), *updates[1:]]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evaluate_updates([-2.0], [0.5], invalid)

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

    def test_recorded_update_probe(self):
        report = json.loads(Path(__file__).with_name("cpu_numeric_updates_macos_arm64.json").read_text())
        self.assertEqual(report["schema"], "pac-cpu-numeric-probe/v2")
        for kernel in report["cases"]["update_boundaries"]["kernels"]:
            self.assertEqual({(row["weighted"], row["clamp"]) for row in kernel["updates"]},
                             {(False, False), (False, True), (True, False), (True, True)})
            self.assertTrue(all(row["observed_budget_pass"] for row in kernel["updates"]))

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc"), "POSIX C compiler required")
    def test_native_probe_rejects_non_nearest_rounding(self):
        # Run the real probe under a deliberately altered floating-point mode.
        wrapper = '''
#define main probe_main
#include "cpu_numeric_probe.c"
#undef main
int main(int argc, char **argv) {
    int mode = argc > 1 && argv[1][0] == 'u' ? FE_UPWARD : FE_DOWNWARD;
    if (fesetround(mode)) return 77;
    return probe_main(1, argv);
}
'''
        with tempfile.TemporaryDirectory(prefix="pac-rounding-") as temp:
            source = Path(temp) / "rounding.c"
            binary = Path(temp) / "rounding"
            source.write_text(wrapper)
            compiler = str(Path(shutil.which("cc")).resolve())
            # Compile and execute only the temporary test fixture, without a shell.
            subprocess.run([compiler, "-std=c11", "-O2", "-ffp-contract=off", "-fno-fast-math",  # nosec B603  # nosemgrep
                            "-I", str(ROOT / "include"), "-I", str(SOURCE.parent), str(source),
                            str(KERNEL), "-lm", "-o", str(binary)], check=True)
            for mode in ("up", "down"):
                result = subprocess.run([str(binary), mode], input="1\n0x1p+0 0x1p+0\n",  # nosec B603  # nosemgrep
                                        text=True, capture_output=True, check=False)
                if result.returncode == 77:
                    continue  # The host does not support this rounding mode.
                self.assertEqual(result.returncode, 0, result.stderr)
                observed = json.loads(result.stdout)
                self.assertFalse(observed["round_nearest"])
                self.assertEqual(evaluate([1.], [1.], observed)["status"], "unsupported_arithmetic_mode")

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc"), "POSIX C compiler required")
    def test_native_cpu_probe(self):
        report = build_and_run()
        self.assertEqual(report["cases"]["positive"]["status"], "evaluated")
        self.assertIn("scalar", [r["kernel"] for r in report["cases"]["positive"]["kernels"]])
        for case in report["cases"].values():
            if case["status"] == "evaluated":
                for kernel in case["kernels"]:
                    self.assertEqual(len(kernel["updates"]), 4)


if __name__ == "__main__":
    unittest.main()
