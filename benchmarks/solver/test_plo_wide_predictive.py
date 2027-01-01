"""Checks for predictive regret matching and bounded PLO operators."""
import os
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from benchmarks.solver import plo_wide_predictive as predictive
from benchmarks.solver import plo_wide_tiled as tiled
from benchmarks.solver import plo_wide_time_to_quality as wide


class PredictiveTests(unittest.TestCase):
    def test_recorded_campaign_matches_control(self):
        directory = Path(__file__).parent / "experiments/issue284_tiled"
        report = json.loads((directory / "poker-284-tiled-predictive.json").read_text())
        control = json.loads((directory / "poker-284-tiled-cfr-plus.json").read_text())
        self.assertEqual(report["fixture_sha256"], control["fixture_sha256"])
        self.assertEqual(report["game"], control["game"])
        self.assertEqual(len(report["cases"]), 6)
        for case in report["cases"]:
            self.assertEqual(set(case["methods"]), set(predictive.METHODS))
            for method, result in case["methods"].items():
                run = result["runs"][0]
                self.assertEqual(run["terminal_matvecs_during_solve"], 12 * run["iterations"])
                self.assertEqual([p["iteration"] for p in run["checkpoints"]], report["checkpoints"])
                for point in run["checkpoints"]:
                    self.assertEqual(point["gamma"], predictive.gamma_for(method, point["iteration"]))
                for target, hit in run["targets_pot_fraction"].items():
                    first = next((p for p in run["checkpoints"]
                                  if p["exploitability_bb"] <= 10 * float(target)), None)
                    self.assertEqual(None if hit is None else hit["iteration"],
                                     None if first is None else first["iteration"])

    def test_schedule_boundaries(self):
        for method, start in (("hs-pcfr+-15", 15), ("hs-pcfr+-30", 30)):
            self.assertAlmostEqual(predictive.gamma_for(method, 5, 10), start - 2.5)
            self.assertEqual(predictive.gamma_for(method, 20, 10), start - 5)
        self.assertEqual(predictive.gamma_for("pcfr+", 1), 2)
        self.assertEqual(predictive.gamma_for("pdcfr+", 1), 5)
        for args in (("unknown", 1, 10), ("pcfr+", 0, 10), ("pcfr+", 1, 0)):
            with self.assertRaises(ValueError):
                predictive.gamma_for(*args)

    def test_prediction_matches_scalar_loss_formula(self):
        regret = np.array([[1., 0., 2.], [2., 0., 1.]])
        losses = np.array([[.4, 1., -2.], [-.3, 1., 3.]])
        previous = np.array([.25, .5, .8])
        for discount in (0., .3, 1.):
            expected = []
            for i, p in enumerate(previous):
                baseline = p * losses[0, i] + (1-p) * losses[1, i]
                a = max(0., discount * regret[0, i] + baseline - losses[0, i])
                b = max(0., discount * regret[1, i] + baseline - losses[1, i])
                expected.append(a / (a+b) if a+b else .5)
            np.testing.assert_allclose(predictive.predictive_policy(
                regret, losses, previous, discount), expected, atol=1e-14)

    def test_tiled_matches_dense_all_predictive_methods(self):
        data = {"board": wide.BOARDS[0], "seats": [
            {"masks": [1, 2, 4], "weights": [1, 2, 3]},
            {"masks": [1, 4, 8], "weights": [3, 2, 1]}]}
        strength = {1: 3, 2: 2, 4: 1, 8: 2}
        def rank(_, hands, board):
            return np.array([strength[h] for h in hands], dtype=np.int64)
        with patch.object(wide, "ranks", side_effect=rank):
            j, m, _ = wide.matrices(None, data, 3)
            a, b = tiled.BlockTerminals(None, data, 3, 2).operators()
            for method in predictive.METHODS:
                dense = predictive.solve(j, m, method, (1, 2, 8, 32))
                blocked = predictive.solve(a, b, method, (1, 2, 8, 32))
                self.assertEqual(dense["terminal_matvecs_during_solve"], 12 * 32)
                for x, y in zip(dense["checkpoints"], blocked["checkpoints"]):
                    self.assertAlmostEqual(x["exploitability_bb"], y["exploitability_bb"], places=12)
                    np.testing.assert_allclose(x["unilateral_gains_bb"], y["unilateral_gains_bb"], atol=1e-12)
                    self.assertGreater(x["verification_matvecs"], 0)

    @unittest.skipUnless(os.environ.get("PLO_WIDE_RANK_LIBRARY"), "rank library not provided")
    def test_native_worker_reports_all_methods(self):
        library = Path(os.environ["PLO_WIDE_RANK_LIBRARY"])
        data = wide.fixture(wide.BOARDS[0], 5, 16)
        for method in tiled.METHODS:
            result = tiled.run_case(library, data, 16, method, (1, 4), 1, 7)["runs"][0]
            self.assertEqual(result["terminal_matvecs_during_solve"], 48)
            self.assertEqual([p["iteration"] for p in result["checkpoints"]], [1, 4])
            if method in predictive.METHODS or method == "cfr+":
                self.assertGreater(result["checkpoints"][-1]["verification_matvecs"], 0)

    def test_invalid_solve(self):
        for method, points in (("bad", (1,)), ("pcfr+", ()), ("pcfr+", (2, 1))):
            with self.assertRaises(ValueError):
                predictive.solve(np.eye(2), np.eye(2), method, points)


if __name__ == "__main__":
    unittest.main()
