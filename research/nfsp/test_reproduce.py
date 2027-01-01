"""Optional integration test. Requires the OpenSpiel/PyTorch research runtime."""

import json
import math
import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import unittest
from pathlib import Path


class NFSPIntegrationTest(unittest.TestCase):
    def test_seeded_training_and_checkpoint_policy(self):
        script = Path(__file__).with_name("reproduce.py")
        with tempfile.TemporaryDirectory() as temporary:
            outputs = []
            for index in range(2):
                output = Path(temporary) / str(index)
                command = [sys.executable, str(script), "--episodes", "300", "--seed", "7",
                           "--hidden-size", "16", "--batch-size", "8", "--learn-every", "8",
                           "--buffer-capacity", "256", "--output", str(output)]
                subprocess.run(command, check=True, capture_output=True, text=True)  # nosec B603  # nosemgrep
                report = json.loads((output / "report.json").read_text())
                self.assertTrue(report["checkpoint_policy_verified"])
                self.assertFalse(report["checkpoint_resume_training"])
                self.assertTrue(all(count > 0 for count in report["reservoir_samples"]))
                self.assertTrue(math.isfinite(report["exploitability"]))
                self.assertGreater(report["checkpoint_bytes"], 0)
                rows = json.loads((output / "policy.json").read_text())
                for row in rows:
                    probabilities = [action["probability"] for action in row["actions"]]
                    self.assertTrue(all(p >= 0 for p in probabilities))
                    self.assertAlmostEqual(sum(probabilities), 1.0)
                outputs.append((rows, report["exploitability"]))
            self.assertEqual(outputs[0], outputs[1])


if __name__ == "__main__":
    unittest.main()
