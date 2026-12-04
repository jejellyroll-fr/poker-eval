import unittest

from issue447_campaign import (
    WeightedRangePair,
    build_manifest,
    parse_combo_pair,
    parse_weighted_range_pair,
    decision_ev_diagnostics,
    summarize_fold_deltas,
    weighted_range_decision_economics,
    weighted_range_frequencies,
)


class ComboPairTests(unittest.TestCase):
    def test_accepts_disjoint_four_card_combos(self):
        self.assertEqual(
            parse_combo_pair("connected=AsAhKdQd:KsKhJcTc"),
            ("connected", "AsAhKdQd", "KsKhJcTc"),
        )

    def test_rejects_malformed_or_overlapping_combos(self):
        for value in (
            "missing-separator",
            "short=AsAhKd:KsKhJcTc",
            "duplicate=AsAsKdQd:KsKhJcTc",
            "overlap=AsAhKdQd:AsKhJcTc",
            "invalid=AsAhKdQx:KsKhJcTc",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_combo_pair(value)

    def test_manifest_keeps_combo_strata_separate_and_matched(self):
        manifest = build_manifest(
            100, 8, 8,
            [
                ("connected", "AsAhKdQd", "KsKhJcTc"),
                ("double_pair", "9s8s7d6d", "AcAdQcQh"),
            ],
        )
        self.assertEqual(len(manifest["cases"]), 36)
        self.assertEqual(len(manifest["paired_tree_controls"]), 18)
        cases = {case["id"]: case for case in manifest["cases"]}
        for pair in manifest["paired_tree_controls"]:
            baseline = cases[pair["baseline_case"]]
            intervention = cases[pair["intervention_case"]]
            self.assertEqual(baseline["ranges"], intervention["ranges"])
            self.assertIn(f"combo-{pair['combo_pair_id']}", baseline["tags"])
            self.assertIn(f"combo-{pair['combo_pair_id']}", intervention["tags"])

    def test_parses_weighted_concrete_ranges(self):
        pair = parse_weighted_range_pair(
            "sample=AsAhKdQd:1,2s2h3d4d:3=KsKhJcTc:2,AsAcJdTd:5"
        )
        self.assertIsInstance(pair, WeightedRangePair)
        self.assertEqual(pair.pair_id, "sample")
        self.assertEqual(pair.co_combos[1], ("2s2h3d4d", 3.0))
        self.assertEqual(pair.btn_combos[1], ("AsAcJdTd", 5.0))
        self.assertEqual(pair.co_solver_expression,
                         "AsAhKdQd:1,2s2h3d4d:3")
        self.assertEqual(pair.btn_solver_expression,
                         "KsKhJcTc:2,AsAcJdTd:5")
        for invalid in (
            "bad=AsAhKdQd:0=KsKhJcTc:1",
            "bad=AsAhKdQd:nan=KsKhJcTc:1",
            "bad=AsAhKdQd:1,AsAhKdQd:2=KsKhJcTc:1",
        ):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                parse_weighted_range_pair(invalid)

    def test_weighted_ranges_are_used_for_both_sides_of_each_pair(self):
        pair = parse_weighted_range_pair(
            "weighted=AsAhKdQd:1,2s2h3d4d:3=KsKhJcTc:2"
        )
        manifest = build_manifest(100, 8, 8, [pair])
        self.assertEqual(len(manifest["paired_tree_controls"]), 9)
        cases = {case["id"]: case for case in manifest["cases"]}
        for control in manifest["paired_tree_controls"]:
            baseline = cases[control["baseline_case"]]
            intervention = cases[control["intervention_case"]]
            self.assertEqual(
                baseline["ranges"],
                ["AsAhKdQd:1,2s2h3d4d:3", "KsKhJcTc:2"],
            )
            self.assertEqual(baseline["ranges"], intervention["ranges"])

    def test_weighted_aggregate_conditions_on_blockers_and_path_reach(self):
        def row(hand, node, action, probability):
            return {
                "hand": hand,
                "node_index": node,
                "action_probability": {action: probability},
            }

        rows = [
            row("AsAhKdQd", 0, "call", 0.2),
            row("AsAhKdQd", 3, "raise 4", 0.5),
            {"hand": "AsAhKdQd", "node_index": 5,
             "action_probability": {"fold": 0.5, "call": 0.4, "raise 8": 0.1}},
            {"hand": "AsAhKdQd", "node_index": 8,
             "action_probability": {"check": 0.3, "raise 3.5": 0.7}},
            row("2s2h3d4d", 0, "call", 0.6),
            {"hand": "2s2h3d4d", "node_index": 5,
             "action_probability": {"fold": 0.25, "call": 0.5, "raise 8": 0.25}},
            {"hand": "2s2h3d4d", "node_index": 8,
             "action_probability": {"check": 0.5, "raise 3.5": 0.5}},
            row("KsKhJcTc", 3, "raise 4", 0.5),
            row("AsAcJdTd", 3, "raise 4", 0.4),
        ]
        result = weighted_range_frequencies(
            rows,
            (("AsAhKdQd", 1.0), ("2s2h3d4d", 3.0)),
            (("KsKhJcTc", 2.0), ("AsAcJdTd", 5.0)),
        )
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["compatible_combo_pair_count"], 3)
        self.assertEqual(result["blocker_conditioned_root_weight_mass"], 23.0)
        self.assertAlmostEqual(result["p_co_limp"], 13.0 / 23.0)
        self.assertAlmostEqual(result["p_btn_iso_given_limp"], 5.6 / 13.0)
        self.assertAlmostEqual(result["p_co_fold_given_limp_iso"], 1.45 / 5.6)
        self.assertAlmostEqual(result["p_co_call_given_limp_iso"], 2.78 / 5.6)
        self.assertAlmostEqual(
            result["p_co_flop_lead_given_limp_iso_call"], 1.406 / 2.78
        )
        self.assertAlmostEqual(result["p_joint_limp_iso_fold_root"], 1.45 / 23.0)
        self.assertAlmostEqual(
            result["p_joint_limp_iso_call_flop_lead_root"], 1.406 / 23.0
        )

    def test_no_lead_tree_reports_zero_with_call_path_denominator(self):
        rows = [
            {"hand": "AsAhKdQd", "node_index": 0,
             "action_probability": {"call": 1.0}},
            {"hand": "KsKhJcTc", "node_index": 3,
             "action_probability": {"raise 4": 1.0}},
            {"hand": "AsAhKdQd", "node_index": 5,
             "action_probability": {"fold": 0.0, "call": 1.0}},
            {"hand": "AsAhKdQd", "node_index": 8,
             "action_probability": {"check": 1.0}},
        ]
        result = weighted_range_frequencies(
            rows, (("AsAhKdQd", 1.0),), (("KsKhJcTc", 1.0),)
        )
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["p_co_call_given_limp_iso"], 1.0)
        self.assertEqual(result["p_co_flop_lead_given_limp_iso_call"], 0.0)
        self.assertEqual(result["p_joint_limp_iso_call_flop_lead_root"], 0.0)

    def test_missing_flop_lead_row_is_not_reported_as_zero(self):
        rows = [
            {"hand": "AsAhKdQd", "node_index": 0,
             "action_probability": {"call": 1.0}},
            {"hand": "KsKhJcTc", "node_index": 3,
             "action_probability": {"raise 4": 1.0}},
            {"hand": "AsAhKdQd", "node_index": 5,
             "action_probability": {"fold": 0.0, "call": 1.0}},
        ]
        result = weighted_range_frequencies(
            rows, (("AsAhKdQd", 1.0),), (("KsKhJcTc", 1.0),)
        )
        self.assertEqual(result["status"], "missing_positive_reach_decisions")
        self.assertEqual(
            result["missing_positive_reach_decisions"],
            ["co_flop_lead_given_limp_iso_call"],
        )
        self.assertIsNone(result["p_co_flop_lead_given_limp_iso_call"])

    def test_unknown_flop_action_is_not_misclassified_as_no_lead(self):
        rows = [
            {"hand": "AsAhKdQd", "node_index": 0,
             "action_probability": {"call": 1.0}},
            {"hand": "KsKhJcTc", "node_index": 3,
             "action_probability": {"raise 4": 1.0}},
            {"hand": "AsAhKdQd", "node_index": 5,
             "action_probability": {"fold": 0.0, "call": 1.0}},
            {"hand": "AsAhKdQd", "node_index": 8,
             "action_probability": {"check": 0.5, "unknown": 0.5}},
        ]
        result = weighted_range_frequencies(
            rows, (("AsAhKdQd", 1.0),), (("KsKhJcTc", 1.0),)
        )
        self.assertEqual(result["status"], "unsupported_action_semantics")
        self.assertEqual(result["unsupported_action_semantics"],
                         ["co_flop_action_semantics"])
        self.assertIsNone(result["p_co_flop_lead_given_limp_iso_call"])

    def test_decision_ev_separates_mix_difference_from_economic_loss(self):
        def action_ev(mean, stderr=0.1):
            return {"mean_bb": mean, "standard_error_bb": stderr, "samples": 100}

        equal_value_mix = {
            "action_probability": {"call": 0.7, "raise 4": 0.3},
            "conditional_action_ev": {
                "call": action_ev(2.0), "raise 4": action_ev(2.0),
            },
        }
        material_gap_mix = {
            "action_probability": {"call": 0.7, "raise 4": 0.3},
            "conditional_action_ev": {
                "call": action_ev(2.0), "raise 4": action_ev(1.0),
            },
        }

        equal_score = decision_ev_diagnostics(equal_value_mix)
        material_score = decision_ev_diagnostics(material_gap_mix)
        self.assertEqual(equal_score["status"], "estimated_point_loss")
        self.assertAlmostEqual(equal_score["estimated_local_ev_loss_bb"], 0.0)
        self.assertEqual(material_score["best_action"], "call")
        self.assertAlmostEqual(material_score["policy_ev_bb"], 1.7)
        self.assertAlmostEqual(material_score["estimated_local_ev_loss_bb"], 0.3)
        self.assertEqual(
            material_score["scope"],
            "single_decision_point_estimate; no confidence or exploitability claim",
        )

    def test_decision_ev_marks_missing_and_misaligned_evidence(self):
        row = {"action_probability": {"call": 0.7, "raise 4": 0.3}}
        self.assertEqual(
            decision_ev_diagnostics(row)["status"],
            "conditional_action_ev_unavailable",
        )
        row["conditional_action_ev"] = {
            "call": {"mean_bb": 1.0, "standard_error_bb": 0.1, "samples": 10},
            "bet 4": {"mean_bb": 1.0, "standard_error_bb": 0.1, "samples": 10},
        }
        self.assertEqual(
            decision_ev_diagnostics(row)["status"], "action_semantics_mismatch"
        )

    def test_weighted_decision_economics_conditions_ev_loss_on_path_reach(self):
        def action_ev(mean):
            return {"mean_bb": mean, "standard_error_bb": 0.05, "samples": 128}

        rows = [
            {"hand": "AsAhKdQd", "node_index": 0,
             "action_probability": {"call": 0.5, "fold": 0.5}},
            {"hand": "KsKhJcTc", "node_index": 3,
             "action_probability": {"raise 4": 0.4, "check": 0.6}},
            {"hand": "AsAhKdQd", "node_index": 5,
             "action_probability": {"fold": 0.1, "call": 0.8, "raise 8": 0.1},
             "conditional_action_ev": {
                 "fold": action_ev(-0.5), "call": action_ev(0.0),
                 "raise 8": action_ev(0.2),
             }},
            {"hand": "AsAhKdQd", "node_index": 8,
             "action_probability": {"check": 0.75, "raise 3.5": 0.25},
             "conditional_action_ev": {
                 "check": action_ev(3.0), "raise 3.5": action_ev(4.0),
             }},
        ]
        result = weighted_range_decision_economics(
            rows, (("AsAhKdQd", 1.0),), (("KsKhJcTc", 1.0),), 8
        )
        self.assertEqual(result["status"], "complete_point_estimate")
        self.assertAlmostEqual(
            result["blocker_conditioned_reach_weight_mass"], 0.16
        )
        self.assertAlmostEqual(result["weighted_policy_ev_bb"], 3.25)
        self.assertAlmostEqual(result["weighted_best_action_ev_bb"], 4.0)
        self.assertAlmostEqual(
            result["weighted_estimated_local_ev_loss_bb"], 0.75
        )
        self.assertIn("not a confidence interval", result["uncertainty_scope"])

    def test_weighted_decision_economics_does_not_infer_zero_from_missing_path(self):
        rows = [
            {"hand": "KsKhJcTc", "node_index": 3,
             "action_probability": {"raise 4": 1.0}},
            {"hand": "AsAhKdQd", "node_index": 5,
             "action_probability": {"fold": 1.0},
             "conditional_action_ev": {
                 "fold": {"mean_bb": -0.5, "standard_error_bb": 0.0,
                          "samples": 10},
             }},
        ]
        result = weighted_range_decision_economics(
            rows, (("AsAhKdQd", 1.0),), (("KsKhJcTc", 1.0),), 5
        )
        self.assertEqual(result["status"], "incomplete_reach_or_ev_evidence")
        self.assertIn("co_limp_probability_missing", result["unsupported_rows"])

    def test_weighted_decision_economics_ignores_missing_zero_reach_decisions(self):
        rows = [
            {"hand": "AsAhKdQd", "node_index": 0,
             "action_probability": {"call": 0.0, "fold": 1.0}},
        ]
        result = weighted_range_decision_economics(
            rows, (("AsAhKdQd", 1.0),), (("KsKhJcTc", 1.0),), 5
        )
        self.assertEqual(result["status"], "zero_reach")
        self.assertEqual(result["blocker_conditioned_reach_weight_mass"], 0.0)
        self.assertEqual(result["unsupported_rows"], [])

    def test_weighted_aggregate_marks_missing_reachable_decisions_unsupported(self):
        rows = [
            {"hand": "AsAhKdQd", "node_index": 0,
             "action_probability": {"call": 1.0}},
            {"hand": "KsKhJcTc", "node_index": 3,
             "action_probability": {"raise 4": 1.0}},
        ]
        result = weighted_range_frequencies(
            rows, (("AsAhKdQd", 1.0),), (("KsKhJcTc", 1.0),)
        )
        self.assertEqual(result["status"], "missing_positive_reach_decisions")
        self.assertEqual(result["missing_positive_reach_decisions"], ["co_fold_given_limp_iso"])
        self.assertIsNone(result["p_co_limp"])

    def test_weighted_aggregate_ignores_missing_zero_reach_decisions(self):
        rows = [
            {"hand": "AsAhKdQd", "node_index": 0,
             "action_probability": {"call": 0.0, "fold": 1.0}},
        ]
        result = weighted_range_frequencies(
            rows, (("AsAhKdQd", 1.0),), (("KsKhJcTc", 1.0),)
        )
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["p_co_limp"], 0.0)
        self.assertIsNone(result["p_btn_iso_given_limp"])
        self.assertIsNone(result["p_co_fold_given_limp_iso"])
        self.assertIsNone(result["p_co_call_given_limp_iso"])
        self.assertIsNone(result["p_co_flop_lead_given_limp_iso_call"])

    def test_weighted_aggregate_rejects_overflowing_combo_weight_products(self):
        with self.assertRaisesRegex(ValueError, "weight mass overflowed"):
            weighted_range_frequencies(
                [], (("AsAhKdQd", 1e308),), (("KsKhJcTc", 1e308),)
            )

    def test_seed_summary_keeps_strata_separate_and_counts_undefined_paths(self):
        summary = summarize_fold_deltas([
            {
                "combo_pair_id": "connected",
                "effective_stack_bb": 20,
                "intervention_minus_baseline": {
                    "p_co_fold_given_limp_iso": 0.1,
                },
            },
            {
                "combo_pair_id": "connected",
                "effective_stack_bb": 20,
                "intervention_minus_baseline": {
                    "p_co_fold_given_limp_iso": 0.3,
                },
            },
            {
                "combo_pair_id": "connected",
                "effective_stack_bb": 20,
                "intervention_minus_baseline": {
                    "p_co_fold_given_limp_iso": None,
                },
            },
            {
                "combo_pair_id": "double_pair",
                "effective_stack_bb": 20,
                "intervention_minus_baseline": {
                    "p_co_fold_given_limp_iso": -0.2,
                },
            },
        ])
        self.assertEqual(len(summary), 2)
        self.assertEqual(summary[0]["combo_pair_id"], "connected")
        self.assertEqual(summary[0]["seed_count_with_defined_fold_path"], 2)
        self.assertEqual(summary[0]["undefined_fold_path_seed_count"], 1)
        self.assertAlmostEqual(summary[0]["mean_fold_probability_delta"], 0.2)
        self.assertAlmostEqual(
            summary[0]["between_seed_sample_sd"], 0.1414213562373095
        )
        self.assertEqual(summary[1]["combo_pair_id"], "double_pair")
        self.assertIsNone(summary[1]["between_seed_sample_sd"])


if __name__ == "__main__":
    unittest.main()
