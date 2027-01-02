import copy
import json
from pathlib import Path
import unittest

from benchmarks.solver.abstraction_policy_selection import select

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

    def test_one_seed_on_one_board_can_disqualify_a_policy(self):
        report = copy.deepcopy(self.report)
        row = report["boards"][2]["rows"][2]
        row["original_exploitability_pct_pot"] = 10000
        result = select(report, 0.5)
        candidate = next(c for c in result["candidates"] if c["policy"] == row["policy"]
                         and c["requested_buckets"] == row["strength_options"]["buckets"])
        self.assertEqual(candidate["rejections"], ["quality_limit"])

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


if __name__ == "__main__":
    unittest.main()
