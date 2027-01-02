import os
from fractions import Fraction
import gzip
import json
from pathlib import Path
import unittest

from . import plo_ablations as ablations
from . import selective_plo as selective
from .test_plo_river_campaign import small_game


def synthetic_spot():
    runs = []
    for variant in ablations.VARIANTS:
        for repeat in range(2):
            targets = {str(t): {"first_checkpoint": {"seconds": 2. if variant == "uniform" else 1.}}
                       for t in selective.river.TARGET_POT_FRACTIONS}
            runs.append(dict(variant=variant, repeat=repeat, game_hash=10, setup_seconds=1.,
                             peak_process_rss_bytes=100, run=dict(targets=targets, best_nashconv="1/10",
                             total_seconds=3., seconds={"certification": 1.})))
    return dict(spot="test", runs=runs)


class PloAblationTests(unittest.TestCase):
    def test_recorded_campaign_replays(self):
        path = Path(__file__).with_name("results") / "plo_ablations_macos_arm64.json.gz"
        with gzip.open(path, "rt") as stream:
            report = json.load(stream)
        self.assertEqual(report["summary"], ablations.summarize_v1(report["spots"], report["parameters"]["repeats"]))
        current = ablations.summarize(report["spots"], report["parameters"]["repeats"])
        for key, summary in current.items():
            for target, result in summary["targets"].items():
                self.assertEqual(result["speed_gate_passed"], report["summary"][key]["targets"][target]["gate_passed"])
                if result["quality_regressions"]:
                    self.assertFalse(result["gate_passed"])
        fixtures = {s["id"]: s for s in json.loads(selective.river.SPOTS.read_text())["spots"]}
        self.assertEqual(set(fixtures), {s["spot"] for s in report["spots"]})
        for spot in report["spots"]:
            game = selective.river.fixture(fixtures[spot["spot"]], report["parameters"]["hands"])
            for row in spot["runs"]:
                self.assertTrue(row["best_snapshot_replayed"])
                self.assertEqual(row["game_hash"], game["game_hash"])
                run = row["run"]
                gap = selective.best_response_gap(game, run["best_policy"])
                self.assertEqual(gap, Fraction(run["best_nashconv"]))
                self.assertEqual(gap, min(Fraction(c["nashconv"]) for c in run["checkpoints"]))
                snap = selective.river.snapshot(game, run["best_policy"], run["best_snapshot"]["policy_version"])
                self.assertEqual(snap.strategy_hash, run["best_snapshot"]["strategy_hash"])

    def test_paired_summary_and_censoring(self):
        spot = synthetic_spot()
        summary = ablations.summarize([spot], 2)
        target = next(iter(summary["test/selective"]["targets"].values()))
        self.assertEqual(target["median_speedup"], 1.5)
        self.assertTrue(target["gate_passed"])
        row = next(r for r in spot["runs"] if r["variant"] == "selective")
        next(iter(row["run"]["targets"].values()))["first_checkpoint"] = None
        target = next(iter(ablations.summarize([spot], 2)["test/selective"]["targets"].values()))
        self.assertIsNone(target["median_speedup"])
        self.assertFalse(target["gate_passed"])
        self.assertEqual(target["censored_pairs"], 1)
        spot["runs"].pop()
        with self.assertRaises(ValueError):
            ablations.summarize([spot], 2)

    def test_reject_unmatched_games(self):
        spot = synthetic_spot()
        spot["runs"][0]["game_hash"] = 11
        with self.assertRaisesRegex(ValueError, "unmatched"):
            ablations.summarize([spot], 2)

    def test_speed_cannot_hide_a_paired_quality_regression(self):
        spot = synthetic_spot()
        row = next(r for r in spot["runs"] if r["variant"] == "selective" and r["repeat"] == 1)
        row["run"]["best_nashconv"] = "10000000000000001/100000000000000000"
        result = next(iter(ablations.summarize([spot], 2)["test/selective"]["targets"].values()))
        self.assertTrue(result["speed_gate_passed"])
        self.assertEqual(result["quality_regressions"], 1)
        self.assertFalse(result["gate_passed"])
        row["run"]["best_nashconv"] = "-1/10"
        with self.assertRaisesRegex(ValueError, "negative"):
            ablations.summarize([spot], 2)

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_all_variants_replay_and_refresh_stale_evidence(self):
        lib = selective.load_scheduler(os.environ["PE_CD_CFR_LIBRARY"])
        game = small_game()
        for name, config in ablations.VARIANTS.items():
            options = dict(config)
            multiplier = options.pop("interval_multiplier", 1)
            run = selective.run(lib, game, rounds=5, batch=2, interval=max(1, 2 * multiplier), **options)
            self.assertEqual(selective.best_response_gap(game, run["best_policy"]), Fraction(run["best_nashconv"]))
            self.assertEqual(sum(run["visits"]), run["updates"])
            if name == "stale_evidence":
                self.assertEqual(run["recertifications"], 4 * (game["hands"] * 4))
            else:
                self.assertEqual(run["recertifications"], 0)
            if name == "certify_every_round":
                self.assertEqual(len(run["checkpoints"]), 5)

    def test_invalid_scheduling_configuration(self):
        for options in ({"priority_model": "unknown"}, {"minimum_visits": 0},
                        {"max_wait_epochs": 0}, {"stale_evidence": 1}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                selective.run(None, small_game(), "selective", batch=1, **options)


if __name__ == "__main__":
    unittest.main()
