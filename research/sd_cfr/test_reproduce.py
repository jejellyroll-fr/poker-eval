"""Optional tests for the SD-CFR research runtime."""

import json
import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

from research.sd_cfr.reproduce import mix_at_information_set


class HistoryTests(unittest.TestCase):
    def test_realization_reach_and_iteration_weights(self):
        probabilities = np.array([[1.0, 0.0], [0.0, 1.0]])
        actual = mix_at_information_set([1, 2], [0.9, 0.1], probabilities)
        np.testing.assert_allclose(actual, [0.9 / 1.1, 0.2 / 1.1])
        np.testing.assert_allclose(mix_at_information_set([1, 2], [0, 0], probabilities), [0.5, 0.5])

    def test_seeded_history_round_trip(self):
        script = Path(__file__).with_name("reproduce.py")
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            command = [sys.executable, str(script), "--iterations", "4", "--traversals", "5",
                       "--batch-size", "2", "--hidden-size", "8", "--output", str(output)]
            subprocess.run(command, check=True, capture_output=True, text=True)  # nosec B603  # nosemgrep
            report = json.loads((output / "report.json").read_text())
            self.assertTrue(report["checkpoint_policy_verified"])
            self.assertFalse(report["strategy_network_trained"])
            self.assertGreater(report["checkpoint_bytes"], 0)
            for row in json.loads((output / "policy.json").read_text()):
                self.assertAlmostEqual(sum(action["probability"] for action in row["actions"]), 1.0)


if __name__ == "__main__":
    unittest.main()
