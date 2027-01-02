from copy import deepcopy
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import sample_study


class RestrictionStudyTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(Path(__file__).with_name("restriction-comparison-v1.json").read_text())

    def test_recorded_paired_differences(self):
        report = self.report
        self.assertEqual(report["schema"], "pe-multiboard-restriction-comparison/v1")
        self.assertTrue(report["restricted"]["fold_or_allin"])
        for ordinary, restricted, comparison in zip(report["ordinary"]["fixtures"],
                                                     report["restricted"]["fixtures"],
                                                     report["comparisons"], strict=True):
            self.assertEqual(ordinary["fixture_sha256"], restricted["fixture_sha256"])
            for a, b, pair in zip(ordinary["runs"], restricted["runs"], comparison["paired_runs"], strict=True):
                self.assertEqual(a["seed"], b["seed"])
                self.assertEqual(a["deals"], b["deals"])
                for x, y, delta in zip(a["players"], b["players"], pair["seats"], strict=True):
                    for field in ("policy_ev", "br_ev", "br_gap"):
                        self.assertAlmostEqual(delta[field + "_change"], y[field] - x[field])
            for seat in comparison["seat_ranges"]:
                for field in ("policy_ev_change", "br_ev_change", "br_gap_change"):
                    values = [run["seats"][seat["seat"]][field] for run in comparison["paired_runs"]]
                    self.assertEqual(seat[field]["min"], min(values))
                    self.assertEqual(seat[field]["max"], max(values))
                    self.assertAlmostEqual(seat[field]["mean"], sum(values) / len(values))
        self.assertTrue(any(s["policy_ev_change"]["max"] != 0
                            for s in report["comparisons"][0]["seat_ranges"]))
        self.assertTrue(all(s["policy_ev_change"]["max"] == 0
                            for s in report["comparisons"][1]["seat_ranges"]))

    def test_unmatched_deals_rejected(self):
        ordinary, restricted = deepcopy(self.report["ordinary"]), deepcopy(self.report["restricted"])
        restricted["fixtures"][0]["runs"][0]["deals_sha256"] = "different"
        with patch.object(sample_study, "study", side_effect=[ordinary, restricted]):
            with self.assertRaisesRegex(ValueError, "same sampled game"):
                sample_study.compare_restriction("unused", 3, (123, 456))

    @unittest.skipUnless(os.environ.get("PE_MULTIBOARD_SAMPLE_BIN"), "native executable not supplied")
    def test_native_three_street_comparison(self):
        report = sample_study.compare_restriction(os.environ["PE_MULTIBOARD_SAMPLE_BIN"], 1, (123,),
                                                   streets=3, capacity=2)
        self.assertEqual(report["restricted"]["streets"], 3)
        self.assertEqual(len(report["comparisons"]), 2)


if __name__ == "__main__":
    unittest.main()
