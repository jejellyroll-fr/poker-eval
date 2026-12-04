import unittest

from issue447_campaign import (
    build_manifest,
    parse_combo_pair,
    summarize_fold_deltas,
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
