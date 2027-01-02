import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from . import replay_uncertainty_plo as replay

REPORT = (Path(__file__).resolve().parents[2] /
          "benchmarks/baseline/pe_cd_cfr_uncertainty_plo_64_current_v2.json.gz")


class UncertaintyReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(REPORT, "rt") as stream:
            cls.report = json.load(stream)
        cls.spots = replay.river.SPOTS.read_bytes()

    def test_recorded_policies_and_targets(self):
        with patch.object(replay.river, "exact_gap", side_effect=AssertionError("shared oracle")):
            result = replay.verify(self.report, self.spots)
        self.assertEqual(result["verified_frozen_policies"], 45)
        self.assertFalse(result["target_summary"]["0.05"]["uniform_over_cd"]["gate_passed"])

    def test_reject_modified_uncertainty_work_counts(self):
        spot = json.loads(self.spots)["spots"][0]
        game = replay.river.fixture(spot, self.report["parameters"]["hands"])
        run = copy.deepcopy(next(r for r in self.report["spots"][0]["runs"] if r["mode"] == "uncertainty"))
        run["pair_visits"] -= 1
        with self.assertRaisesRegex(ValueError, "pair visit"):
            replay.verify_run(game, run, self.report["parameters"], allow_uncertainty=True)

    def test_reject_incomplete_source_identity_and_false_summary(self):
        report = copy.deepcopy(self.report)
        report["source_sha256"].pop(next(iter(report["source_sha256"])))
        with self.assertRaisesRegex(ValueError, "source identity"):
            replay.verify(report, self.spots)
        summary = replay.paired_summary(report["spots"], report["parameters"]["repeats"])
        self.assertEqual(summary, report["target_summary"])
        report["target_summary"]["0.05"]["uniform_over_cd"]["gate_passed"] = True
        self.assertNotEqual(summary, report["target_summary"])

    def test_v3_requires_native_dependency_identities(self):
        report = copy.deepcopy(self.report)
        report["schema"] = "cd-cfr-uncertainty-comparison/v3"
        with self.assertRaisesRegex(ValueError, "source identity"):
            replay.verify(report, self.spots)
        for name in replay.NATIVE_DEPENDENCIES:
            report["source_sha256"][name] = hashlib.sha256((replay.ROOT / name).read_bytes()).hexdigest()
        result = replay.verify(report, self.spots)
        self.assertEqual(result["verified_frozen_policies"], 45)
        self.assertFalse(set(replay.NATIVE_DEPENDENCIES) & set(result["changed_source_files"]))
        report["source_sha256"].pop(replay.NATIVE_DEPENDENCIES[0])
        with self.assertRaisesRegex(ValueError, "source identity"):
            replay.verify(report, self.spots)


if __name__ == "__main__":
    unittest.main()
