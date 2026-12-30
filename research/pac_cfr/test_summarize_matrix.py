import gzip
import json
from pathlib import Path
import unittest

from research.pac_cfr.summarize_matrix import summarize


class MatchedMatrixTest(unittest.TestCase):
    def test_recorded_matrix(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "benchmarks/baseline/pe_plo4_pac_cfr_matched_matrix.json.gz",
                       "rt") as source:
            actual = summarize(json.load(source))
        expected = json.loads((root / "research/pac_cfr/matched_summary.json").read_text())
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual["groups"]), 8)
        self.assertTrue(all(g["paired_seeds"] == [11, 23, 37] for g in actual["groups"]))
        self.assertEqual(actual["excluded_candidate_cells"]["fixed16"], 36)

    def test_unknown_schema(self):
        with self.assertRaises(ValueError):
            summarize({"schema": "unknown"})


if __name__ == "__main__":
    unittest.main()
