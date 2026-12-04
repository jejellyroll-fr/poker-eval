"""Regression tests for the frozen #459 scenario manifest."""

from __future__ import annotations

import json
import unittest

import preflop_transfer_scenarios


class PreflopTransferScenarioTests(unittest.TestCase):
    def test_manifest_accepts_explicit_many_to_one_action_mapping(self) -> None:
        document = json.loads(
            preflop_transfer_scenarios.DEFAULT_MANIFEST.read_text(encoding="utf-8")
        )
        scenario = next(
            row for row in document["scenarios"]
            if row["id"] == "holdem_btn_1_limper"
        )

        self.assertEqual(
            scenario["source_to_target_action"]["raise_to:3bb"], "raise_to:4bb"
        )
        self.assertEqual(
            scenario["source_to_target_action"]["raise_to:3.5bb"], "raise_to:4bb"
        )
        result = preflop_transfer_scenarios.validate_manifest(
            preflop_transfer_scenarios.DEFAULT_MANIFEST
        )
        self.assertEqual(result["status"], "valid")
        self.assertEqual(result["scenario_count"], 6)


if __name__ == "__main__":
    unittest.main()
