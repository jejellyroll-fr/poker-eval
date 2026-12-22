import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization/freeze_prospective_economic.py"
SPEC = importlib.util.spec_from_file_location("freeze_prospective_economic", MODULE)
freeze = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(freeze)


class ProspectiveEconomicProtocolTests(unittest.TestCase):
    def test_quads_selector_has_zero_coverage_on_every_v1_context(self):
        fixture = freeze.json.loads(freeze.FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(len(fixture["contexts"]), 4)
        for context in fixture["contexts"]:
            self.assertEqual(
                freeze.selector_coverage(context["board"], context["range0"]), 0,
                context["context_id"],
            )
        with self.assertRaisesRegex(ValueError, "selector is ineligible"):
            freeze.build_protocol()

    def test_protocol_never_claims_population_or_profitability(self):
        historical = freeze.json.loads(freeze.OUTPUT.read_text(encoding="utf-8"))
        self.assertEqual(historical["acceptance"]["population_profitability_claim"], "unsupported")
        self.assertIn("cannot support a population", historical["acceptance"]["interpretation"])


if __name__ == "__main__":
    unittest.main()
