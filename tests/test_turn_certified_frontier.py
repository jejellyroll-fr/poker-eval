import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
import turn_certified_frontier as frontier


class CertifiedFrontierTest(unittest.TestCase):
    def records(self):
        return [
            {"spot": "test", "seed": seed, "method": method, "horizon": horizon,
             "oracle": {"exploitability": (0.00001 if method == "cfr+" or horizon == 2 else 1.0)},
             "native_report": {"timing": {"solve_seconds": float(horizon * (2 if method == "cfr" else 1))}}}
            for seed in (11, 23) for method in frontier.METHODS for horizon in (1, 2)
        ]

    def test_paired_targets_and_censoring(self):
        rows = self.records()
        result = frontier.summarize(rows, [{"id": "test", "pot": 1}], (11, 23), (1, 2))
        first = result[0]
        self.assertEqual(first["methods"]["cfr"]["first_observed_horizon"], 2)
        self.assertEqual(first["methods"]["cfr+"]["first_observed_horizon"], 1)
        self.assertEqual(first["solve_speedup_vs_cfr"]["cfr+"], 4)
        rows[0]["oracle"]["exploitability"] = 1.0
        rows[1]["oracle"]["exploitability"] = 1.0
        result = frontier.summarize(rows, [{"id": "test", "pot": 1}], (11, 23), (1, 2))
        self.assertIsNone(result[0]["solve_speedup_vs_cfr"]["cfr+"])

    def test_rejects_missing_and_duplicate_runs(self):
        rows = self.records()
        for broken in (rows[:-1], rows + [rows[0]]):
            with self.assertRaises(ValueError):
                frontier.summarize(broken, [{"id": "test", "pot": 1}], (11, 23), (1, 2))


if __name__ == "__main__":
    unittest.main()
