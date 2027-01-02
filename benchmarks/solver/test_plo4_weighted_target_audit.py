import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from plo4_weighted_target_audit import audit

ARCHIVE = Path(__file__).parent / "experiments/issue284_weighted_multisize/profiles.json.gz"


class TargetAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(ARCHIVE, "rt", encoding="utf-8") as source:
            cls.records = [json.loads(line) for line in source]

    def test_complete_grid_and_censoring(self):
        result = audit(self.records)
        self.assertEqual(len(result), 9)
        published = json.loads(ARCHIVE.with_name("target_audit_v1.json").read_text())
        self.assertEqual(published["archive_sha256"], hashlib.sha256(ARCHIVE.read_bytes()).hexdigest())
        self.assertEqual(published["results"], result)
        for targets in result.values():
            for entry in targets.values():
                if entry["reached"] < 3:
                    self.assertIsNone(entry["median_solve_seconds_all_seeds"])

    def test_partial_hits_and_later_regression(self):
        records = copy.deepcopy(self.records)
        group = [r for r in records if r["spot"] == "k9" and r["method"] == "cfr"]
        for r in group:
            r["certificate"]["exploitability"]["percent_of_reference_pot"] = 1.
            if r["seed"] == 11 and r["iteration"] == 100:
                r["certificate"]["exploitability"]["percent_of_reference_pot"] = 0.
        target = audit(records)["k9/cfr"]["0.1"]
        self.assertEqual(target["reached"], 1)
        self.assertIsNone(target["median_solve_seconds_all_seeds"])
        self.assertIsNotNone(target["median_solve_seconds_hits_only"])
        self.assertTrue(target["runs"][0]["later_quality_regression"])

    def test_reject_incomplete_duplicate_and_unmatched(self):
        for records in (self.records[:-1], self.records + self.records[:1]):
            with self.assertRaises(ValueError):
                audit(records)
        records = copy.deepcopy(self.records)
        records[0]["certificate"]["strategy_hash"] = "wrong"
        with self.assertRaises(ValueError):
            audit(records)
        records = copy.deepcopy(self.records)
        records[0]["solve_process_seconds"] = float("nan")
        with self.assertRaises(ValueError):
            audit(records)


if __name__ == "__main__":
    unittest.main()
