"""Replay the recorded #789 comparisons without rerunning the native solves."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent


class RecordedEvidenceTests(unittest.TestCase):
    def assert_report_equal(self, actual, expected):
        # Floating-point formatting can differ by one ULP across platforms.
        if isinstance(expected, float):
            self.assertIsInstance(actual, (float, int))
            self.assertTrue(math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-15),
                            (actual, expected))
        elif isinstance(expected, dict):
            self.assertIsInstance(actual, dict)
            self.assertEqual(actual.keys(), expected.keys())
            for key in expected:
                self.assert_report_equal(actual[key], expected[key])
        elif isinstance(expected, list):
            self.assertIsInstance(actual, list)
            self.assertEqual(len(actual), len(expected))
            for a, b in zip(actual, expected):
                self.assert_report_equal(a, b)
        else:
            self.assertEqual(actual, expected)

    def test_recorded_comparisons(self):
        cases = (
            ("full", 2500, "f515dccdd9261fbc497882927cf592e1de8f49c4d3791ee0872c151d5c82bf8e"),
            ("raised", 2000, "dd9e0ac8df92f1cb5294ba7ac7fc413a438503a98b4c864232ecc3d5bf6be086"),
        )
        for variant, iteration, digest in cases:
            with self.subTest(variant=variant):
                directory = TESTS / "fixtures" / f"plo4_weighted_native_{variant}"
                command = [sys.executable, str(TESTS / f"plo4_weighted_{variant}_compare.py"),
                           str(directory / "A.log"), str(directory / "B.log")]
                result = subprocess.run(command, capture_output=True, check=True)
                self.assert_report_equal(json.loads(result.stdout),
                                         json.loads((directory / "comparison.json").read_text()))
                report = json.loads(result.stdout)
                self.assertEqual(report["fixture_sha256"], digest)
                self.assertEqual(report["units"], "BB")
                self.assertTrue(report["residuals_within_tolerance"])
                for mode in "ABC":
                    self.assertEqual(report[mode]["iteration"], iteration)

    def test_invalid_fixture_marker_is_refused(self):
        directory = TESTS / "fixtures" / "plo4_weighted_native_raised"
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "B.log"
            data = (directory / "B.log").read_text()
            bad.write_text(data.replace("fixture native-plo4-full-raises/v1", "fixture unknown/v1"))
            result = subprocess.run([sys.executable, str(TESTS / "plo4_weighted_raised_compare.py"),
                                     str(directory / "A.log"), str(bad)], capture_output=True)
            self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
