"""Offline validation of comparison output and experiment parameters."""

import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import unittest
from pathlib import Path


class ComparisonValidationTests(unittest.TestCase):
    def test_invalid_runs_never_overwrite_existing_evidence(self):
        script = Path(__file__).with_name("compare.py")
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "results"
            output.mkdir()
            evidence = output / "summary.json"
            evidence.write_text("frozen evidence")
            for options, message in (([], "new directory"),
                                     (["--seeds", "1", "1"], "unique"),
                                     (["--alpha", "nan"], "invalid discount"),
                                     (["--iterations", "0"], "positive")):
                result = subprocess.run(  # nosec B603  # nosemgrep
                    [sys.executable, str(script), "--output", str(output), *options],
                    capture_output=True, text=True, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(evidence.read_text(), "frozen evidence")


if __name__ == "__main__":
    unittest.main()
