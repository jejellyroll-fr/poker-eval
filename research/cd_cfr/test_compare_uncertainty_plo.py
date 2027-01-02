import os
import gzip
import json
import unittest
from fractions import Fraction as F
from pathlib import Path

from . import compare_uncertainty_plo as comparison
from .test_plo_river_campaign import small_game
from .uncertainty_priority import GapPriority


class ComparisonTest(unittest.TestCase):
    def test_recorded_policies_and_targets(self):
        root = Path(__file__).resolve().parents[2]
        archive = root / "benchmarks/baseline/pe_cd_cfr_uncertainty_plo_64_macos_arm64.json.gz"
        with gzip.open(archive, "rt") as stream:
            report = json.load(stream)
        self.assertEqual(report["target_summary"], comparison.summarize(report["spots"], report["parameters"]["repeats"]))
        spots = json.loads(comparison.study.river.SPOTS.read_text())["spots"]
        for spot, record in zip(spots, report["spots"], strict=True):
            game = comparison.study.river.fixture(spot, report["parameters"]["hands"])
            self.assertEqual(record["game_hash"], game["game_hash"])
            for run in record["runs"]:
                gap = comparison.study.best_response_gap(game, run["best_policy"])
                self.assertEqual(gap, F(run["best_nashconv"]))
                self.assertEqual(gap, min(F(p["nashconv"]) for p in run["checkpoints"]))
                self.assertEqual(sum(run["visits"]), run["updates"])
                for fraction in comparison.study.river.TARGET_POT_FRACTIONS:
                    threshold = F(str(fraction)) * 2 * game["half"]
                    hit = next((p for p in run["checkpoints"] if F(p["nashconv"]) <= threshold), None)
                    self.assertEqual(hit, run["targets"][str(fraction)]["first_checkpoint"])

    def test_summary_preserves_censored_pairs(self):
        runs = []
        for mode, seconds in (("uniform", 2.), ("selective", 1.), ("uncertainty", None)):
            hit = {"seconds": seconds} if seconds else None
            runs.append({"repeat": 0, "mode": mode, "targets": {
                str(f): {"first_checkpoint": hit} for f in comparison.study.river.TARGET_POT_FRACTIONS}})
        summary = comparison.summarize([{"runs": runs}], 1)
        for row in summary.values():
            self.assertTrue(row["uniform_over_cd"]["gate_passed"])
            self.assertEqual(row["uncertainty_over_cd"]["censored_pairs"], 1)
            self.assertFalse(row["uncertainty_over_cd"]["gate_passed"])
        with self.assertRaises(ValueError):
            comparison.summarize([{"runs": runs[:-1]}], 1)

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_native_gap_order_and_certified_runs(self):
        lib = comparison.study.load_scheduler(os.environ["PE_CD_CFR_LIBRARY"])
        priority = GapPriority(lib)
        self.assertEqual(priority.order([10., .01, 1.], [1, 1, 1], [1, 1, 1], 2)[0], 1)
        self.assertEqual(priority.order([10., .01, 1.], [0, 1, 1], [0, 1, 1], 2)[0], 0)
        with self.assertRaises(ValueError):
            priority.order([float("nan")], [0], [0], 1)
        game = small_game()
        for mode in comparison.MODES:
            run = comparison.study.run(lib, game, mode, rounds=20, batch=2, interval=5)
            self.assertEqual(comparison.study.best_response_gap(game, run["best_policy"]), F(run["best_nashconv"]))
            self.assertEqual(sum(run["visits"]), run["updates"])
            if mode != "uniform":
                self.assertEqual(run["updates"], 40)


if __name__ == "__main__":
    unittest.main()
