"""Offline validation of comparison output and experiment parameters."""

import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.discounted_deep_cfr.compare import variant_alpha


class ComparisonValidationTests(unittest.TestCase):
    def test_variant_alpha_preserves_shared_ablation(self):
        self.assertEqual(variant_alpha("discounted", 2.0, 2.3), 2.0)
        self.assertEqual(variant_alpha("predictive", 2.0, 2.3), 2.3)
        self.assertEqual(variant_alpha("predictive", 2.0, None), 2.0)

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
                                     (["--predictive-alpha", "nan"], "invalid discount"),
                                     (["--iterations", "0"], "positive")):
                result = subprocess.run(  # nosec B603  # nosemgrep
                    [sys.executable, str(script), "--output", str(output), *options],
                    capture_output=True, text=True, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(evidence.read_text(), "frozen evidence")


if __name__ == "__main__":
    unittest.main()
