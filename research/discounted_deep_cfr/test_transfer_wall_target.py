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
from research.discounted_deep_cfr.summarize_transfer_wall import distribution, rss_bytes, summarize

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/sequence_form/fixtures/plo4_transfer_v1.json"


class WallTargetTest(unittest.TestCase):
    def test_summary_preserves_spread_and_censoring(self):
        runs = []
        for seed, wall, hit in ((1, 2., True), (2, 4., False), (3, 6., True)):
            runs.append({"config": {"variant": "v", "baseline": "b", "seed": seed},
                         "fixture_sha256": "f", "split": "s", "rss_unit": "KiB",
                         "peak_rss_native": seed, "checkpoints": [
                             {"wall_seconds": wall, "pot_fraction": .2}],
                         "targets": {"0.1": {"status": "reached" if hit else "censored",
                                             "wall_seconds": wall if hit else None}}})
        group = summarize({"schema": "plo4-transfer-wall-campaign/v1",
                           "fixture_sha256": "f", "runs": runs})["groups"][0]
        self.assertEqual(group["peak_rss_bytes"], distribution([1024, 2048, 3072]))
        self.assertEqual(group["targets"]["0.1"]["wall_seconds_on_hits"], distribution([2., 6.]))
        self.assertIsNone(group["targets"]["0.1"]["per_seed_wall_seconds"]["2"])
        self.assertIsNone(group["targets"]["0.1"]["reference_certified_seconds_on_hits"])
        with self.assertRaises(ValueError):
            rss_bytes({"rss_unit": "unknown", "peak_rss_native": 1})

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
