"""Compare the native sampled CLI with the independent rational smoke oracle."""
import json
from fractions import Fraction
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from multiway_smoke import solve

HERE = Path(__file__).resolve().parent
BIN = os.environ.get("PE_MULTIBOARD_SAMPLE_BIN")


@unittest.skipUnless(BIN, "set PE_MULTIBOARD_SAMPLE_BIN to the native executable")
class NativeSampleCliTests(unittest.TestCase):
    def run_cli(self, fixture, *args):
        return subprocess.run([BIN, "--fixture", str(fixture), *args],
                              text=True, capture_output=True, timeout=60)

    def test_sampled_games_against_rational_oracle(self):
        for name in ("five-player-bomb-smoke-v1.json", "six-player-plo4-smoke-v1.json"):
            with self.subTest(fixture=name):
                path = HERE / name
                args = ("--samples", "3", "--seed", "123")
                run = self.run_cli(path, *args)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stdout, self.run_cli(path, *args).stdout)
                report = json.loads(run.stdout)
                self.assertEqual(report["schema"], "pe-multiboard-sampled-report/v1")
                self.assertEqual(sum(d["weight"] for d in report["deals"]), 3)
                fixture = json.loads(path.read_text())
                private = fixture["deals"][0]["private"]
                fixture["deals"] = [
                    {"private": private, "weight": d["weight"],
                     "boards": [[b[i:i+2] for i in range(0, 10, 2)] for b in d["boards"]]}
                    for d in report["deals"]]
                oracle = solve(fixture)
                for p, row in enumerate(report["players"]):
                    self.assertAlmostEqual(row["policy_ev"], float(Fraction(oracle["profile_ev"][p])), places=10)
                    self.assertAlmostEqual(row["br_gap"], float(Fraction(oracle["unilateral_gaps"][p])), places=10)
                self.assertAlmostEqual(sum(r["policy_ev"] for r in report["players"]), 0, places=10)

    def test_rejects_bad_inputs_and_budget(self):
        path = HERE / "five-player-bomb-smoke-v1.json"
        for args in (("--samples", "0"), ("--capacity", "0"), ("--seed", "-1"),
                     ("--samples", "3", "--capacity", "1"), ("--max-br-nodes", "1")):
            with self.subTest(args=args):
                run = self.run_cli(path, *args)
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(run.stdout, "")
        fixture = json.loads(path.read_text())
        fixture["deals"][0]["boards"][0][0] = fixture["deals"][0]["private"][0][0]
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "bad.json"
            bad.write_text(json.dumps(fixture))
            self.assertNotEqual(self.run_cli(bad).returncode, 0)

    def test_repeated_study(self):
        run = subprocess.run([sys.executable, str(HERE / "sample_study.py"), "--binary", BIN,
                              "--samples", "3", "--seeds", "123", "456"],
                             text=True, capture_output=True, check=True, timeout=60)
        report = json.loads(run.stdout)
        self.assertEqual(report["schema"], "pe-multiboard-sampled-study/v1")
        self.assertEqual(len(report["fixtures"]), 2)
        for fixture in report["fixtures"]:
            self.assertEqual([r["seed"] for r in fixture["runs"]], [123, 456])
            self.assertEqual(len(fixture["gap_ranges"]), len(fixture["runs"][0]["players"]))


if __name__ == "__main__":
    unittest.main()
