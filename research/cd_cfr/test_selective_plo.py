import os
import ctypes as C
from fractions import Fraction as F
import gzip
import json
from pathlib import Path
import random  # nosec B311
import unittest
from unittest.mock import patch

from . import selective_plo as selective
from .kuhn_campaign import Candidate, Certificate, ScheduleConfig, Snapshot, Work
from .test_plo_river_campaign import small_game


class SelectiveTests(unittest.TestCase):
    def test_service_bound_configuration(self):
        self.assertEqual(selective.service_wait_bound(7, 2, 3, 2), 17)
        for args in ((0, 1, 1, 1), (2, 3, 1, 1), (2, 1, True, 1), (2, 1, 1, 0)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                selective.service_wait_bound(*args)

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_adversarial_priority_still_services_every_candidate(self):
        lib = selective.load_scheduler(os.environ["PE_CD_CFR_LIBRARY"])
        count, batch, minimum, threshold = 7, 2, 3, 2
        bound = selective.service_wait_bound(count, batch, minimum, threshold)
        snapshot = Snapshot(1, 2, 1)
        cert = Certificate(snapshot, 1, 0, 0., 1., 0., 0)
        config = ScheduleConfig(1e-12, minimum, threshold)
        visits, last = [0] * count, [0] * count
        for epoch in range(1, 101):
            candidates = (Candidate * count)(*(Candidate(i + 1, cert, 1e9 if i == 0 else 0.,
                                                          1., visits[i], last[i]) for i in range(count)))
            work = (Work * count)()
            self.assertEqual(lib.pe_cd_cfr_schedule(candidates, count, C.byref(snapshot), epoch,
                             C.byref(config), work, count, None), count)
            self.assertTrue(all(item.action == 0 and item.waited_epochs <= bound for item in work))
            for item in work[:batch]:
                visits[item.candidate_index] += 1
                last[item.candidate_index] = epoch
        self.assertGreaterEqual(min(visits), minimum)

    def test_recorded_policies_and_targets(self):
        root = Path(__file__).resolve().parents[2]
        source = json.loads(selective.river.SPOTS.read_text())["spots"]
        for filename in ("pe_cd_cfr_selective_plo_macos_arm64.json.gz",
                         "pe_cd_cfr_selective_plo_64_macos_arm64.json.gz"):
            with gzip.open(root / "benchmarks/baseline" / filename, "rt") as stream:
                report = json.load(stream)
            self.assertEqual(report["target_summary"],
                             selective.summarize(report["spots"], report["parameters"]["repeats"]))
            self.assertEqual(len(report["spots"]), len(source))
            for spot, record in zip(source, report["spots"], strict=True):
                game = selective.river.fixture(spot, report["parameters"]["hands"])
                self.assertEqual(record["spot"], spot["id"])
                self.assertEqual(record["game_hash"], game["game_hash"])
                for run in record["runs"]:
                    gap = selective.best_response_gap(game, run["best_policy"])
                    self.assertEqual(gap, F(run["best_nashconv"]))
                    self.assertEqual(gap, min(F(p["nashconv"]) for p in run["checkpoints"]))
                    snap = selective.river.snapshot(game, run["best_policy"],
                                                    run["best_snapshot"]["policy_version"])
                    self.assertEqual(snap.strategy_hash, run["best_snapshot"]["strategy_hash"])
                    self.assertEqual(snap.game_hash, run["best_snapshot"]["game_hash"])
                    for fraction in selective.river.TARGET_POT_FRACTIONS:
                        target = F(str(fraction)) * 2 * game["half"]
                        hit = next((p for p in run["checkpoints"] if F(p["nashconv"]) <= target), None)
                        self.assertEqual(hit, run["targets"][str(fraction)]["first_checkpoint"])

    def test_selected_differences_match_full_and_exact(self):
        game = small_game()
        index = selective.index_pairs(game)
        rng = random.Random(356)  # nosec B311  # nosemgrep
        for _ in range(20):
            policy = [F(rng.randrange(9), 8) for _ in range(8)]
            expected = selective.river.traversal(game, policy, exact=True)
            floats = list(map(float, policy))
            keys = rng.sample(range(8), rng.randrange(1, 9))
            actual = selective.selected_delta(game, floats, index, keys)
            self.assertEqual(set(actual), set(keys))
            for key in keys:
                self.assertAlmostEqual(actual[key], float(expected[key]), places=12)
        for keys in ([0, 0], [-1], [8], [True]):
            with self.assertRaises(ValueError):
                selective.selected_delta(game, floats, index, keys)

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_certification_counts_toward_timeout(self):
        lib = selective.load_scheduler(os.environ["PE_CD_CFR_LIBRARY"])
        game = small_game()
        clock = [0.0]
        oracle = selective.best_response_gap

        def slow_certificate(*args):
            clock[0] += 0.01
            return oracle(*args)

        with patch.object(selective.time, "perf_counter", side_effect=lambda: clock[0]), \
                patch.object(selective, "best_response_gap", side_effect=slow_certificate):
            run = selective.run(lib, game, "uniform", rounds=10, batch=2, interval=1, seconds=0.005)
        self.assertEqual(run["iterations"], 1)
        self.assertEqual(run["termination"], "time_budget")
        self.assertEqual(len(run["checkpoints"]), 1)

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_independent_certification_and_timeout(self):
        lib = selective.load_scheduler(os.environ["PE_CD_CFR_LIBRARY"])
        game = small_game()
        for mode in ("uniform", "selective"):
            run = selective.run(lib, game, mode, rounds=30, batch=2, interval=5, seconds=1e-12)
            self.assertEqual(run["termination"], "time_budget")
            self.assertEqual(selective.best_response_gap(game, run["best_policy"]), F(run["best_nashconv"]))
            self.assertEqual(sum(run["visits"]), run["updates"])
        run = selective.run(lib, game, "selective", rounds=40, batch=2, interval=10)
        self.assertTrue(all(v > 0 for v in run["visits"]))
        self.assertLess(run["updates"], 40 * 8)
        self.assertIsNotNone(run["fairness"]["first_full_coverage_epoch"])
        self.assertGreaterEqual(run["fairness"]["minimum_observed_visits"], 1)
        self.assertLessEqual(run["max_observed_wait_epochs"], run["fairness"]["service_wait_bound_epochs"])


if __name__ == "__main__":
    unittest.main()
