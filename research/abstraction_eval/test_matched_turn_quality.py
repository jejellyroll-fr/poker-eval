import copy
import json
import unittest
from unittest.mock import patch
from pathlib import Path

from research.abstraction_eval import matched_turn_quality as matched


class MatchedTurnTests(unittest.TestCase):
    def test_recorded_report_matches_current_fixtures(self):
        path = Path(__file__).with_name("matched_turn_quality_results.json")
        report = json.loads(path.read_text())
        self.assertEqual(len(report["runs"]), 12)
        for run in report["runs"]:
            spec = matched.specification(run["size"])
            self.assertEqual(run["fixture_sha256"], matched.digest(spec))
            self.assertEqual(len(run["repetitions"]), report["repeats"])
            for repetition in run["repetitions"]:
                self.assertEqual(repetition["fixture_sha256"], run["fixture_sha256"])
                self.assertEqual([r["iteration"] for r in repetition["checkpoints"]], report["checkpoints"])
                for row in repetition["checkpoints"]:
                    self.assertAlmostEqual(sum(row["original_deviation_gains_bb"]), row["original_nashconv_bb"])
        self.assertEqual(matched.comparisons(report["runs"]), report["matched_comparisons"])

    def test_crossing_is_observed_and_censored(self):
        rows = [{"iteration": 10, "original_nashconv_bb": .6, "solve_seconds": 1,
                 "verification_seconds": .2},
                {"iteration": 100, "original_nashconv_bb": .4, "solve_seconds": 2,
                 "verification_seconds": .3}]
        self.assertEqual(matched.crossing(rows, .5)["upper_iteration"], 100)
        self.assertEqual(matched.crossing(rows, .5)["lower_iteration"], 10)
        self.assertTrue(matched.crossing(rows, .1)["censored"])

    def test_matched_comparisons_require_all_repetitions_and_same_game(self):
        hit = {"censored": False, "solve_seconds": 2., "verification_seconds": 1.}
        rep = {"preprocessing_seconds": 3., "targets": {str(t): hit for t in matched.TARGETS}}
        base = {"size": 4, "mode": "identity", "fixture_sha256": "same", "repetitions": [rep]}
        candidate = copy.deepcopy(base)
        candidate["mode"] = "card"
        self.assertEqual(matched.comparisons([base, candidate])[-1]["solve_speedup"], 1.)
        candidate["repetitions"].append({"targets": {str(t): {"censored": True} for t in matched.TARGETS}})
        self.assertIsNone(matched.comparisons([base, candidate])[-1]["end_to_end_speedup"])
        candidate["fixture_sha256"] = "different"
        with self.assertRaises(ValueError):
            matched.comparisons([base, candidate])

    def test_missing_rss_support_refuses_measurement(self):
        with patch.object(matched, "resource", None), self.assertRaisesRegex(RuntimeError, "peak RSS"):
            matched.isolated(4, "identity", (1,))

    @unittest.skipIf(matched.resource is None, "peak RSS requires resource")
    def test_real_worker_and_invalid_configuration(self):
        result = matched.isolated(4, "identity", (1, 2))
        from research.abstraction_eval import frozen_turn_audit as frozen
        deals = matched.multi.make_deals(matched.specification(4)["hands"])
        expected = {}
        def observe(iteration, policy):
            expected[iteration] = matched.digest(frozen.encode_policy(policy))
        matched.game.train(deals, "identity", (1, 2), policy_observer=observe)
        for row in result["checkpoints"]:
            self.assertEqual(row["policy_sha256"], expected[row["iteration"]])
            self.assertGreaterEqual(row["solve_seconds"], 0)
            self.assertGreaterEqual(row["verification_seconds"], 0)
            self.assertAlmostEqual(row["abstract_nashconv_bb"], row["original_nashconv_bb"])
        self.assertGreater(result["peak_rss_bytes"], 0)
        with self.assertRaises(ValueError):
            matched.run((4, 4), (1,), 1)


if __name__ == "__main__":
    unittest.main()
