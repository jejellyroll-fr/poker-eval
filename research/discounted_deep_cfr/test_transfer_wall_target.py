import copy
import json
import os
import subprocess  # nosec B404
import sys
import tempfile
import time
import unittest
from pathlib import Path

from research.discounted_deep_cfr.transfer_plo4 import load_manifest
from research.discounted_deep_cfr.transfer_wall_target import audit, crossings

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/sequence_form/fixtures/plo4_transfer_v1.json"


class WallTargetTest(unittest.TestCase):
    def test_crossings_preserve_censoring(self):
        points = [{"iteration": 1, "wall_seconds": 2, "pot_fraction": 0.2},
                  {"iteration": 5, "wall_seconds": 4, "pot_fraction": 0.1}]
        result = crossings(points, [0.1, 0.05])
        self.assertEqual(result["0.1"]["iteration"], 5)
        self.assertEqual(result["0.05"]["status"], "censored")

    def test_worker_and_audit(self):
        manifest, identity = load_manifest(FIXTURE)
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "worker.json"
            command = [sys.executable, "-m", "research.discounted_deep_cfr.transfer_wall_target",
                       "--worker", "--fixture", str(FIXTURE), "--output", str(output),
                       "--split", manifest["evaluation"][0]["name"], "--checkpoints", "1", "2",
                       "--traversals", "4", "--started-ns", str(time.monotonic_ns())]
            env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
            subprocess.run(command, cwd=ROOT, env=env, check=True)  # nosec B603  # nosemgrep
            report = json.loads(output.read_text())
            audit(report, manifest, identity)
            self.assertLess(report["checkpoints"][0]["wall_seconds"],
                            report["checkpoints"][1]["wall_seconds"])
            altered = copy.deepcopy(report)
            altered["checkpoints"][1]["wall_seconds"] = 0
            with self.assertRaisesRegex(ValueError, "wall times"):
                audit(altered, manifest, identity)
            altered = copy.deepcopy(report)
            altered["checkpoints"][0]["policy_sha256"] = "invalid"
            with self.assertRaisesRegex(ValueError, "policy hash"):
                audit(altered, manifest, identity)


if __name__ == "__main__":
    unittest.main()
