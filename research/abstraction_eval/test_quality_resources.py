import copy
import json
from pathlib import Path
import unittest

from research.abstraction_eval import matched_original_quality as quality
from research.abstraction_eval import quality_resources as resources


class QualityResourceTests(unittest.TestCase):
    def test_original_game_identity_rejects_mismatched_comparison(self):
        report = json.loads(Path(__file__).with_name("quality_resources_results.json").read_text())
        runs = [r["run"] for r in report["runs"] if r["repeat"] == 0]
        changed = copy.deepcopy(runs)
        changed[1]["specification"]["pot_bb"] += 1
        with self.assertRaises(ValueError):
            quality.matched_comparisons(changed)
        self.assertEqual(quality.original_game_hash(runs[0]["specification"]),
                         quality.original_game_hash(runs[1]["specification"]))

    def test_published_resources_and_censoring(self):
        report = json.loads(Path(__file__).with_name("quality_resources_results.json").read_text())
        rows = report["runs"]
        self.assertEqual(len(rows), 36)
        self.assertEqual(report["summary"], resources.summarize(rows))
        self.assertEqual(report["phase_comparisons"], resources.phase_comparisons(rows))
        for row in rows:
            self.assertGreater(row["process_wall_seconds"], 0)
            self.assertGreater(row["process_peak_rss_bytes"], 0)
            self.assertEqual(row["target_costs"], resources.target_costs(row["run"]))
            self.assertEqual(row["original_game_sha256"],
                             quality.original_game_hash(row["run"]["specification"]))
        for comparison in report["phase_comparisons"]:
            if comparison["abstraction"] != "identity":
                self.assertEqual(comparison["status"], "target_not_observed")
                self.assertIsNone(comparison["phase_speedup"])

    def test_invalid_campaign_inputs(self):
        for cards, repeats in (([], 1), ([4, 4], 1), ([3], 1), ([4], 0)):
            with self.assertRaises(ValueError):
                resources.campaign(cards, repeats)


if __name__ == "__main__":
    unittest.main()
