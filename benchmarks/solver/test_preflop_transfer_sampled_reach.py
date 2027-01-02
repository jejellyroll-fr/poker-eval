"""Independent exact controls for the optional #459 reach sampler."""
import math
import copy
import unittest

from compare_preflop_sampled_reach import compare
from preflop_transfer_active_multiway import (
    exact_range_conditioned_reach, MissingStrategyRows, reach_sampling_family_size,
)
from preflop_transfer_sampled_reach import case_confidence, sampled_range_reach, sampled_transfer_metrics


class SampledReachTests(unittest.TestCase):
    def test_campaign_confidence_allocates_error_across_targets_and_seeds(self):
        manifest = {"scenarios": [
            {"variant": variant, "limper_count": count, "stack_sweep_bb": stacks}
            for variant, stacks in (("holdem", [20, 40]), ("plo4", [30, 60, 100]))
            for count in (0, 1, 1, 2)
        ]}
        self.assertEqual(reach_sampling_family_size(manifest, 2), 30)
        local = case_confidence(.95, 30)
        self.assertLessEqual((1 - local) * 30, 1 - .95)
        self.assertEqual(case_confidence(.95, 1), .95)
        ordinary = sampled_range_reach(self.profiles, self.history, draws=1000, seed=1)
        adjusted = sampled_range_reach(self.profiles, self.history, draws=1000, seed=1, confidence=local)
        self.assertLessEqual(adjusted["history_reach_interval"][0], ordinary["history_reach_interval"][0])
        self.assertGreaterEqual(adjusted["history_reach_interval"][1], ordinary["history_reach_interval"][1])
        for confidence, size in ((math.nan, 2), (1, 2), (True, 2), (.95, 0), (.95, True), (.95, 10**20)):
            with self.assertRaises(ValueError):
                case_confidence(confidence, size)

    def setUp(self):
        hands = [("AsKd",), ("AsQc", "AhQh"), ("2c3c",), ("4c5c",),
                 ("6c7c",), ("8c9c", "TcJc", "QcQd")]
        self.profiles = [{"player": seat, "combos": [
            {"hand": hand, "weight": weight} for hand, weight in zip(group, weights)]}
            for seat, (group, weights) in enumerate(zip(
                hands, ((1,), (1, 3), (1,), (1,), (1,), (2, 1, 0))))]
        self.history = [{"actor": 1, "action": "call", "probability_by_hand":
                         {"AsQc": 0.9, "AhQh": 0.4}},
                        {"actor": 2, "action": "fold", "probability_by_hand": {"2c3c": 0.25}}]

    def test_exact_control_and_reproducibility(self):
        exact = exact_range_conditioned_reach(self.profiles, self.history)
        sample = sampled_range_reach(self.profiles, self.history, draws=30000, seed=459)
        self.assertEqual(sample, sampled_range_reach(self.profiles, self.history, draws=30000, seed=459))
        self.assertFalse(sample["exact"])
        lo, hi = sample["history_reach_interval"]
        self.assertLessEqual(lo, exact["history_reach_probability"])
        self.assertGreaterEqual(hi, exact["history_reach_probability"])
        reference = {r["hand"]: r["history_conditioned_weight"] for r in exact["combo_reaches"]}
        for row in sample["combo_reaches"]:
            lo, hi = row["history_conditioned_interval"]
            self.assertLessEqual(lo, reference[row["hand"]])
            self.assertGreaterEqual(hi, reference[row["hand"]])
        rows = [{"hand": hand, "transferred_best_action_regret_bb": value}
                for hand, value in (("8c9c", -1), ("TcJc", 3), ("QcQd", 50))]
        metrics = sampled_transfer_metrics(rows, sample, [r["hand"] for r in rows])
        interval = metrics["metrics"]["transferred_best_action_regret_bb"]["interval"]
        target = sum(reference[r["hand"]] * r["transferred_best_action_regret_bb"] for r in rows)
        self.assertLessEqual(interval[0], target)
        self.assertGreaterEqual(interval[1], target)
        self.assertEqual(sampled_transfer_metrics(rows[:-1], sample, [r["hand"] for r in rows])["metrics"], {})

    def test_no_observed_reach_is_unverified(self):
        self.history[0]["probability_by_hand"] = {"AsQc": 0., "AhQh": 0.}
        sample = sampled_range_reach(self.profiles, self.history, draws=100, seed=1)
        self.assertIsNone(sample["combo_reaches"][0]["history_conditioned_weight"])
        self.assertEqual(sample["combo_reaches"][0]["history_conditioned_interval"], [0., 1.])

    def test_reject_incomplete_evidence_and_bad_budgets(self):
        self.history[0]["probability_by_hand"].pop("AhQh")
        with self.assertRaises(MissingStrategyRows):
            sampled_range_reach(self.profiles, self.history, draws=10, seed=1)
        for draws, confidence in ((0, .95), (10_000_001, .95), (1, math.nan), (1, 1)):
            with self.assertRaises(ValueError):
                sampled_range_reach(self.profiles, [], draws=draws, seed=1, confidence=confidence)

    def test_comparison_rejects_mismatched_frozen_inputs(self):
        row = dict(variant="holdem", case_id="one", stack_bb=20, hand="8c9c",
                   source_tree_sha256="a", target_tree_sha256="b", source_action_ev_sha256="c",
                   target_action_ev_sha256="d", mapping_hash="e", range_profile_provenance=[])
        summary = dict(variant="holdem", case_id="one", stack_bb=20, decision_row_coverage={
                           "expected_combo_count": 1, "comparable_rows": 1, "assessment_error_count": 0},
                       frozen_inputs={"tree": "a"},
                       sampled_reach_estimate={"history_reach_interval": [0.1, 0.3]})
        sampled = dict(schema="v2", solver={}, results=[row], range_weighted_summaries=[summary])
        exact = copy.deepcopy(sampled)
        exact["range_weighted_summaries"][0]["history_reach_probability"] = 0.4
        self.assertEqual(len(compare(sampled, exact)["violations"]), 1)
        exact["results"][0]["target_action_ev_sha256"] = "changed"
        with self.assertRaises(ValueError):
            compare(sampled, exact)


if __name__ == "__main__":
    unittest.main()
