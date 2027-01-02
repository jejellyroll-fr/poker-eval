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

    def test_comparisons_reject_missing_duplicate_or_invalid_evidence(self):
        report = json.loads(Path(__file__).with_name("quality_resources_results.json").read_text())
        rows = [r for r in report["runs"] if r["repeat"] == 0 and r["run"]["hole_cards"] == 4]
        for mutation in ("missing_target", "missing_target_everywhere", "duplicate_target", "duplicate_run",
                         "missing_mode", "no_reference", "nonfinite_time", "game_mismatch"):
            changed = copy.deepcopy(rows)
            candidate = next(r for r in changed if r["run"]["abstraction"] != "identity")
            if mutation == "missing_target":
                candidate["target_costs"].pop()
            elif mutation == "missing_target_everywhere":
                for row in changed:
                    row["target_costs"].pop()
            elif mutation == "duplicate_target":
                candidate["target_costs"].append(candidate["target_costs"][0])
            elif mutation == "duplicate_run":
                changed.append(copy.deepcopy(candidate))
            elif mutation == "missing_mode":
                changed.remove(candidate)
            elif mutation == "no_reference":
                changed = [candidate]
            elif mutation == "nonfinite_time":
                candidate["target_costs"][0].update(status="observed", measured_phase_seconds=float("nan"))
            else:
                candidate["original_game_sha256"] = "different"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                resources.phase_comparisons(changed)

    def test_comparisons_match_targets_by_identity(self):
        report = json.loads(Path(__file__).with_name("quality_resources_results.json").read_text())
        rows = [r for r in report["runs"] if r["repeat"] == 0 and r["run"]["hole_cards"] == 4]
        changed = copy.deepcopy(rows)
        for row in changed:
            if row["run"]["abstraction"] != "identity":
                row["target_costs"].reverse()
        original = resources.phase_comparisons(rows)
        reordered = resources.phase_comparisons(changed)
        key = lambda r: (r["abstraction"], r["target_original_nashconv_bb"])
        self.assertEqual(sorted(original, key=key), sorted(reordered, key=key))

    def test_checkpoint_evidence_cannot_be_replaced_by_a_claimed_hit(self):
        report = json.loads(Path(__file__).with_name("quality_resources_results.json").read_text())
        run = copy.deepcopy(report["runs"][0]["run"])
        target = next(t for t in run["targets"] if t["first_observed"] is not None)
        target["first_observed"] = None
        with self.assertRaisesRegex(ValueError, "checkpoint evidence"):
            resources.target_costs(run)
        run = copy.deepcopy(report["runs"][0]["run"])
        run["checkpoints"][1]["iteration"] = run["checkpoints"][0]["iteration"]
        with self.assertRaisesRegex(ValueError, "invalid quality checkpoints"):
            resources.target_costs(run)

    def test_requested_coverage_includes_entire_card_and_repeat_groups(self):
        report = json.loads(Path(__file__).with_name("quality_resources_results.json").read_text())
        rows = [r for r in report["runs"] if r["repeat"] < 2 and r["run"]["hole_cards"] in (4, 5)]
        resources.phase_comparisons(rows, cards=(4, 5), repeats=2)
        for missing in ([r for r in rows if r["run"]["hole_cards"] != 5],
                        [r for r in rows if r["repeat"] != 1]):
            with self.assertRaisesRegex(ValueError, "campaign coverage"):
                resources.phase_comparisons(missing, cards=(4, 5), repeats=2)
        changed = copy.deepcopy(rows)
        cost = next(c for c in changed[0]["target_costs"] if c["status"] == "observed")
        cost["measured_phase_seconds"] *= 2
        with self.assertRaisesRegex(ValueError, "checkpoint evidence"):
            resources.phase_comparisons(changed)


if __name__ == "__main__":
    unittest.main()
