"""Independent reference checks for the synthetic #459 scenario manifest."""

from __future__ import annotations

import copy
import hashlib
import json
import unittest

import preflop_transfer_scenarios as scenarios


def load_manifest() -> dict:
    return json.loads(scenarios.DEFAULT_MANIFEST.read_text(encoding="utf-8"))


def refresh_mapping_hash(case: dict) -> None:
    payload = {
        "variant": case["variant"],
        "source_actions": case["source_actions"],
        "target_actions": case["target_actions"],
        "mapping": case["source_to_target_action"],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    case["mapping_hash"] = "sha256:" + hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()


class PreflopTransferScenarioTests(unittest.TestCase):
    def test_manifest_accepts_explicit_many_to_one_action_mapping(self) -> None:
        document = load_manifest()
        scenario = next(
            row for row in document["scenarios"]
            if row["id"] == "holdem_btn_1_limper"
        )

        mapping = scenario["source_to_target_action"]
        self.assertEqual(mapping["raise_to:3bb"], "raise_to:4bb")
        self.assertEqual(mapping["raise_to:3.5bb"], "raise_to:4bb")
        result = scenarios.validate_manifest(scenarios.DEFAULT_MANIFEST)
        self.assertEqual(result["status"], "valid")
        self.assertEqual(result["scenario_count"], 14)

    def test_position_matrix_matches_hand_computed_reach_and_pot(self) -> None:
        manifest = load_manifest()
        result = scenarios.validate_manifest(scenarios.DEFAULT_MANIFEST)
        self.assertEqual(result["scenario_count"], 14)
        self.assertEqual(result["stack_variant_count"], 42)
        self.assertEqual(result["scope"], "structural_inputs_only")

        expected = {
            "holdem_btn_0_limpers": (0.51, 1.5, 3.5),
            "holdem_btn_1_limper": (0.136, 2.5, 4.0),
            "holdem_btn_2_limpers": (0.016, 3.5, 4.5),
            "holdem_btn_1_limpers_seats_2": (0.128, 2.5, 4.0),
            "holdem_btn_1_limpers_seats_3": (0.128, 2.5, 4.0),
            "holdem_btn_2_limpers_seats_2_3": (0.008, 3.5, 4.5),
            "holdem_btn_2_limpers_seats_2_4": (0.008, 3.5, 4.5),
            "plo4_btn_0_limpers": (0.51, 1.5, 3.5),
            "plo4_btn_1_limper": (0.136, 2.5, 4.5),
            "plo4_btn_2_limpers": (0.016, 3.5, 5.5),
            "plo4_btn_1_limpers_seats_2": (0.128, 2.5, 4.5),
            "plo4_btn_1_limpers_seats_3": (0.128, 2.5, 4.5),
            "plo4_btn_2_limpers_seats_2_3": (0.008, 3.5, 5.5),
            "plo4_btn_2_limpers_seats_2_4": (0.008, 3.5, 5.5),
        }
        for case in manifest["scenarios"]:
            with self.subTest(case=case["id"]):
                reach, pot, mapped_raise = expected[case["id"]]
                self.assertAlmostEqual(case["conditional_reach"], reach)
                self.assertAlmostEqual(case["pot"], pot)
                self.assertAlmostEqual(sum(case["posts"]), pot)
                self.assertEqual(case.get("actor_seat", 5), 5)
                self.assertEqual(case["source_to_target_action"]["call"], "call")
                self.assertEqual(
                    case["source_to_target_action"]["raise_to:3.5bb"],
                    f"raise_to:{mapped_raise:g}bb",
                )

    def test_rejects_reordered_public_history(self) -> None:
        manifest = load_manifest()
        case = copy.deepcopy(manifest["scenarios"][0])
        case["history"][0], case["history"][1] = (
            case["history"][1], case["history"][0]
        )
        with self.assertRaisesRegex(scenarios.ScenarioError, "history seats"):
            scenarios.validate_case(case, manifest["defaults"])

    def test_rejects_pot_that_does_not_match_contributions(self) -> None:
        manifest = load_manifest()
        case = copy.deepcopy(manifest["scenarios"][1])
        case["pot"] += 0.25
        with self.assertRaisesRegex(scenarios.ScenarioError, "pot must equal"):
            scenarios.validate_case(case, manifest["defaults"])

    def test_rejects_action_mapping_to_missing_target_action(self) -> None:
        manifest = load_manifest()
        case = copy.deepcopy(manifest["scenarios"][1])
        case["source_to_target_action"]["raise_to:3.5bb"] = "raise_to:99bb"
        refresh_mapping_hash(case)
        with self.assertRaisesRegex(
            scenarios.ScenarioError, "reference legal target actions"
        ):
            scenarios.validate_case(case, manifest["defaults"])

    def test_rejects_plo_raise_above_exact_pot_limit(self) -> None:
        manifest = load_manifest()
        case = copy.deepcopy(manifest["scenarios"][-1])
        case["target_actions"][-1] = "raise_to:6bb"
        case["source_to_target_action"]["raise_to:3.5bb"] = "raise_to:6bb"
        refresh_mapping_hash(case)
        with self.assertRaisesRegex(
            scenarios.ScenarioError, "PLO pot-limit maximum 5.5bb"
        ):
            scenarios.validate_case(case, manifest["defaults"])


if __name__ == "__main__":
    unittest.main()
