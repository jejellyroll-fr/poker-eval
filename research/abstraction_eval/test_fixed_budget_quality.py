import copy
import gzip
import json
from pathlib import Path
import unittest

from research.abstraction_eval import fixed_budget_quality as budget

HERE = Path(__file__).parent


class FixedBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(HERE / "fixed_budget_turn_source_v1.json.gz", "rt") as source:
            cls.report = json.load(source)

    def test_published_results_and_independent_frozen_policies(self):
        with gzip.open(HERE / "fixed_budget_turn_frozen_v1.json.gz", "rt") as source:
            frozen = json.load(source)
        result = budget.summarize(self.report)
        from research.abstraction_eval import frozen_turn_audit
        result["frozen_audit"] = frozen_turn_audit.audit(frozen)
        result["frozen_reconciliation"] = budget.audit_matched_turn.reconcile_frozen(self.report, frozen)
        result["frozen_report_sha256"] = budget.matched.digest(frozen)
        self.assertEqual(result, json.loads((HERE / "fixed_budget_turn_results_v1.json").read_text()))
        self.assertEqual(result["frozen_reconciliation"]["compared_checkpoints"], 324)

    def test_budget_boundaries_and_missing_observations(self):
        result = budget.summarize(self.report, (1e-12, 1000.))
        for group in result["results"].values():
            early, late = group["budgets"]["1e-12"], group["budgets"]["1000.0"]
            self.assertIsNone(early["quality_min_median_max_bb"])
            self.assertIsNone(early["candidate_minus_identity_bb"]["median_all_repeats"])
            for sample in late["runs"]:
                self.assertEqual(sample["iteration"], 500)
                self.assertTrue(sample["horizon_exhausted"])
                self.assertLessEqual(sample["phase_seconds"], 1000.)
        for invalid in ((), (0.,), (float("nan"),), (.1, .1), (.2, .1)):
            with self.assertRaises(ValueError):
                budget.summarize(self.report, invalid)

    def test_reject_incomplete_source(self):
        report = copy.deepcopy(self.report)
        report["runs"][0]["repetitions"][0]["checkpoints"].pop()
        with self.assertRaises(ValueError):
            budget.summarize(report)


if __name__ == "__main__":
    unittest.main()
