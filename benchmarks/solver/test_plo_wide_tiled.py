import os
import gzip
import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from benchmarks.solver import plo_wide_hs_dcfr as hs
from benchmarks.solver import plo_wide_tiled as tiled
from benchmarks.solver import plo_wide_time_to_quality as wide


class TiledTests(unittest.TestCase):
    def test_recorded_matched_targets(self):
        directory = Path(__file__).parent / "experiments/issue284_tiled"
        report = json.loads((directory / "poker-284-tiled-matched-3reps.json").read_text())
        control = json.loads((directory / "poker-284-tiled-schedule-targets.json").read_text())
        self.assertEqual(report["fixture_sha256"], control["fixture_sha256"])
        self.assertEqual(report["game"], control["game"])
        self.assertEqual(report["checkpoints"], control["checkpoints"])
        self.assertEqual(report["repeats"], 3)
        self.assertEqual(report["schedule_horizons"],
                         {"cfr+": None, "dcfr": None, "hs-dcfr-15": 1000, "hs-dcfr-30": 1000})
        self.assertEqual(len(report["cases"]), 6)
        for case in report["cases"]:
            self.assertEqual(set(case["methods"]), set(tiled.METHODS))
            for method in case["methods"].values():
                self.assertEqual(len(method["runs"]), 3)
                for run in method["runs"]:
                    self.assertEqual(run["terminal_matvecs_during_solve"], 12 * run["iterations"])
                    self.assertGreater(run["terminal_matvecs_during_verification"], 0)
                    for target, hit in run["targets_pot_fraction"].items():
                        first = next((p for p in run["checkpoints"]
                                      if p["exploitability_bb"] <= 10 * float(target)), None)
                        self.assertEqual(None if hit is None else hit["iteration"],
                                         None if first is None else first["iteration"])

    def test_recorded_schedule_targets(self):
        directory = Path(__file__).parent / "experiments/issue284_tiled"
        report = json.loads((directory / "poker-284-tiled-schedule-targets.json").read_text())
        with gzip.open(directory / "poker-284-tiled-targets.json.gz", "rb") as source:
            self.assertEqual(hashlib.sha256(source.read()).hexdigest(), report["fixture_sha256"])
        self.assertEqual(len(report["cases"]), 6)
        self.assertEqual(report["repeats"], 1)
        self.assertIn("deterministic", report["solver_randomness"])
        regenerated = []
        for case in report["cases"]:
            self.assertEqual(case["fixture_seeds"],
                             [wide.fixture_seed(case["board"], case["hole_cards"], s) for s in range(2)])
            regenerated.append(wide.fixture(case["board"], case["hole_cards"], case["combos"]))
            self.assertEqual(case["status"], "measured")
            self.assertEqual(set(case["methods"]), set(hs.METHODS))
            for name, method in case["methods"].items():
                self.assertGreater(method["peak_rss_bytes"], 0)
                self.assertEqual(len(method["runs"]), report["repeats"])
                for run in method["runs"]:
                    points = run["checkpoints"]
                    self.assertEqual([p["iteration"] for p in points], report["checkpoints"])
                    for point in points:
                        self.assertEqual(tuple(point["parameters"]), tuple(hs.parameters(name, point["iteration"])))
                    for target, hit in run["targets_pot_fraction"].items():
                        first = next((p for p in points if p["exploitability_bb"] <= 10 * float(target)), None)
                        self.assertEqual(None if hit is None else hit["iteration"],
                                         None if first is None else first["iteration"])
        payload = json.dumps(regenerated, sort_keys=True, separators=(",", ":")).encode()
        self.assertEqual(hashlib.sha256(payload).hexdigest(), report["fixture_sha256"])

    def test_recorded_stages_and_fixture_hashes(self):
        directory = Path(__file__).parent / "experiments/issue284_tiled"
        for stage in ("frontier", "wide", "plo6", "targets"):
            stem = directory / f"poker-284-tiled-{stage}.json"
            report = json.loads(stem.read_text())
            with gzip.open(str(stem) + ".gz", "rb") as source:
                fixture = source.read()
            self.assertEqual(hashlib.sha256(fixture).hexdigest(), report["fixture_sha256"])
            self.assertTrue(json.loads(fixture))
            for case in report["cases"]:
                self.assertEqual(case["estimated_array_bytes"],
                                 tiled.memory_estimate(case["combos"], report["block_rows"]))
                for method in case.get("methods", {}).values():
                    self.assertGreater(method["peak_rss_bytes"], 0)
                    self.assertEqual(len(method["runs"]), report["repeats"])
                    for run in method["runs"]:
                        self.assertEqual(run["terminal_matvecs_during_solve"], 12 * run["iterations"])
                        self.assertEqual([r["iteration"] for r in run["checkpoints"]], report["checkpoints"])

    def test_exact_operators_and_solve_match_dense(self):
        data = {"board": wide.BOARDS[0], "seats": [
            {"masks": [1, 2, 4], "weights": [1, 2, 3]},
            {"masks": [1, 4, 8], "weights": [3, 2, 1]}]}
        strength = {1: 3, 2: 2, 4: 1, 8: 2}
        def rank(_, hands, board):
            return np.array([strength[h] for h in hands], dtype=np.int64)
        with patch.object(wide, "ranks", side_effect=rank):
            j, m, meta = wide.matrices(None, data, 3)
            for block in (1, 2, 10):
                owner = tiled.BlockTerminals(None, data, 3, block)
                a, b = owner.operators()
                self.assertEqual(owner.legal_pairs, meta["legal_pairs"])
                self.assertAlmostEqual(owner.mass, meta["unnormalized_mass"])
                v = np.array([.2, -.5, 1.3])
                for actual, expected in ((a, j), (b, m), (a.T, j.T), (b.T, m.T)):
                    np.testing.assert_allclose(actual @ v, expected @ v, atol=1e-14)
                for method in hs.METHODS:
                    dense = hs.solve(j, m, method, (1, 4, 16))
                    blocked = hs.solve(a, b, method, (1, 4, 16))
                    for x, y in zip(dense["checkpoints"], blocked["checkpoints"]):
                        self.assertAlmostEqual(x["exploitability_bb"], y["exploitability_bb"], places=12)
                        np.testing.assert_allclose(x["unilateral_gains_bb"], y["unilateral_gains_bb"],
                                                   atol=1e-12)
                dense = wide.solve(j, m, "cfr+", (1, 4, 16))
                blocked = wide.solve(a, b, "cfr+", (1, 4, 16))
                for x, y in zip(dense["checkpoints"], blocked["checkpoints"]):
                    self.assertAlmostEqual(x["exploitability_bb"], y["exploitability_bb"], places=12)
                    np.testing.assert_allclose(x["unilateral_gains_bb"], y["unilateral_gains_bb"],
                                               atol=1e-12)
                quality = wide.quality
                def extra_matvec(joint, showdown, policy):
                    joint @ np.ones(len(joint))
                    return quality(joint, showdown, policy)
                with patch.object(wide, "quality", side_effect=extra_matvec):
                    start = owner.matvec_count
                    measured = wide.solve(a, b, "cfr+", (1, 4))
                    self.assertEqual(owner.matvec_count - start,
                                     measured["terminal_matvecs_during_solve"] +
                                     measured["terminal_matvecs_during_verification"])
                    self.assertGreater(measured["terminal_matvecs_during_verification"], 2)

    def test_memory_gate_and_invalid_ranges(self):
        self.assertLess(tiled.memory_estimate(40000, 128), wide.MEMORY_BUDGET)
        self.assertGreater(tiled.memory_estimate(40000, 40000), wide.MEMORY_BUDGET)
        with self.assertRaises(ValueError):
            tiled.memory_estimate(0, 1)

    @unittest.skipUnless(os.environ.get("PLO_WIDE_RANK_LIBRARY"), "rank library not provided")
    def test_native_ranks_match_dense(self):
        lib = wide.bind_rank(os.environ["PLO_WIDE_RANK_LIBRARY"])
        for width in (5, 6):
            data = wide.fixture(wide.BOARDS[1], width, 32)
            j, m, _ = wide.matrices(lib, data, 32)
            a, b = tiled.BlockTerminals(lib, data, 32, 7).operators()
            v = np.arange(32, dtype=float)
            for actual, expected in ((a, j), (b, m), (a.T, j.T), (b.T, m.T)):
                np.testing.assert_allclose(actual @ v, expected @ v, atol=1e-13)
        data = wide.fixture(wide.BOARDS[0], 5, 16)
        run = tiled.run_case(Path(os.environ["PLO_WIDE_RANK_LIBRARY"]), data, 16,
                             "cfr+", (1, 4), 1, 7)["runs"][0]
        self.assertEqual(run["terminal_matvecs_during_solve"], 48)
        self.assertEqual([p["iteration"] for p in run["checkpoints"]], [1, 4])


if __name__ == "__main__":
    unittest.main()
