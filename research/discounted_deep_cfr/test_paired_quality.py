import copy
import gzip
import hashlib
import json
import unittest
from pathlib import Path

from research.discounted_deep_cfr.paired_quality import paired_quality


class PairedQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        results = Path(__file__).with_name("results")
        with gzip.open(results / "paper-alpha-bounded-v1.json.gz", "rt") as source:
            cls.discounted = json.load(source)
        with gzip.open(results / "paper-alpha-matched-predictive-v2.json.gz", "rt") as source:
            cls.predictive = json.load(source)

    def test_archived_pairs_and_differences(self):
        report = paired_quality(self.discounted, self.predictive)
        expected = json.loads((Path(__file__).with_name("results") /
                               "paper-alpha-paired-quality-v1.json").read_text())
        results = Path(__file__).with_name("results")
        self.assertEqual(expected.pop("archive_sha256"), [
            hashlib.sha256((results / name).read_bytes()).hexdigest()
            for name in ("paper-alpha-bounded-v1.json.gz", "paper-alpha-matched-predictive-v2.json.gz")])
        self.assertEqual(report, expected)
        self.assertEqual(len(report["groups"]), 12)
        for group in report["groups"]:
            self.assertEqual([p["seed"] for p in group["pairs"]], report["seeds"])
            for pair in group["pairs"]:
                self.assertEqual(pair["difference"], pair["candidate"] - pair["reference"])
            self.assertEqual(group["candidate_better"],
                             sum(p["difference"] < 0 for p in group["pairs"]))

    def test_rejects_unmatched_baseline_settings(self):
        discounted, predictive = copy.deepcopy((self.discounted, self.predictive))
        for archive, variant in ((discounted, "discounted"), (predictive, "predictive")):
            for policy in archive["policies"]:
                if policy["variant"] == variant and policy["baseline"] == "learned":
                    policy["config"]["gamma"] = 99
        with self.assertRaisesRegex(ValueError, "across baselines"):
            paired_quality(discounted, predictive)

    def test_rejects_different_utility_scales(self):
        discounted = copy.deepcopy(self.discounted)
        row = next(r for r in discounted["summary"]["runs"] if r["variant"] == "discounted")
        row["utility_scale"] *= 2
        row["normalized_exploitability"] = row["exploitability"] / row["utility_scale"]
        with self.assertRaisesRegex(ValueError, "utility scales"):
            paired_quality(discounted, self.predictive)


if __name__ == "__main__":
    unittest.main()
