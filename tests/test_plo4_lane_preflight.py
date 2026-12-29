"""Exercise the actual lane A preflight and its allocation guard."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SOLVER = sys.argv.pop(1)


class LanePreflightTests(unittest.TestCase):
    def run_lane(self, *args):
        return subprocess.run(
            [SOLVER, "--bet-fractions", "0.5", "--raise-fractions", "none",
             "--combos", "4", *map(str, args)],
            text=True, capture_output=True, check=False,
        )

    def test_budget_boundary_and_no_artifacts(self):
        result = self.run_lane("--preflight-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["verdict"], "fits")
        self.assertGreater(report["slots"], 0)
        peak = report["host_peak_bytes"]
        result = self.run_lane("--preflight-only", "--preflight-host-bytes", peak)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_lane("--preflight-only", "--preflight-host-bytes", peak - 1)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(json.loads(result.stdout)["verdict"], "exceeds")
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            result = self.run_lane("--preflight-host-bytes", "1",
                                   "--tree-manifest", manifest)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(manifest.exists())
            result = self.run_lane("--preflight-only", "--tree-manifest", manifest)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(manifest.exists())

    def test_solve_and_precision(self):
        for precision in ("f64", "f32", "fixed16", "adaptive"):
            with self.subTest(precision=precision):
                result = self.run_lane("--preflight-only", "--precision", precision)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["verdict"], "fits")
        result = self.run_lane("--iterations", "1", "--exploitability-interval", "1",
                               "--preflight-host-bytes", "1000000000")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["schema"], "pe-plo4-lane-a/v6")


if __name__ == "__main__":
    unittest.main()
