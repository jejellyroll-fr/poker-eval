import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization/freeze_prospective_economic.py"
SPEC = importlib.util.spec_from_file_location("freeze_prospective_economic", MODULE)
freeze = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(freeze)


class ProspectiveEconomicProtocolTests(unittest.TestCase):
    def test_protocol_freezes_contexts_and_semantic_rule_before_execution(self):
        plan = freeze.build_protocol()
        self.assertTrue(plan["freeze_before_solver_or_candidate_evaluation"])
        self.assertFalse(plan["outcomes_inspected_before_freeze"])
        self.assertEqual(plan["execution_status"], "NOT EXECUTED")
        self.assertEqual(plan["splits"], {
            "development": 2, "validation": 1, "final_test": 1,
        })
        self.assertFalse(plan["frozen_semantic_rule"]["literal_node_ids_or_private_card_strings_used"])
        self.assertEqual(len({row["board_suit_isomorphism_key"]
                              for row in plan["context_manifest"]}), 4)
        self.assertEqual(len({row["range_spec_sha256"]
                              for row in plan["context_manifest"]}), 4)

    def test_protocol_never_claims_population_or_profitability(self):
        plan = freeze.build_protocol()
        self.assertEqual(plan["acceptance"]["population_profitability_claim"], "unsupported")
        self.assertIn("cannot support a population", plan["acceptance"]["interpretation"])


if __name__ == "__main__":
    unittest.main()
