"""Independent finite-policy checks for the #284 multiway eligibility lane."""
import copy
from fractions import Fraction as F
import itertools
import json
from pathlib import Path
import unittest

from benchmarks.solver.plo4_multiway_flop_eligibility import (
    Game, compare_traces, decode_policy, demo, encode_policy, replay_traces, summarize, target_bracket)


class MultiwayFlopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Game()
        cls.policy = cls.game.policy(lambda p, h, history: F(1 + (p + h + len(history)) % 4, 5))

    def test_exact_best_responses_match_exhaustive_pure_policies(self):
        for seat in range(3):
            keys = [k for k in self.game.keys if k[0] == seat]
            best = None
            for actions in itertools.product((F(0), F(1)), repeat=len(keys)):
                candidate = {**self.policy, **dict(zip(keys, actions))}
                value = self.game.evaluate(candidate)[seat]
                best = value if best is None else max(best, value)
            self.assertEqual(self.game.evaluate(self.policy, seat)[seat], best)
        quality = self.game.quality(self.policy)
        self.assertEqual(sum(quality["policy_value_bb"]), 0)
        self.assertEqual(sum(quality["unilateral_gains_bb"]), quality["nash_conv_bb"])
        self.assertGreater(quality["nash_conv_bb"], 0)

    def test_policy_identity_and_coverage(self):
        rows = encode_policy(self.policy)
        self.assertEqual(decode_policy(rows), self.policy)
        with self.assertRaises(ValueError):
            decode_policy(rows + rows[:1])
        incomplete = dict(self.policy)
        incomplete.pop(next(iter(incomplete)))
        with self.assertRaises(ValueError):
            self.game.quality(incomplete)
        invalid = dict(self.policy)
        invalid[next(iter(invalid))] = F(2)
        with self.assertRaises(ValueError):
            self.game.quality(invalid)

    def test_matched_semantics_and_unverified_evidence(self):
        trace = {"method": "test", "seed": 11, "game_digest": self.game.identity,
                 "evidence": "complete-policy", "checkpoints": [(1, self.policy)]}
        self.assertTrue(compare_traces(self.game, [trace], F(1))[0]["eligible"])
        with self.assertRaises(ValueError):
            compare_traces(self.game, [trace, trace], F(1))
        with self.assertRaises(ValueError):
            compare_traces(self.game, [{**trace, "game_digest": "wrong"}], F(1))
        partial = {**trace, "evidence": "local-ev-only"}
        self.assertIsNone(compare_traces(self.game, [partial], F(1))[0]["target"])
        with self.assertRaises(ValueError):
            compare_traces(self.game, [{**trace, "checkpoints": []}], F(1))

    def test_brackets_do_not_interpolate_or_promote_censored_runs(self):
        points = [{"seconds": 1, "nash_conv_bb": F(4)},
                  {"seconds": 3, "nash_conv_bb": F(2)}]
        self.assertEqual(target_bracket(points, F(3)),
                         {"lower_seconds": 1, "upper_seconds": 3, "censored": False})
        self.assertTrue(target_bracket(points, F(1))["censored"])
        with self.assertRaises(ValueError):
            target_bracket(points[::-1], F(1))

    def test_negative_control_and_seed_summary(self):
        report = demo()
        rows = {r["method"]: r for r in report["results"] if r["seed"] == 11}
        self.assertGreater(rows["volatile"]["mean_policy_change"], rows["steady"]["mean_policy_change"])
        self.assertLess(rows["volatile"]["checkpoints"][-1]["nash_conv_bb"],
                        rows["steady"]["checkpoints"][-1]["nash_conv_bb"])
        self.assertFalse(rows["volatile"]["target"]["censored"])
        self.assertTrue(rows["steady"]["target"]["censored"])
        self.assertFalse(rows["partial"]["eligible"])
        self.assertEqual(report["summary"]["volatile"]["seeds"], [11, 23, 37])
        self.assertIsNone(report["summary"]["partial"]["final_nash_conv_median_bb"])

    def test_summary_does_not_hide_censored_or_ineligible_seeds(self):
        hit = {"method": "test", "eligible": True, "checkpoints": [{"nash_conv_bb": F(1)}],
               "target": {"censored": False, "upper_seconds": 2}}
        rows = [{**hit, "seed": seed} for seed in (11, 23, 37)]
        self.assertEqual(summarize(rows)["test"]["crossing_seconds_median"], 2)
        rows[0] = {**rows[0], "target": {"censored": True, "upper_seconds": None}}
        summary = summarize(rows)["test"]
        self.assertEqual(summary["crossing_status"], "censored_runs")
        self.assertEqual(summary["observed_crossings"], 2)
        self.assertIsNone(summary["crossing_seconds_median"])
        rows[0] = {"method": "test", "seed": 11, "eligible": False}
        self.assertEqual(summarize(rows)["test"]["crossing_status"], "ineligible_runs")
        self.assertIsNone(summarize(rows[1:])["test"]["crossing_seconds_range"])

    def test_recorded_control_summary_matches_current_rules(self):
        path = Path(__file__).with_name("fixtures") / "plo4_multiway_flop_eligibility_v1.json"
        recorded = json.loads(path.read_text())
        current = json.loads(json.dumps(demo()["summary"], default=str))
        self.assertEqual(recorded["summary"], current)

    def test_external_trace_replay_recomputes_quality(self):
        document = {"schema": "pe-plo4-multiway-flop-traces/v1", "timing_source": "test fixture",
                    "environment": {"workers": 1}, "target_nash_conv_bb": "3",
                    "traces": [{"method": "example", "seed": 11, "game_digest": self.game.identity,
                                "evidence": "complete-policy", "checkpoints": [
                                    {"seconds": 2, "policy": encode_policy(self.policy)}]}]}
        result = replay_traces(document)["results"][0]
        self.assertEqual(result["checkpoints"][0]["nash_conv_bb"], self.game.quality(self.policy)["nash_conv_bb"])
        self.assertFalse(replay_traces(document)["summary"]["example"]["three_seed_coverage"])
        document["traces"].append({"method": "partial", "seed": 12,
            "game_digest": self.game.identity, "evidence": "local-ev-only",
            "checkpoints": [{"seconds": 1, "ev": "2"}]})
        results = replay_traces(document)["results"]
        self.assertTrue(results[0]["eligible"])
        self.assertFalse(results[1]["eligible"])
        document["traces"][0]["game_digest"] = "wrong"
        with self.assertRaises(ValueError):
            replay_traces(document)


if __name__ == "__main__":
    unittest.main()
