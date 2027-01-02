import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
import tempfile

from tools import bench_cuda_frozen_targets as bench


def point(iterations, cpu, cuda, parity=True):
    def row(value, seconds):
        if value is None:
            return {"status": "failed"}
        return {"status": "certified", "exploitability_chips": value,
                "certified_process_seconds": seconds}
    return {"iterations": iterations, "backends": {"cpu": row(cpu, 4), "cuda": row(cuda, 2)},
            "parity_passed": parity}


class FrozenTargetTests(unittest.TestCase):
    def test_targets_and_paired_speedups(self):
        runs = [{"repeat": 0, "points": [point(5, 0.3, 0.3), point(10, 0.1, 0.1)]},
                {"repeat": 1, "points": [point(5, 0.3, 0.3), point(10, 0.1, 0.1, False)]}]
        summary = bench.summarize(runs, ["cpu", "cuda"], 0.1)
        self.assertEqual(summary["paired_speedup_count"], 1)
        self.assertIsNone(summary["median_paired_speedup"])
        self.assertEqual(summary["conditional_median_paired_speedup"], 2)
        self.assertFalse(summary["all_repeats_paired"])
        self.assertIsNone(summary["observations"][1]["cpu_over_cuda_speedup"])
        self.assertEqual(bench.first_target(runs[0]["points"], "cpu", 0.01)["status"], "censored")

    def test_complete_pairs_and_censoring(self):
        runs = [{"repeat": i, "points": [point(5, 0.1, 0.1)]} for i in range(2)]
        summary = bench.summarize(runs, ["cpu", "cuda"], 0.1)
        self.assertTrue(summary["all_repeats_paired"])
        self.assertEqual(summary["median_paired_speedup"], 2)
        runs[1]["points"] = [point(5, 0.2, 0.2)]
        summary = bench.summarize(runs, ["cpu", "cuda"], 0.1)
        self.assertIsNone(summary["median_paired_speedup"])
        self.assertEqual(summary["conditional_median_paired_speedup"], 2)
        self.assertEqual(summary["observations"][1]["targets"]["cpu"]["status"], "censored")

    def test_invalid_timings_and_values_are_failures(self):
        for value in (0, -1, float("nan"), float("inf")):
            p = point(5, 0.1, 0.1)
            p["backends"]["cpu"]["certified_process_seconds"] = value
            self.assertEqual(bench.first_target([p], "cpu", 0.1)["status"], "failed")
        p = point(5, float("nan"), 0.1)
        self.assertEqual(bench.first_target([p], "cpu", 0.1)["status"], "failed")
        self.assertEqual(bench.first_target([], "cpu", 0.1)["status"], "failed")

    def test_failures_do_not_become_censored_or_speedups(self):
        points = [point(5, 0.1, None, None), point(10, 0.05, 0.05, None)]
        summary = bench.summarize([{"repeat": 0, "points": points}], ["cpu", "cuda"], 0.1)
        self.assertEqual(summary["observations"][0]["targets"]["cuda"]["status"], "failed")
        self.assertIsNone(summary["median_paired_speedup"])

    def test_integrity_failure_retains_report(self):
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(__file__)
            args = SimpleNamespace(lane=binary, certifier=binary, output=Path(temp) / "out",
                                   repeats=1, budgets=[5], backends=["cpu", "cuda"],
                                   tolerance=1e-5, policy_tolerance=1e-4, target_chips=0.1,
                                   board="board", range0="a", range1="b")
            with patch.object(bench, "measure", return_value={"status": "failed"}), \
                 patch.object(bench, "binary_identity_errors", return_value={"lane": "changed"}):
                self.assertEqual(bench.campaign(args), 1)
            import json
            report = json.loads((args.output / "summary.json").read_text())
            self.assertEqual(report["integrity_errors"], {"lane": "changed"})
            self.assertFalse(report["complete"])
            self.assertIsNone(report["summary"]["median_paired_speedup"])

    def test_campaign_alternates_and_retains_failures(self):
        calls = []

        def fake_measure(_args, backend, _folder):
            calls.append(backend)
            return {"status": "failed", "error": "unavailable"}

        with tempfile.TemporaryDirectory() as temp:
            binary = Path(__file__)
            args = SimpleNamespace(lane=binary, certifier=binary, output=Path(temp) / "out",
                                   repeats=1, budgets=[5, 10], backends=["cpu", "cuda"],
                                   tolerance=1e-5, policy_tolerance=1e-4, target_chips=0.1,
                                   board="board", range0="a", range1="b")
            with patch.object(bench, "measure", side_effect=fake_measure):
                self.assertEqual(bench.campaign(args), 1)
            self.assertEqual(calls, ["cpu", "cuda", "cuda", "cpu"])
            self.assertTrue((args.output / "summary.json").is_file())


if __name__ == "__main__":
    unittest.main()
