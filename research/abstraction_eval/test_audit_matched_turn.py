import copy
import gzip
import json
from pathlib import Path
import unittest

from .audit_matched_turn import audit, legal_deal_count, policy_row_count, reconcile_frozen
from . import matched_turn_quality as matched


class AuditMatchedTurnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(Path(__file__).with_name("matched_turn_quality_results.json").read_text())

    def test_recorded_report(self):
        self.assertEqual(audit(self.report)["repetitions"], 36)

    def test_invalid_card_and_weight_specifications(self):
        original = self.report["runs"][0]["specification"]
        for field in ("flop", "turns", "rivers", "hands", "weights"):
            spec = copy.deepcopy(original)
            if field == "flop":
                spec[field][0] = spec[field][1]
            elif field in ("turns", "rivers"):
                spec[field][0] = spec[field][1]
            elif field == "hands":
                spec[field][0][1] = list(reversed(spec[field][0][0]))
            else:
                spec[field][0].pop()
            with self.subTest(field=field), self.assertRaises(ValueError):
                legal_deal_count(spec)

    def test_self_consistent_wrong_fixture_is_rejected(self):
        report = copy.deepcopy(self.report)
        run = report["runs"][0]
        run["specification"]["pot_bb"] += 1
        run["fixture_sha256"] = matched.digest(run["specification"])
        for rep in run["repetitions"]:
            rep["fixture_sha256"] = run["fixture_sha256"]
        with self.assertRaisesRegex(ValueError, "fixture specification"):
            audit(report)

    def test_policy_row_coverage_is_counted_from_public_tree(self):
        for run in self.report["runs"]:
            expected = policy_row_count(run["specification"], run["mode"])
            for rep in run["repetitions"]:
                self.assertTrue(all(row["policy_rows"] == expected for row in rep["checkpoints"]))
        for field in ("policy_rows", "zero_reach_rows_uniform"):
            report = copy.deepcopy(self.report)
            report["runs"][0]["repetitions"][0]["checkpoints"][0][field] = -1
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "coverage"):
                audit(report)

    def test_reconcile_all_timed_checkpoints(self):
        path = Path(__file__).with_name("frozen_turn_policies_v1.json.gz")
        with gzip.open(path, "rt", encoding="utf-8") as source:
            frozen = json.load(source)
        self.assertEqual(reconcile_frozen(self.report, frozen)["compared_checkpoints"], 108)
        for field in ("value_bb", "original_nashconv_bb", "abstract_nashconv_bb", "policy_rows"):
            report = copy.deepcopy(self.report)
            report["runs"][0]["repetitions"][0]["checkpoints"][0][field] += 1
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "checkpoint differs"):
                reconcile_frozen(report, frozen)
        frozen["runs"].pop()
        with self.assertRaisesRegex(ValueError, "coverage"):
            reconcile_frozen(self.report, frozen)

    def test_v2_binds_timed_policy_identity(self):
        path = Path(__file__).with_name("frozen_turn_policies_v1.json.gz")
        with gzip.open(path, "rt", encoding="utf-8") as source:
            frozen = json.load(source)
        report = copy.deepcopy(self.report)
        report["schema"] = "pe-matched-turn-quality/v2"
        indexed = {(r["size"], r["mode"]): r for r in frozen["runs"]}
        for run in report["runs"]:
            hashes = {r["checkpoint"]["iteration"]: r["policy_sha256"]
                      for r in indexed[run["size"], run["mode"]]["checkpoints"]}
            for rep in run["repetitions"]:
                for row in rep["checkpoints"]:
                    row["policy_sha256"] = hashes[row["iteration"]]
        self.assertEqual(audit(report)["status"], "consistent")
        self.assertEqual(reconcile_frozen(report, frozen)["timed_policy_identity"], "matches_frozen")
        row = report["runs"][0]["repetitions"][0]["checkpoints"][0]
        row["policy_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "policy digest"):
            reconcile_frozen(report, frozen)
        del row["policy_sha256"]
        with self.assertRaisesRegex(ValueError, "policy digest"):
            audit(report)

    def test_reject_stale_or_incomplete_evidence(self):
        for change in ("specification", "repetition", "deals", "gain", "coverage", "timing", "target", "comparison"):
            report = copy.deepcopy(self.report)
            run = report["runs"][0]
            rep = run["repetitions"][0]
            if change == "specification":
                run["specification"]["pot_bb"] += 1
            elif change == "repetition":
                run["repetitions"].pop()
            elif change == "deals":
                rep["legal_deals"] += 1
            elif change == "gain":
                rep["checkpoints"][0]["original_nashconv_bb"] = 0
            elif change == "coverage":
                rep["checkpoints"][0]["missing_policy_rows"] = 1
            elif change == "timing":
                rep["checkpoints"][1]["solve_seconds"] = -1
            elif change == "target":
                rep["targets"]["0.5"]["censored"] = True
            else:
                report["matched_comparisons"][0]["solve_speedup"] = 99
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit(report)


if __name__ == "__main__":
    unittest.main()
