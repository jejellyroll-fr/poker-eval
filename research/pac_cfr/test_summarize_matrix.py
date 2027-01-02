import gzip
import copy
import json
from pathlib import Path
import unittest

from research.pac_cfr.summarize_matrix import summarize


class MatchedMatrixTest(unittest.TestCase):
    def test_sampled_matrix(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "research/pac_cfr/sampled_matrix.json.gz", "rt") as source:
            actual = summarize(json.load(source))
        expected = json.loads((root / "research/pac_cfr/sampled_summary.json").read_text())
        self.assertEqual(actual, expected)
        self.assertTrue(all("sampled_peak_storage_reduction" in g for g in actual["groups"]))

    def test_recorded_matrix(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "benchmarks/baseline/pe_plo4_pac_cfr_matched_matrix.json.gz",
                       "rt") as source:
            actual = summarize(json.load(source))
        expected = json.loads((root / "research/pac_cfr/matched_summary.json").read_text())
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual["groups"]), 8)
        self.assertTrue(all(g["paired_solver_seeds"] == [11, 23, 37] and
                            g["distinct_range_pairs"] == 1 for g in actual["groups"]))
        self.assertEqual(actual["distinct_range_pairs_by_spot"],
                         {"a7_dry": 1, "k9_certified": 1, "qj_wet": 1})
        self.assertEqual(actual["excluded_candidate_cells"]["fixed16"], 36)

    def test_unknown_schema(self):
        with self.assertRaises(ValueError):
            summarize({"schema": "unknown"})

    def test_quality_flags_cannot_override_certificate_evidence(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "research/pac_cfr/sampled_matrix.json.gz", "rt") as source:
            original = json.load(source)
        for mutation in ("parity", "certificate", "game", "target", "summary", "reference_parity"):
            with self.subTest(mutation=mutation):
                report = copy.deepcopy(original)
                cell = next(c for c in report["cells"] if c["precision"] == "adaptive" and c["valid"])
                run = cell["runs"][0]
                if mutation == "parity":
                    cell["metrics"]["parity_ok"] = False
                elif mutation == "certificate":
                    run["certificate"]["verdict"] = "estimated"
                elif mutation == "game":
                    run["certificate"]["tree_hash"] = "different"
                elif mutation == "target":
                    run["certificate"]["exploitability"]["mbb_per_game"] = cell["target_mbb"] + 1
                elif mutation == "summary":
                    cell["metrics"]["certificate_exploitability_mbb_per_game"]["max"] += 1
                else:
                    exp = run["certificate"]["exploitability"]["mbb_per_game"] * 0.9
                    run["certificate"]["exploitability"]["mbb_per_game"] = exp
                    run["certificate_metrics"]["exploitability_mbb_per_game"] = exp
                    cell["metrics"]["certificate_exploitability_mbb_per_game"].update(
                        median=exp, max=exp)
                with self.assertRaises(ValueError):
                    summarize(report)

    def test_sampled_peak_requires_both_sides_and_cannot_be_below_final(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "benchmarks/baseline/pe_plo4_pac_cfr_matched_matrix.json.gz",
                       "rt") as source:
            report = json.load(source)
        candidate = next(c for c in report["cells"]
                         if c["precision"] == "adaptive" and c["valid"])
        reference = next(c for c in report["cells"]
                         if c["cell_id"] == candidate["reference_cell_id"])
        for cell in report["cells"]:
            final = cell["metrics"]["storage_bytes"]["median"]
            cell["metrics"]["sampled_peak_storage_bytes"] = {"median": final + 100}
        result = summarize(report)
        self.assertTrue(result["schema"].endswith("/v3"))
        self.assertTrue(any("sampled_peak_storage_reduction" in g for g in result["groups"]))
        candidate["metrics"]["sampled_peak_storage_bytes"]["median"] = 1
        with self.assertRaises(ValueError):
            summarize(report)

    def test_empty_optional_peak_is_unavailable(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "benchmarks/baseline/pe_plo4_pac_cfr_matched_matrix.json.gz",
                       "rt") as source:
            report = json.load(source)
        expected = summarize(report)
        for cell in report["cells"]:
            cell["metrics"]["sampled_peak_storage_bytes"] = {"count": 0, "median": None}
        self.assertEqual(summarize(report), expected)
        candidate = next(c for c in report["cells"]
                         if c["precision"] == "adaptive" and c["valid"])
        candidate["metrics"]["sampled_peak_storage_bytes"] = {
            "count": 1, "median": candidate["metrics"]["storage_bytes"]["median"] + 100
        }
        with self.assertRaises(ValueError):
            summarize(report)

    def test_rejects_mismatched_reference_and_invalid_metrics(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "benchmarks/baseline/pe_plo4_pac_cfr_matched_matrix.json.gz",
                       "rt") as source:
            report = json.load(source)
        candidate = next(c for c in report["cells"]
                         if c["precision"] == "adaptive" and c["valid"])
        original = copy.deepcopy(candidate)
        candidate["seed"] += 1
        with self.assertRaises(ValueError):
            summarize(report)
        candidate.clear()
        candidate.update(copy.deepcopy(original))
        candidate["metrics"]["storage_bytes"]["median"] = float("nan")
        with self.assertRaises(ValueError):
            summarize(report)
        candidate.clear()
        candidate.update(original)
        report["cells"].append(candidate)
        with self.assertRaises(ValueError):
            summarize(report)


if __name__ == "__main__":
    unittest.main()
