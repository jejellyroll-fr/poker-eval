"""Check horizon sensitivity evidence and the native CLI adapter."""
import json
import math
import os
from pathlib import Path
import unittest

from research.future_game import horizon_sensitivity as horizons

REPORT = horizons.FIXTURES.with_name("horizon_results_macos_arm64.json")


class HorizonTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(horizons.FIXTURES.read_text())
        self.scenario = self.fixture["scenarios"][0]

    def test_command_preserves_schedule_and_policy(self):
        args = horizons.command(Path("/binary"), self.scenario, 2, 100, 123, 1000)
        self.assertEqual(args[args.index("--big-blinds") + 1], "2,4")
        self.assertEqual(args[args.index("--weights") + 1], "3,1")
        stack = horizons.command(Path("/binary"), self.fixture["scenarios"][2], 0, 0, 0, 1000)
        self.assertNotIn("--weights", stack)
        self.assertNotIn("--big-blinds", stack)
        with self.assertRaises(ValueError):
            horizons.command(Path("/binary"), self.scenario, 5, 0, 0, 1000)

    def test_invalid_budgets_and_seeds(self):
        for samples, seeds, limit in ((1, (1,), 1), (10, (), 1), (10, (1, 1), 1),
                                       (10, (-1,), 1), (10, (1,), 0)):
            with self.assertRaises(ValueError):
                horizons.run(Path("/unused"), horizons.FIXTURES, samples, seeds, limit)

    def test_recorded_sensitivity_and_uncertainty(self):
        report = json.loads(REPORT.read_text())
        self.assertEqual(report["schema"], "future-game-horizon-report/v1")
        self.assertEqual([s["fixture"] for s in report["scenarios"]], self.fixture["scenarios"])
        checks = []
        for scenario in report["scenarios"]:
            previous = baseline = None
            self.assertEqual(len(scenario["horizons"]), 5)
            for index, row in enumerate(scenario["horizons"]):
                self.assertEqual(row["horizon"], index)
                exact = row["exact"]
                self.assertEqual(exact["samples"], 0)
                values = [p["total_ev"] for p in exact["players"]]
                if baseline is None:
                    baseline = values
                if previous is None:
                    previous = values
                for value, base, prev, change in zip(values, baseline, previous, row["total_ev_changes"], strict=True):
                    self.assertAlmostEqual(change["from_zero"], value - base)
                    self.assertAlmostEqual(change["from_previous"], value - prev)
                previous = values
                self.assertEqual([r["result"]["seed"] for r in row["sampled"]], report["seeds"])
                for sample in row["sampled"]:
                    for result, ref, comparison in zip(sample["result"]["players"], exact["players"],
                                                       sample["comparison"], strict=True):
                        self.assertTrue(math.isclose(result["total_ev"], result["prize_ev"] + result["bounty_ev"],
                                                     rel_tol=1e-12, abs_tol=1e-10))
                        diff = result["total_ev"] - ref["total_ev"]
                        self.assertAlmostEqual(comparison["difference"], diff)
                        passed = abs(diff) <= 5 * result["standard_error"] + 1e-10
                        self.assertEqual(comparison["within_five_se"], passed)
                        checks.append(passed)
        self.assertEqual(report["five_se_checks"], {"passed": sum(checks), "total": len(checks)})
        self.assertEqual(report["scenarios"][0]["horizons"][0]["exact"]["players"][0]["prize_ev"], 37.5)

    @unittest.skipUnless(os.environ.get("PE_FUTURE_BINARY"), "native future-game CLI not supplied")
    def test_native_cli_reproducibility_and_budget(self):
        binary = Path(os.environ["PE_FUTURE_BINARY"]).resolve(strict=True)
        a = horizons.evaluate(binary, self.scenario, 2, 1000, 123, 100000)
        self.assertEqual(a, horizons.evaluate(binary, self.scenario, 2, 1000, 123, 100000))
        with self.assertRaises(RuntimeError):
            horizons.evaluate(binary, self.scenario, 2, 0, 0, 1)
        result = horizons.run(binary, horizons.FIXTURES, 1000, (123,), 100000)
        self.assertEqual(len(result["scenarios"]), 3)


if __name__ == "__main__":
    unittest.main()
