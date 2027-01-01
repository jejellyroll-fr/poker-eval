import copy
from fractions import Fraction
import gzip
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from research.cd_cfr import replay_selective_plo as replay


REPORT = (Path(__file__).resolve().parents[2] /
          "benchmarks/baseline/pe_cd_cfr_selective_plo_macos_arm64.json.gz")


class SelectiveReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(REPORT, "rt") as stream:
            cls.report = json.load(stream)
        cls.spots = replay.river.SPOTS.read_bytes()
        cls.game = replay.river.fixture(json.loads(cls.spots)["spots"][0],
                                        cls.report["parameters"]["hands"])

    def test_recorded_policies(self):
        with patch.object(replay.river, "exact_gap", side_effect=AssertionError("shared oracle")):
            result = replay.verify(self.report, self.spots)
        self.assertEqual(result["verified_frozen_policies"], 30)

    def test_reject_tampered_runs(self):
        original = self.report["spots"][0]["runs"][0]
        for field in ("policy", "snapshot", "gap", "visits", "pairs", "checkpoint", "target"):
            run = copy.deepcopy(original)
            if field == "policy":
                run["best_policy"][0] = float("nan")
            elif field == "snapshot":
                run["best_snapshot"]["strategy_hash"] ^= 1
            elif field == "gap":
                run["best_nashconv"] = str(Fraction(run["best_nashconv"]) + 1)
            elif field == "visits":
                run["visits"][0] -= 1
            elif field == "pairs":
                run["pair_visits"] += 1
            elif field == "checkpoint":
                run["checkpoints"][1]["iteration"] = run["checkpoints"][0]["iteration"]
            else:
                run["targets"]["0.05"]["censored"] = not run["targets"]["0.05"]["censored"]
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay.verify_run(self.game, run, self.report["parameters"])

    def test_reject_missing_runs_and_summary(self):
        for field in ("runs", "summary", "source"):
            report = copy.deepcopy(self.report)
            if field == "runs":
                report["spots"][0]["runs"].pop()
            elif field == "summary":
                report["target_summary"]["0.05"]["paired_hits"] += 1
            else:
                report["spots_sha256"] = "0" * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay.verify(report, self.spots)


if __name__ == "__main__":
    unittest.main()
