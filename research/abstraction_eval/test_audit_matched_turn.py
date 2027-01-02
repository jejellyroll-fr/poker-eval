import copy
import gzip
import json
from pathlib import Path
import unittest

from .audit_matched_turn import audit, reconcile_frozen


class AuditMatchedTurnTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(Path(__file__).with_name("matched_turn_quality_results.json").read_text())

    def test_recorded_report(self):
        self.assertEqual(audit(self.report)["repetitions"], 36)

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
