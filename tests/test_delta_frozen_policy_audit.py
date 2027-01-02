"""Independent pairwise audit of exported fixed-bet policies."""
import copy
import json
import os
from pathlib import Path
import subprocess  # nosec B404
import sys
import tempfile
import unittest

from benchmarks.solver.audit_delta_frozen_policy import audit


class FrozenPolicyAuditTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("PE_PLO4_CERTIFY"), "native certifier not supplied")
    def test_native_exact_and_delta_profiles(self):
        for path in ("--solve", "--solve-delta-sweep"):
            for preset in ("cfr+", "dcfr", "hs-pcfr+-30"):
                command = [os.environ["PE_PLO4_CERTIFY"], path, "--independent-br",  # nosec B603
                           "--include-frozen-policy", "--combos", "16", "--max-iterations", "16",
                           "--weighted", "--preset", preset]
                with self.subTest(path=path, preset=preset):
                    result = subprocess.run(command, capture_output=True, text=True, check=True)  # nosec B603
                    report = json.loads(result.stdout)
                    self.assertTrue(audit(report)["passed"])
                    changed = copy.deepcopy(report)
                    changed["frozen_policy"]["action1_by_infoset"] = [[0.] * 16 for _ in range(4)]
                    self.assertFalse(audit(changed)["passed"])

    @unittest.skipUnless(os.environ.get("PE_PLO4_CERTIFY"), "native certifier not supplied")
    def test_export_requires_bounded_independently_evaluated_solve(self):
        for args in (("--include-frozen-policy",),
                     ("--solve", "--independent-br", "--include-frozen-policy", "--combos", "129")):
            result = subprocess.run([os.environ["PE_PLO4_CERTIFY"], *args],  # nosec B603
                                    capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)

    @unittest.skipUnless(os.environ.get("PE_PLO4_CERTIFY"), "native certifier not supplied")
    def test_campaign_retains_replayable_pairwise_evidence(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "campaign.json"
            command = [sys.executable, str(root / "benchmarks/solver/plo4_delta_time_to_target.py"),
                       "--solver", os.environ["PE_PLO4_CERTIFY"], "--presets", "cfr+", "--combos", "16",
                       "--checkpoints", "4,8", "--targets", "1000", "--repeats", "1",
                       "--independent-br", "--pairwise-audit", "--output", str(output)]
            subprocess.run(command, cwd=root, capture_output=True, check=True)  # nosec B603
            report = json.loads(output.read_text())
            self.assertEqual(report["schema"], "pe-plo4-delta-time-target/v4")
            for lane in ("exact", "delta"):
                for checkpoint in report["cases"][0]["samples"][0][lane]:
                    self.assertTrue(audit(checkpoint["pairwise_input"])["passed"])
                    self.assertAlmostEqual(checkpoint["process_seconds"],
                        checkpoint["native_process_seconds"] + checkpoint["pairwise_seconds"])

    def test_invalid_export_is_rejected(self):
        report = {"board": "Ks9d4c2hTs", "combos_per_range": 1,
                  "frozen_policy": {"schema": "pe-fixed-bet-policy/v1", "pot": 10,
                                    "bet": 5, "big_blind": 2,
                                    "hands": [{"mask": 1, "weight": 1}],
                                    "action1_by_infoset": [[0.5]] * 4}}
        with self.assertRaisesRegex(ValueError, "hand mask"):
            audit(report)


if __name__ == "__main__":
    unittest.main()
