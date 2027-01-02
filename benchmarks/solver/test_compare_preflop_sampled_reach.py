import copy
import unittest

from compare_preflop_sampled_reach import compare
from preflop_transfer_sampled_reach import METRIC_NAMES


def campaigns():
    result = dict(variant="holdem", case_id="case", stack_bb=20, hand="AsKd",
                  source_tree_sha256="source", target_tree_sha256="target",
                  source_action_ev_sha256="source-ev", target_action_ev_sha256="target-ev",
                  mapping_hash="map", range_profile_provenance=[])
    summary = dict(variant="holdem", case_id="case", stack_bb=20,
                   frozen_inputs={"tree": "frozen"}, decision_row_coverage={
                       "expected_combo_count": 1, "comparable_rows": 1, "assessment_error_count": 0},
                   sampled_reach_estimate={"history_reach_interval": [0.2, 0.4],
                     "reached_probability_interval": [.1, .2],
                     "combo_reaches": [{"hand": "AsKd", "history_conditioned_interval": [.4, .6]}],
                     "local_metrics": {"metrics": {name: {"interval": [-1, 1]} for name in METRIC_NAMES},
                         "paired_frequency_changes": {action: {"interval": [-.1, .1],
                             "direction": "inconclusive"} for action in ("raise", "continue")}}},
                   combo_reaches=[{"hand": "AsKd", "history_conditioned_weight": .5}],
                   history_reach_probability=0.3, weighted_metrics={name: 0.5 for name in METRIC_NAMES})
    report = dict(schema="campaign", solver={"sha256": "solver"}, results=[result],
                  range_weighted_summaries=[summary])
    return report, copy.deepcopy(report)


class ComparisonCoverageTests(unittest.TestCase):
    def test_complete_and_missing_evidence(self):
        sampled, exact = campaigns()
        self.assertEqual(compare(sampled, exact)["status"], "consistent")
        sampled["range_weighted_summaries"][0]["sampled_reach_estimate"] = {}
        report = compare(sampled, exact)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(len(report["unavailable"]), 4 + len(METRIC_NAMES))
        self.assertEqual(report["counts"]["metrics_compared"], 0)

    def test_invalid_and_violated_intervals(self):
        for interval in ([1, 0], [float("nan"), 1], [True, 1]):
            sampled, exact = campaigns()
            sampled["range_weighted_summaries"][0]["sampled_reach_estimate"]["history_reach_interval"] = interval
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                compare(sampled, exact)
        sampled, exact = campaigns()
        exact["range_weighted_summaries"][0]["history_reach_probability"] = 0.9
        report = compare(sampled, exact)
        self.assertEqual(report["status"], "violations")
        self.assertEqual(len(report["violations"]), 1)

    def test_empty_campaign_is_inconclusive(self):
        sampled, exact = campaigns()
        for report in (sampled, exact):
            report["results"] = []
            report["range_weighted_summaries"] = []
        self.assertEqual(compare(sampled, exact)["status"], "inconclusive")

    def test_missing_decisions_cannot_pass_as_complete(self):
        sampled, exact = campaigns()
        for report in (sampled, exact):
            report["results"] = []
        with self.assertRaisesRegex(ValueError, "decision row counts"):
            compare(sampled, exact)
        for report in (sampled, exact):
            report["range_weighted_summaries"][0]["decision_row_coverage"]["assessment_error_count"] = 1
        self.assertEqual(compare(sampled, exact)["status"], "inconclusive")

    def test_zero_interval_does_not_cover_rare_positive_mass(self):
        sampled, exact = campaigns()
        sampled["range_weighted_summaries"][0]["sampled_reach_estimate"]["history_reach_interval"] = [0., 0.]
        exact["range_weighted_summaries"][0]["history_reach_probability"] = 1e-100
        self.assertEqual(compare(sampled, exact)["status"], "violations")
        sampled["range_weighted_summaries"][0]["sampled_reach_estimate"]["history_reach_interval"] = [1e-100, 2e-100]
        exact["range_weighted_summaries"][0]["history_reach_probability"] = 0.
        self.assertEqual(compare(sampled, exact)["status"], "violations")

    def test_equivalent_hand_spellings_are_duplicate_decisions(self):
        sampled, exact = campaigns()
        for report in (sampled, exact):
            report["results"].append(dict(report["results"][0], hand="KdAs"))
        with self.assertRaisesRegex(ValueError, "duplicate decision hand"):
            compare(sampled, exact)

    def test_combo_reach_coverage_and_duplicates(self):
        sampled, exact = campaigns()
        self.assertEqual(compare(sampled, exact)["counts"]["combos_covered"], 1)
        combos = sampled["range_weighted_summaries"][0]["sampled_reach_estimate"]["combo_reaches"]
        combos[0]["history_conditioned_interval"] = [0, .1]
        self.assertEqual(compare(sampled, exact)["status"], "violations")
        combos.append(dict(combos[0], hand="KdAs"))
        with self.assertRaisesRegex(ValueError, "duplicate combo"):
            compare(sampled, exact)
        combos.clear()
        self.assertEqual(compare(sampled, exact)["status"], "inconclusive")

    def test_paired_coverage_and_direction_are_required(self):
        sampled, exact = campaigns()
        estimate = sampled["range_weighted_summaries"][0]["sampled_reach_estimate"]
        changes = estimate["local_metrics"]["paired_frequency_changes"]
        del changes["raise"]
        result = compare(sampled, exact)
        self.assertEqual(result["status"], "inconclusive")
        self.assertIn("paired_raise_frequency_change", [r["metric"] for r in result["unavailable"]])
        changes["raise"] = {"interval": [-.1, .1], "direction": "increase"}
        with self.assertRaisesRegex(ValueError, "paired direction"):
            compare(sampled, exact)
        changes["raise"] = {"interval": [.1, .2], "direction": "increase"}
        estimate["reached_probability_interval"] = [0, .2]
        with self.assertRaisesRegex(ValueError, "paired direction"):
            compare(sampled, exact)
        changes["raise"]["direction"] = "inconclusive"
        self.assertEqual(compare(sampled, exact)["status"], "violations")


if __name__ == "__main__":
    unittest.main()
