import copy
import gzip
import json
from pathlib import Path
import unittest

from research.cd_cfr import replay_plo_certificates as replay

REPORT = Path(__file__).resolve().parents[2] / "benchmarks/baseline/pe_cd_cfr_plo_rivers.json.gz"


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(REPORT, "rt") as stream:
            cls.report = json.load(stream)
        cls.spots = replay.campaign.SPOTS.read_bytes()
        spot = json.loads(cls.spots)["spots"][0]
        cls.game = replay.campaign.fixture(spot, cls.report["parameters"]["hands"])

    def test_recorded_snapshots(self):
        result = replay.verify(self.report, self.spots)
        self.assertEqual(result["verified_frozen_policies"], 105)
        self.assertFalse(result["historical_checkpoints_verified"])

    def test_reject_tampered_policy_certificate_and_identity(self):
        original = self.report["spots"][0]["runs"][0]
        for field in ("policy", "gap", "identity", "version"):
            run = copy.deepcopy(original)
            if field == "policy":
                run["best_policy"][0] = float("nan")
            elif field == "gap":
                run["best_nashconv"] = "0"
            elif field == "identity":
                run["best_snapshot"]["strategy_hash"] ^= 1
            else:
                run["best_snapshot"]["policy_version"] = 0
            with self.assertRaises(ValueError):
                replay.verify_run(self.game, run)

    def test_reject_changed_source_and_missing_runs(self):
        with self.assertRaises(ValueError):
            replay.verify(self.report, self.spots + b" ")
        report = copy.deepcopy(self.report)
        report["spots"][0]["runs"].pop()
        with self.assertRaises(ValueError):
            replay.verify(report, self.spots)


if __name__ == "__main__":
    unittest.main()
