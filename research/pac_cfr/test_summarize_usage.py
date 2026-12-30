import unittest
import gzip
import json
from pathlib import Path

from research.pac_cfr.summarize_usage import summarize


class UsageSummaryTest(unittest.TestCase):
    def test_recorded_matrix(self):
        root = Path(__file__).resolve().parent
        with gzip.open(root / "adaptive_usage_matrix.json.gz", "rt") as source:
            result = summarize(json.load(source))
        self.assertEqual(result, json.loads((root / "adaptive_usage_summary.json").read_text()))
        self.assertEqual(result["valid_adaptive_runs"], 24)

    def test_counts_only_valid_adaptive_runs(self):
        usage = {"fixed16_commits": 1, "f32_commits": 1, "f64_commits": 2,
                 "f64_fallbacks": 1, "controller_bytes": 64}
        report = {"schema": "pe-plo4-cross-backend-matrix/v1", "cells": [
            {"precision": "adaptive", "valid": True, "runs": [{"adaptive_usage": usage}]},
            {"precision": "adaptive", "valid": False, "runs": [{}]},
            {"precision": "f64", "valid": True, "runs": [{}]},
        ]}
        result = summarize(report)
        self.assertEqual(result["valid_adaptive_runs"], 1)
        self.assertEqual(result["f64_commit_fraction"]["min"], .5)
        usage["f64_fallbacks"] = 3
        with self.assertRaises(ValueError):
            summarize(report)
        usage["f64_fallbacks"] = -1
        with self.assertRaises(ValueError):
            summarize(report)

    def test_missing_data_is_not_zero(self):
        report = {"schema": "pe-plo4-cross-backend-matrix/v1", "cells": [
            {"precision": "adaptive", "valid": True, "runs": [{}]},
        ]}
        with self.assertRaises(ValueError):
            summarize(report)


if __name__ == "__main__":
    unittest.main()
