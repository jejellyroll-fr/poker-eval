import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization/freeze_prospective_economic.py"
SPEC = importlib.util.spec_from_file_location("freeze_prospective_economic", MODULE)
freeze = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(freeze)
sys.path.insert(0, str(MODULE.parent))
import generate_prospective_economic_v2 as v2_generator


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

    def test_v2_builder_rejects_zero_weight_positive_context(self):
        fixture = v2_generator.build_fixture()
        context = next(row for row in fixture["contexts"]
                       if row["context_id"] == "development-positive-1")
        context.update({
            "board": "3c7d9hKsKd",
            "range0": "KcKh9s9c:0",
            "range1": "AcAdQcQd:1",
            "coverage_expectation": "positive",
        })
        with self.assertRaisesRegex(
                ValueError,
                "positive context development-positive-1 lacks compatible eligible mass"):
            freeze.build_protocol(fixture)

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

    def test_v2_builder_rejects_positive_context_without_compatible_opponent(self):
        fixture = v2_generator.build_fixture()
        context = next(row for row in fixture["contexts"]
                       if row["context_id"] == "development-positive-1")
        context.update({
            "board": "3c7d9hKsKd",
            "range0": "KcKh9s9c:1",
            "range1": "KcAdJcTc:1,KhQcJs9c:1",
            "coverage_expectation": "positive",
        })
        with self.assertRaisesRegex(
                ValueError,
                "positive context development-positive-1 lacks compatible eligible mass"):
            freeze.build_protocol(fixture)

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

    def test_v2_fixture_has_independent_positive_and_negative_contexts_in_each_split(self):
        fixture = v2_generator.build_fixture()
        protocol = freeze.build_protocol(fixture)
        self.assertEqual(protocol["schema"], "pe-555-prospective-economic-protocol/v2")
        self.assertEqual(protocol["splits"], {
            "development": 4, "validation": 4, "final_test": 4,
        })
        self.assertEqual(len({row["board_suit_isomorphism_key"]
                              for row in protocol["context_manifest"]}), 12)
        for split in ("development", "validation", "final_test"):
            rows = [row for row in protocol["coverage_preflight"] if row["split"] == split]
            self.assertEqual(sum(row["coverage_expectation"] == "positive" for row in rows), 2)
            self.assertEqual(sum(row["coverage_expectation"] == "negative_control" for row in rows), 2)
            self.assertTrue(all(row["realized_intervention_coverage"] == "NOT_EXECUTED"
                                for row in rows))
            self.assertTrue(any(row["compatible_positive_weight_eligible_hands"] > 0
                                for row in rows if row["coverage_expectation"] == "positive"))
        serialized = (json.dumps(fixture, indent=2, sort_keys=True) + "\n").encode()
        self.assertEqual(protocol["fixture_sha256"], freeze.digest(serialized))

    def test_v2_rejects_partial_historical_holding_overlap(self):
        fixture = v2_generator.build_fixture()
        hand = fixture["contexts"][0]["range0"].split(",")[0].split(":")[0]
        reversed_hand = "".join(hand[i:i + 2] for i in (6, 4, 2, 0))
        boards, ranges = freeze._known_fixture_keys(
            freeze.ROOT / fixture["fixture_path"])
        ranges.add(freeze.canonical_range_family(reversed_hand + ":1"))
        with mock.patch.object(freeze, "_known_fixture_keys", return_value=(boards, ranges)):
            with self.assertRaisesRegex(ValueError, "historical holding overlap"):
                freeze.build_protocol(fixture)

    def test_v2_rejects_partial_holding_overlap_between_contexts(self):
        fixture = v2_generator.build_fixture()
        first, second = fixture["contexts"][:2]
        hand = first["range0"].split(",")[0].split(":")[0]
        second["range0"] += "," + hand + ":0"
        with self.assertRaisesRegex(ValueError, "reused holding across contexts"):
            freeze.build_protocol(fixture)

    def test_v2_builder_rejects_positive_mass_mislabeled_as_negative_control(self):
        fixture = v2_generator.build_fixture()
        negative = next(row for row in fixture["contexts"]
                        if row["coverage_expectation"] == "negative_control")
        negative.update({
            "board": "3c7d9h7s7h",
            "hero_seat": 0,
            "opponent_seat": 1,
            "range0": "7cAcAhQd:1",
            "range1": "2c2d5c6d:1",
        })
        with self.assertRaisesRegex(ValueError, "negative_control .* has eligible mass"):
            freeze.build_protocol(fixture)

    def test_v2_builder_rejects_duplicate_context_id(self):
        fixture = v2_generator.build_fixture()
        fixture["contexts"][1]["context_id"] = fixture["contexts"][0]["context_id"]
        with self.assertRaisesRegex(ValueError, "duplicate context id"):
            freeze.build_protocol(fixture)

    def test_v2_requires_two_positive_and_two_negative_per_partition(self):
        fixture = v2_generator.build_fixture()
        positive = next(row for row in fixture["contexts"]
                        if row["split"] == "development"
                        and row["coverage_expectation"] == "positive")
        negative = next(row for row in fixture["contexts"]
                        if row["split"] == "validation"
                        and row["coverage_expectation"] == "negative_control")
        positive["split"], negative["split"] = negative["split"], positive["split"]
        with self.assertRaisesRegex(ValueError, "two positive contexts"):
            freeze.build_protocol(fixture)

    def test_v2_rejects_board_and_range_leakage_across_partitions(self):
        fixture = v2_generator.build_fixture()
        source = next(row for row in fixture["contexts"]
                      if row["split"] == "development"
                      and row["coverage_expectation"] == "positive")
        target = next(row for row in fixture["contexts"]
                      if row["split"] == "validation"
                      and row["coverage_expectation"] == "positive")
        for field in ("board", "range0", "range1"):
            target[field] = source[field]
        with self.assertRaisesRegex(ValueError, "board suit-isomorphism overlap"):
            freeze.build_protocol(fixture)

    def test_v2_rejects_incompatible_history_scope_seats_and_actions(self):
        for field, value, message in (
            ("action_history_identity", "facing_bet", "action history identity"),
            ("semantic_decision_scope", "turn_root", "semantic decision scope"),
            ("opponent_seat", 0, "opponent_seat"),
            ("eligible_action_mapping", {"check": "fold", "bet": "bet:0.5"},
             "action mapping"),
        ):
            with self.subTest(field=field):
                fixture = v2_generator.build_fixture()
                fixture["contexts"][0][field] = value
                with self.assertRaisesRegex(ValueError, message):
                    freeze.build_protocol(fixture)

    def test_protocol_never_claims_population_or_profitability(self):
        historical = freeze.json.loads(freeze.OUTPUT.read_text(encoding="utf-8"))
        self.assertEqual(historical["acceptance"]["population_profitability_claim"], "unsupported")
        self.assertIn("cannot support a population", historical["acceptance"]["interpretation"])

    def test_historical_overlap_reads_boards_nested_below_contexts(self):
        fixture = ROOT / ("research/strategy_generalization/fixtures/"
                          "river-blocker-ablation-v1.json")
        nested = {freeze.board_key(row["source_campaign"]["board"])
                  for row in json.loads(fixture.read_text(encoding="utf-8"))["contexts"]}
        old_boards, _ = freeze._known_fixture_keys()
        self.assertTrue(nested)
        self.assertLessEqual(nested, old_boards)

    def test_historical_overlap_reads_boards_written_with_separators(self):
        with tempfile.TemporaryDirectory() as directory:
            fixtures = Path(directory) / "research/strategy_generalization/fixtures"
            fixtures.mkdir(parents=True)
            (fixtures / "separated.json").write_text(
                json.dumps({"profiles": [{"board": "3d,Td,Kd,8h,Ks"}]}), encoding="utf-8")
            with mock.patch.object(freeze, "ROOT", Path(directory)):
                old_boards, _ = freeze._known_fixture_keys()
        self.assertEqual(old_boards, {freeze.board_key("3dTdKd8hKs")})


if __name__ == "__main__":
    unittest.main()
