import copy
import json
from pathlib import Path
import unittest

from benchmarks.solver.abstraction_policy_selection import quality_memory_frontier, select

REPORT = Path(__file__).resolve().parents[1] / "baseline/pe_abstraction_multiboard_macos_arm64.json"


class AbstractionPolicySelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(REPORT.read_text())

    def test_recorded_report_selects_only_eligible_candidates(self):
        result = select(self.report, 0.5)
        selected = result["selected"]
        self.assertIsNotNone(selected)
        self.assertLessEqual(selected["worst_loss_pp"], 0.5)
        self.assertEqual(len(result["candidates"]), 10)
        self.assertEqual(len(selected["observations"]),
                         3 if selected["requested_buckets"] == 0 else 9)
        self.assertIsNone(select(self.report, 0.5, max_bytes=1)["selected"])

    def test_frontier_preserves_ties_and_excludes_strictly_dominated_policies(self):
        candidates = [{"policy": name, "requested_buckets": 0, "peak_bytes": size,
                       "worst_loss_pp": loss} for name, size, loss in
                      (("a", 10, 2), ("b", 10, 2), ("c", 20, 1), ("d", 20, 3))]
        expected = ["a", "b", "c"]
        for rows in (candidates, list(reversed(candidates))):
            self.assertEqual([c["policy"] for c in quality_memory_frontier(rows)], expected)

    def test_frontier_respects_projection_scope_and_reports_worst_observations(self):
        result = select(self.report, 0.5, require_lossless_projection=True)
        self.assertTrue(result["quality_memory_frontier"])
        for candidate in result["quality_memory_frontier"]:
            self.assertTrue(candidate["projection_lossless"])
            self.assertTrue(candidate["worst_loss_observations"])
            self.assertEqual(candidate["worst_loss_observations"],
                             [{"board": row["board"], "seed": row["seed"]}
                              for row in candidate["observations"]
                              if row["loss_pp"] == candidate["worst_loss_pp"]])

    def test_one_seed_on_one_board_can_disqualify_a_policy(self):
        report = copy.deepcopy(self.report)
        row = report["boards"][2]["rows"][2]
        row["original_exploitability_pct_pot"] = 10000
        row["original_exploitability_chips_per_hand"] = 10000
        result = select(report, 0.5)
        candidate = next(c for c in result["candidates"] if c["policy"] == row["policy"]
                         and c["requested_buckets"] == row["strength_options"]["buckets"])
        self.assertEqual(candidate["rejections"], ["quality_limit"])

    def test_lossless_projection_is_independent_of_policy_label(self):
        result = select(self.report, 100, require_lossless_projection=True)
        self.assertEqual(result["selected"]["policy"], "none_identity")
        suit = next(c for c in result["candidates"] if c["policy"] == "lossless_suit")
        self.assertFalse(suit["projection_lossless"])
        self.assertIn("projection_loss", suit["rejections"])
        self.assertGreater(suit["max_projection_error"], 0)
        self.assertIsNone(select(self.report, 100, max_bytes=1, require_lossless_projection=True)["selected"])

    def test_projection_error_limit_applies_to_every_observation_and_frontier(self):
        result = select(self.report, 100, max_projection_error=0)
        for candidate in result["candidates"]:
            self.assertEqual("projection_error_limit" in candidate["rejections"],
                             candidate["max_projection_error"] > 0)
        self.assertTrue(all(c["max_projection_error"] == 0
                            for c in result["quality_memory_frontier"]))
        self.assertIsNotNone(select(self.report, 100, max_projection_error=1)["selected"])
        for invalid in (-1, 1.01, True, float("nan"), float("inf")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                select(self.report, 100, max_projection_error=invalid)

    def test_reject_inconsistent_quality_units_and_projection(self):
        for field, value in (("original_exploitability_pct_pot", 1),
                             ("projection_lossless", True), ("bucket_count", 999)):
            report = copy.deepcopy(self.report)
            report["boards"][0]["rows"][2][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                select(report, 100)

    def test_reject_incomplete_incomparable_and_invalid_limits(self):
        for limit in (-1, float("nan"), float("inf"), True):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                select(self.report, limit)
        for change in ("board", "rules", "reference", "seed"):
            report = copy.deepcopy(self.report)
            if change == "board":
                report["boards"].pop()
            elif change == "rules":
                report["boards"][0]["rows"][1]["rules"] = 999
            elif change == "reference":
                report["boards"][0]["rows"][0]["projection_lossless"] = False
            else:
                report["boards"][0]["rows"][2]["seed"] = 999
            with self.subTest(change=change), self.assertRaises(ValueError):
                select(report, 1)

    def test_reject_different_training_settings_and_texture_filters(self):
        for value in (True, -1, 0, 1.5, float("nan"), 128):
            report = copy.deepcopy(self.report)
            report["boards"][0]["rows"][2]["strength_options"]["max_samples"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                select(report, 1)
        report = copy.deepcopy(self.report)
        for row in report["boards"][0]["rows"][2:]:
            row["strength_options"]["max_samples"] = 128
        with self.assertRaisesRegex(ValueError, "across boards"):
            select(report, 1)
        report = copy.deepcopy(self.report)
        report["boards"][0]["rows"][2]["texture_filter"] = 2
        with self.assertRaisesRegex(ValueError, "texture filter"):
            select(report, 1)


if __name__ == "__main__":
    unittest.main()
