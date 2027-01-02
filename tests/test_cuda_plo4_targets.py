import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from tools import bench_cuda_plo4_targets as bench
from tools.bench_cuda_frozen_plo4 import policy_distance


def result(backend, quality, combos=16, iterations=5):
    return {"status": "measured", "process_seconds": 1.0, "report": {
        "update_backend": "cpu_ref" if backend == "cpu" else "cuda", "complete": True,
        "combos_per_range": combos, "iterations": iterations, "exploitability_mbb_per_game": quality}}


class CudaTargetsTest(unittest.TestCase):
    def test_frozen_policy_distance_checks_context_and_probabilities(self):
        import copy

        policy = {"tree_hash": "tree", "range_hashes": ["a", "b"], "combo_width": 2,
                  "averaging": "average_policy", "decisions": [
                      {"node": 0, "path": "r", "player": 1, "action_ids": ["check", "bet"],
                       "probabilities": [[0.5, 0.3], [0.5, 0.7]]}]}
        other = copy.deepcopy(policy)
        other["decisions"][0]["probabilities"][0][0] = 0.6
        self.assertAlmostEqual(policy_distance(policy, other), 0.1)
        other["decisions"][0]["path"] = "different"
        with self.assertRaisesRegex(ValueError, "identity"):
            policy_distance(policy, other)
        other = copy.deepcopy(policy)
        other["decisions"][0]["probabilities"][0][0] = float("nan")
        with self.assertRaisesRegex(ValueError, "probability"):
            policy_distance(policy, other)
    def test_cli_rejects_workloads_outside_solver_limits(self):
        for option, value in (("--combos", "178366"), ("--combos", "0"),
                              ("--budgets", "100001"), ("--budgets", "0")):
            argv = ["bench", "--binary", "missing", "--output", "unused",
                    "--target-mbb", "1", option, value]
            with self.subTest(option=option, value=value), patch.object(sys, "argv", argv), \
                    patch.object(bench, "campaign") as campaign, patch("sys.stderr"):
                with self.assertRaises(SystemExit) as error:
                    bench.main()
                self.assertEqual(error.exception.code, 2)
                campaign.assert_not_called()

    def test_measure_rejects_mismatched_workload(self):
        report = result("cpu", 10)["report"]
        invoke = lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(report), "")
        self.assertEqual(bench.measure("binary", "cpu", 16, 5, invoke)["status"], "measured")
        self.assertEqual(bench.measure("binary", "cuda", 16, 5, invoke)["reason"], "invalid_report")
        report["exploitability_mbb_per_game"] = float("nan")
        self.assertEqual(bench.measure("binary", "cpu", 16, 5, invoke)["reason"], "invalid_report")

    def test_measure_records_timeout_launch_and_invalid_json(self):
        def timeout(command, **kwargs):
            self.assertEqual(kwargs["timeout"], 2)
            raise subprocess.TimeoutExpired(command, 2)

        def launch_error(*args, **kwargs):
            raise FileNotFoundError("missing solver")

        invalid_json = lambda *a, **k: subprocess.CompletedProcess(a, 0, "{", "")
        self.assertEqual(bench.measure("binary", "cpu", 16, 5, timeout, 2)["reason"], "timeout")
        self.assertEqual(bench.measure("binary", "cpu", 16, 5, launch_error)["reason"], "launch_error")
        self.assertEqual(bench.measure("binary", "cpu", 16, 5, invalid_json)["reason"], "invalid_report")

    def test_failed_backend_is_not_a_censored_success(self):
        failed = {"status": "failed", "process_seconds": 0.1, "stderr": "unavailable"}
        runs = [{"repeat": 0, "points": [{"iterations": 5, "cpu": result("cpu", 2), "cuda": failed},
                 {"iterations": 10, "cpu": result("cpu", 1), "cuda": failed}]}]
        summary = bench.summarize(runs, [5, 10], 1.5, 0.01)
        targets = summary["first_observed_targets"][0]["targets"]
        self.assertEqual(targets["cpu"]["budget"], 10)
        self.assertEqual(targets["cuda"]["status"], "failed")
        self.assertEqual(summary["parity"], [])
        summary = bench.summarize(runs, [5, 10], 0.5, 0.01)
        self.assertEqual(summary["first_observed_targets"][0]["targets"]["cpu"]["status"], "censored")

    def test_campaign_alternates_and_checks_parity(self):
        from pathlib import Path
        binary = Path(__file__)
        calls = []

        def fake_measure(_binary, backend, combos, budget, timeout):
            calls.append(backend)
            return result(backend, 1 if backend == "cpu" else 2, combos, budget)

        with patch.object(bench, "measure", side_effect=fake_measure):
            report = bench.campaign(binary, 16, [5], 2, 1.5, 0.01)
        self.assertEqual(calls, ["cpu", "cuda", "cuda", "cpu"])
        self.assertTrue(report["complete"])
        self.assertFalse(report["parity_passed"])


if __name__ == "__main__":
    unittest.main()
