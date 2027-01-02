import os
import ctypes as C
import gzip
import json
import math
import shutil
import subprocess  # nosec B404 - compile the repository's native test fixture
import sys
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path

from . import compare_uncertainty_plo as comparison
from .test_plo_river_campaign import small_game
from .uncertainty_priority import GapPriority, Item


class ComparisonTest(unittest.TestCase):
    def test_priority_rejects_invalid_values_before_native_conversion(self):
        priority = GapPriority.__new__(GapPriority)
        for gaps, visits, last, epoch in (([], [], [], 0), ([1.], [-1], [0], 1),
                ([1.], [2**64], [0], 1), ([1.], [True], [0], 1),
                ([1.], [1], [2], 1), ([1.], [1], [0], -1),
                ([1.], [1], [0], 2**64), ([float("nan")], [1], [0], 1),
                ([float("inf")], [1], [0], 1), ([10**400], [1], [0], 1),
                ([True], [1], [0], 1), ([1.], [], [0], 1)):
            with self.subTest(gaps=gaps, visits=visits, last=last, epoch=epoch), self.assertRaises(ValueError):
                priority.order(gaps, visits, last, epoch)
        for minimum, aging in ((True, 1), (1.5, 1), (1, 0), (1, 2**64)):
            with self.assertRaises(ValueError):
                GapPriority(None, minimum, aging)

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc"), "POSIX C compiler required")
    def test_native_priority_boundaries_without_solver_library(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            library = Path(directory) / ("priority.dylib" if sys.platform == "darwin" else "priority.so")
            compiler = str(Path(shutil.which("cc")).resolve())
            subprocess.run([compiler, "-dynamiclib" if sys.platform == "darwin" else "-shared", "-fPIC",  # nosec B603  # nosemgrep
                            "-I", str(root / "include"), str(root / "src/solver/domain/work_priority.c"),
                            str(root / "src/solver/domain/online_stats.c"), "-lm", "-o", str(library)],
                           check=True, capture_output=True)
            lib = C.CDLL(str(library))
            priority = GapPriority(lib)
            self.assertEqual(priority.order([0., 0.], [1, 1], [1, 1], 2), [0, 1])
            self.assertEqual(priority.order([100., 0.001], [1, 1], [1, 1], 2)[0], 1)
            lib.pe_work_priority_score.argtypes = [C.POINTER(type(priority.config)), C.POINTER(Item)]
            lib.pe_work_priority_score.restype = C.c_double
            lib.pe_work_priority_bucket.argtypes = [C.POINTER(type(priority.config)), C.POINTER(Item), C.c_uint64]
            lib.pe_work_priority_bucket.restype = C.c_uint32
            config = C.byref(priority.config)
            def score(item):
                return lib.pe_work_priority_score(config, C.byref(item))
            def bucket(item, epoch=1):
                return lib.pe_work_priority_bucket(config, C.byref(item), epoch)
            # Missing spread uses the assumed stderr. The exact powers of two
            # cross the geometric bucket boundaries without floating rounding.
            self.assertEqual(score(Item(0.5, 0., 0., 0., 1, 1, 2)), 2.)
            self.assertEqual(bucket(Item(0.5, 0., 0., 0., 1, 1, 2)), 2)
            self.assertEqual(bucket(Item(0.5001, 0., 0., 0., 1, 1, 2)), 1)
            self.assertTrue(math.isinf(score(Item(1., 1., 0., 0., 1, 1, 2))))
            self.assertEqual(score(Item(5., 0., 3., 4., 1, 1, 2)), 1.)
            settled = Item(100., 0., 0., 0., 1, 1, 2)
            self.assertEqual(bucket(settled, 9), bucket(settled, 1) + 1)
            self.assertEqual(priority.order([2., 2., 2.], [1, 0, 1], [1, 1, 1], 1), [1, 0, 2])
            item = Item(100., 0., 0., 0., 1, 1, 2)
            self.assertGreater(lib.pe_work_priority_bucket(C.byref(priority.config), C.byref(item), 57),
                               lib.pe_work_priority_bucket(C.byref(priority.config), C.byref(item), 1))

    def test_recorded_policies_and_targets(self):
        root = Path(__file__).resolve().parents[2]
        archive = root / "benchmarks/baseline/pe_cd_cfr_uncertainty_plo_64_current_v2.json.gz"
        with gzip.open(archive, "rt") as stream:
            report = json.load(stream)
        self.assertEqual(report["schema"], "cd-cfr-uncertainty-comparison/v2")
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
            runs.append({"repeat": 0, "mode": mode, "best_nashconv": "1", "targets": {
                str(f): {"first_checkpoint": hit} for f in comparison.study.river.TARGET_POT_FRACTIONS}})
        summary = comparison.summarize([{"runs": runs}], 1)
        for row in summary.values():
            self.assertTrue(row["uniform_over_cd"]["gate_passed"])
            self.assertEqual(row["uncertainty_over_cd"]["censored_pairs"], 1)
            self.assertFalse(row["uncertainty_over_cd"]["gate_passed"])
        with self.assertRaises(ValueError):
            comparison.summarize([{"runs": runs[:-1]}], 1)

        runs[-1]["targets"] = runs[0]["targets"]
        runs[-1]["best_nashconv"] = "1/2"
        runs[1]["best_nashconv"] = "2"
        summary = comparison.summarize([{"runs": runs}], 1)
        for row in summary.values():
            self.assertEqual(row["uniform_over_cd"]["quality_regressions"], 1)
            self.assertFalse(row["uniform_over_cd"]["gate_passed"])

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_native_gap_order_and_certified_runs(self):
        lib = comparison.study.load_scheduler(os.environ["PE_CD_CFR_LIBRARY"])
        priority = GapPriority(lib)
        self.assertEqual(priority.order([10., .01, 1.], [1, 1, 1], [1, 1, 1], 2)[0], 1)
        self.assertEqual(priority.order([10., .01, 1.], [0, 1, 1], [0, 1, 1], 2)[0], 0)
        with self.assertRaises(ValueError):
            priority.order([float("nan")], [0], [0], 1)
        self.assertEqual(priority.order([0., 0.], [1, 1], [1, 1], 2), [0, 1])
        lib.pe_work_priority_bucket.argtypes = [C.POINTER(type(priority.config)), C.POINTER(Item), C.c_uint64]
        lib.pe_work_priority_bucket.restype = C.c_uint32
        settled = Item(100., 0., 0., 0., 1, 1, 2)
        self.assertGreater(lib.pe_work_priority_bucket(C.byref(priority.config), C.byref(settled), 57),
                           lib.pe_work_priority_bucket(C.byref(priority.config), C.byref(settled), 1))
        game = small_game()
        for mode in comparison.MODES:
            run = comparison.study.run(lib, game, mode, rounds=20, batch=2, interval=5)
            self.assertEqual(comparison.study.best_response_gap(game, run["best_policy"]), F(run["best_nashconv"]))
            self.assertEqual(sum(run["visits"]), run["updates"])
            if mode != "uniform":
                self.assertEqual(run["updates"], 40)


if __name__ == "__main__":
    unittest.main()
