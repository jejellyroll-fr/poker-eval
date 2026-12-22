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

    def test_development_only_selector_coverage_rejects_protocol(self):
        fixture = freeze.json.loads(freeze.FIXTURE.read_text(encoding="utf-8"))
        fixture["contexts"][0]["board"] = "3c7d9hKsKd"
        coverage = freeze.context_coverage(
            fixture["contexts"][0]["board"],
            fixture["contexts"][0]["range0"],
            fixture["contexts"][0]["range1"],
        )
        self.assertEqual(coverage["structural_eligible_hands"], 1)
        with self.assertRaisesRegex(ValueError, "validation partition"):
            freeze.build_protocol(fixture)

    def test_zero_weight_eligible_holding_has_no_weighted_coverage(self):
        fixture = freeze.json.loads(freeze.FIXTURE.read_text(encoding="utf-8"))
        context = fixture["contexts"][0]
        context["board"] = "3c7d9hKsKd"
        context["range0"] = context["range0"].replace("KcKh9s9c:1", "KcKh9s9c:0")
        coverage = freeze.context_coverage(
            context["board"], context["range0"], context["range1"])
        self.assertEqual(coverage["structural_eligible_hands"], 1)
        self.assertEqual(coverage["positive_weight_eligible_hands"], 0)
        self.assertEqual(coverage["eligible_joint_mass"], "0")

    def test_colliding_opponent_hands_have_zero_eligible_joint_coverage(self):
        coverage = freeze.context_coverage(
            "3c7d9hKsKd",
            "KcKh9s9c:1",
            "KcAdJcTc:1,KhQcJs9c:1",
        )
        self.assertEqual(coverage["structural_eligible_hands"], 1)
        self.assertEqual(coverage["positive_weight_eligible_hands"], 1)
        self.assertEqual(coverage["compatible_positive_weight_eligible_hands"], 0)
        self.assertEqual(coverage["eligible_joint_mass"], "0")

    def test_eligible_hand_with_compatible_opponent_has_joint_coverage(self):
        coverage = freeze.context_coverage(
            "3c7d9hKsKd", "KcKh9s9c:1", "AcAdQcQd:1")
        self.assertEqual(coverage["compatible_positive_weight_eligible_hands"], 1)
        self.assertEqual(coverage["eligible_joint_mass"], "1")

    def test_very_small_positive_mass_is_not_rounded_to_zero(self):
        coverage = freeze.context_coverage(
            "3c7d9hKsKd",
            "KcKh9s9c:1e-300",
            "AcAdQcQd:1e-300",
        )
        self.assertEqual(coverage["compatible_positive_weight_eligible_hands"], 1)
        self.assertEqual(coverage["eligible_joint_mass"], "1E-600")

    def test_invalid_range_weights_are_rejected(self):
        for weight in ("nan", "inf", "-0.1", "broken"):
            with self.subTest(weight=weight), self.assertRaises(ValueError):
                freeze.context_coverage(
                    "3c7d9hKsKd", f"KcKh9s9c:{weight}", "AcAdQcQd:1")

    def test_protocol_never_claims_population_or_profitability(self):
        historical = freeze.json.loads(freeze.OUTPUT.read_text(encoding="utf-8"))
        self.assertEqual(historical["acceptance"]["population_profitability_claim"], "unsupported")
        self.assertIn("cannot support a population", historical["acceptance"]["interpretation"])


if __name__ == "__main__":
    unittest.main()
