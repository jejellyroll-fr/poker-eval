import copy
import importlib.util
import json
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "hybrid_complexity_frontier",
    ROOT / "research/strategy_generalization/hybrid_complexity_frontier.py",
)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)
DATA = ROOT / "research/strategy_generalization/results"


class HybridComplexityTests(unittest.TestCase):
    def test_subset_order_and_full_oracle(self):
        self.assertEqual(module.subsets("ABC"), ["none", "A", "B", "C", "AB", "AC", "BC", "ABC"])
        matrix = {"A": {"x": 10, "y": 0}, "B": {"x": 0, "y": 10}}
        prior = {"x": 0.5, "y": 0.5}
        result = module.minimax_with_oracle(matrix, {"x": 10, "y": 10}, prior)
        self.assertEqual(result["max_regret_chips"], "5")
        self.assertEqual(result["weights"], {"A": "1/2", "B": "1/2"})
        restricted = module.minimax_with_oracle({"A": matrix["A"]}, {"x": 10, "y": 20}, prior)
        self.assertEqual(restricted["max_regret_chips"], "20")

    def test_budget_is_per_policy_and_oracle_is_fixed(self):
        matrix = {c: {"x": 0, "y": 0} for c in module.subsets("ABC")}
        matrix["ABC"] = {"x": 10, "y": 10}
        result = module.budget_analysis(matrix, {"x": 0.5, "y": 0.5}, 1)
        self.assertEqual(result["0"]["mixed_minimax"]["max_regret_chips"], "10")
        self.assertEqual(result["0"]["regret_capped_nominal"]["status"], "infeasible")
        self.assertEqual(result["3"]["mixed_minimax"]["max_regret_chips"], "0")
        self.assertEqual(result["3"]["regret_capped_nominal"]["status"], "optimal")

    def test_nominal_and_constrained_regret_use_full_family(self):
        matrix = {c: {"x": 0, "y": 0} for c in module.subsets("ABC")}
        matrix["ABC"] = {"x": 10, "y": 20}
        result = module.budget_analysis(matrix, {"x": 0.5, "y": 0.5}, 25)
        for selection in ("nominal", "regret_capped_nominal"):
            self.assertEqual(result["0"][selection]["regret_by_model_chips"], {"x": "10", "y": "20"})
            self.assertEqual(result["3"][selection]["regret_by_model_chips"], {"x": "0", "y": "0"})

    def test_attribution_rejects_modified_identity_and_marginal(self):
        report = json.loads((DATA / "hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json").read_text())
        matrix = report["candidate_ev_by_model_chips"]
        module.audit_attribution(report, matrix)
        model = report["model_set"][0]
        for field in ("hero_hand", "marginal_root_ev_delta_chips"):
            bad = copy.deepcopy(report)
            item = bad["intervention_provenance"]["AB"]["attribution_by_model"][model]["interventions"]["A"]
            item[field] = "wrong" if field == "hero_hand" else 999
            with self.assertRaises(ValueError):
                module.audit_attribution(bad, matrix)

    def test_frozen_report_reproduces(self):
        report = module.build_report({
            "historical": DATA / "hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json",
            "registry": DATA / "hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json",
        }, ROOT / "research/strategy_generalization/fixtures/hybrid-complexity-frontier-v1.json")
        expected = json.loads((DATA / "hybrid-complexity-frontier-v1/report.json").read_text())
        self.assertEqual(report, expected)
        for source in report["results"].values():
            for budgets in source["budgets_by_prior"].values():
                risks = [Fraction(budgets[str(i)]["mixed_minimax"]["max_regret_chips"]) for i in range(4)]
                self.assertEqual(risks, sorted(risks, reverse=True))


if __name__ == "__main__":
    unittest.main()
