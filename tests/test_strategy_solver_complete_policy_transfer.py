#!/usr/bin/env python3
"""Exercise complete transferred PLO4 policy certification (#555)."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from solver_complete_policy_transfer import (
    REPORT_SCHEMA,
    build_category_action_map,
    evaluate_complete_policy_transfer,
    main,
    summarize_complete_policy_transfer,
    validate_complete_transfer_plan,
)
from solver_profiles import SolverProfileError

PLAN = ROOT / (
    "research/strategy_generalization/fixtures/"
    "solver-complete-policy-transfer-v1.json"
)
LANE_A = os.environ.get("PE_PLO4_LANE_A")
CERTIFY = os.environ.get("PE_PLO4_CERTIFY")


def independent_mapping_hash(mapping: dict[str, int]) -> str:
    payload = json.dumps(mapping, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def tiny_source_node() -> dict:
    return {
        "node": 0,
        "player": 1,
        "action_count": 3,
        "action_ids": ["check", "bet:0.5", "bet:1"],
        "rows": [
            {
                "made_category": 1,
                "reach_weight": 1.0,
                "conditional_action_ev": [2.0, 1.0, 0.0],
            },
            {
                "made_category": 3,
                "reach_weight": 2.0,
                "conditional_action_ev": [0.0, 4.0, 4.0],
            },
            {
                "made_category": 4,
                "reach_weight": 0.5,
                "conditional_action_ev": [3.0, 3.0, 1.0],
            },
        ],
    }


class CompletePolicyTransferUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.plan = json.loads(PLAN.read_text(encoding="utf-8"))

    def test_plan_is_valid_with_explicit_hash_bound_mappings(self) -> None:
        parsed = validate_complete_transfer_plan(self.plan)
        self.assertEqual(len(parsed["experiments"]), 2)
        expected = {
            "v1-profile0-to-v3-profile0": (
                "solver-plo4-profiles-v1.json",
                "plo4-solver-multi-size-0",
            ),
            "v2-profile1-to-v3-profile1": (
                "solver-plo4-profile-rows-v2.json",
                "plo4-solver-mixed-sizes-1",
            ),
        }
        self.assertEqual(parsed["allowed_features"], ["made_hand_score"])
        for experiment in parsed["experiments"]:
            experiment_id = experiment["experiment_id"]
            self.assertIn(experiment_id, expected)
            source_fixture, source_profile = expected[experiment_id]
            self.assertEqual(experiment["source_fixture"], source_fixture)
            self.assertEqual(experiment["source_profile"], source_profile)
            self.assertEqual(experiment["target_fixture"],
                             "solver-plo4-profile-rows-v3.json")
            self.assertEqual(len(experiment["node_type_mappings"]), 5)
            self.assertEqual(len({
                mapping["mapping_id"]
                for mapping in experiment["node_type_mappings"]
            }), 5)
            self.assertEqual(len({
                tuple(mapping["target_action_ids"])
                for mapping in experiment["node_type_mappings"]
            }), 5)
            for mapping in experiment["node_type_mappings"]:
                self.assertEqual(
                    mapping["action_mapping_hash"],
                    independent_mapping_hash(mapping["action_mapping"]),
                )
                self.assertEqual(set(mapping["source_node_by_seat"]),
                                 {"0", "1"})

    def test_plan_rejects_bad_mapping_and_unknown_fields(self) -> None:
        malformed = copy.deepcopy(self.plan)
        malformed["experiments"][0]["node_type_mappings"][0][
            "action_mapping_hash"
        ] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(SolverProfileError, "action_mapping_hash"):
            validate_complete_transfer_plan(malformed)
        malformed = copy.deepcopy(self.plan)
        malformed["experiments"][0]["node_type_mappings"][0][
            "source_node_by_seat"
        ] = {"0": 1}
        with self.assertRaisesRegex(SolverProfileError, "seats 0 and 1"):
            validate_complete_transfer_plan(malformed)
        malformed = copy.deepcopy(self.plan)
        malformed["experiments"][0]["node_type_mappings"][1][
            "target_action_ids"
        ] = malformed["experiments"][0]["node_type_mappings"][0][
            "target_action_ids"
        ]
        with self.assertRaisesRegex(SolverProfileError,
                                    "repeats a target action signature"):
            validate_complete_transfer_plan(malformed)
        malformed = copy.deepcopy(self.plan)
        malformed["experiments"][0]["extra"] = True
        with self.assertRaisesRegex(SolverProfileError, "unsupported fields"):
            validate_complete_transfer_plan(malformed)

    def test_plan_rejects_duplicate_experiment_and_same_profile(self) -> None:
        malformed = copy.deepcopy(self.plan)
        malformed["experiments"][1]["experiment_id"] = (
            malformed["experiments"][0]["experiment_id"]
        )
        with self.assertRaisesRegex(SolverProfileError,
                                    "experiment_id values must be unique"):
            validate_complete_transfer_plan(malformed)
        malformed = copy.deepcopy(self.plan)
        malformed["experiments"][0]["source_fixture"] = (
            malformed["experiments"][0]["target_fixture"]
        )
        malformed["experiments"][0]["source_profile"] = (
            malformed["experiments"][0]["target_profile"]
        )
        with self.assertRaisesRegex(SolverProfileError,
                                    "distinct source and target profiles"):
            validate_complete_transfer_plan(malformed)

    def test_category_action_map_uses_weighted_ev_and_lowest_tie(self) -> None:
        mapping = build_category_action_map(tiny_source_node())
        self.assertEqual(mapping, {1: 0, 3: 1, 4: 0})
        with self.assertRaisesRegex(SolverProfileError, "no rows"):
            build_category_action_map({**tiny_source_node(), "rows": []})

    def test_summary_rejects_empty_or_summarizes_unsupported_only(self) -> None:
        with self.assertRaisesRegex(SolverProfileError, "at least one"):
            summarize_complete_policy_transfer([])
        unsupported = {
            "status": "unsupported",
            "experiment_id": "e0",
            "unsupported_reason": "uncovered_target_made_categories",
            "uncovered_categories": [5, 7],
            "uncovered_rows": 3,
            "source_profile": {"fixture": "s", "profile_id": "s0"},
            "target_profile": {"fixture": "t", "profile_id": "t0"},
        }
        summary = summarize_complete_policy_transfer([unsupported])
        self.assertEqual(summary["supported_count"], 0)
        self.assertEqual(summary["unsupported_count"], 1)
        self.assertIsNone(summary["transferred_nash_conv_chips"])
        self.assertFalse(summary["all_experiment_rows_covered"])
        self.assertFalse(summary["all_supported_rows_covered"])
        self.assertEqual(summary["unsupported_experiments"][0]["reason"],
                         "uncovered_target_made_categories")


@unittest.skipUnless(
    LANE_A and CERTIFY and
    Path(LANE_A).is_file() and Path(CERTIFY).is_file(),
    "pe-plo4-lane-a and pe-plo4-certify paths are not configured",
)
class CompletePolicyTransferIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.plan = json.loads(PLAN.read_text(encoding="utf-8"))
        cls.report = evaluate_complete_policy_transfer(
            cls.plan, PLAN.parent, Path(LANE_A), Path(CERTIFY),
        )

    def test_v3_profile0_complete_transfer_is_certified_and_worse(self) -> None:
        self.assertEqual(self.report["schema"], REPORT_SCHEMA)
        experiments = {
            item["experiment_id"]: item
            for item in self.report["experiments"]
        }
        self.assertEqual(set(experiments),
                         {"v1-profile0-to-v3-profile0",
                          "v2-profile1-to-v3-profile1"})
        supported = experiments["v1-profile0-to-v3-profile0"]
        self.assertEqual(supported["status"], "supported")
        self.assertIsNone(supported["unsupported_reason"])
        self.assertEqual(supported["uncovered_categories"], [])
        self.assertEqual(supported["uncovered_rows"], 0)
        self.assertEqual(supported["source_profile"]["profile_id"],
                         "plo4-solver-multi-size-0")
        self.assertEqual(supported["source_profile"]["fixture"],
                         "solver-plo4-profiles-v1.json")
        target = supported["target_profile"]
        self.assertEqual(target["profile_id"],
                         "plo4-solver-two-raise-0")
        self.assertEqual(target["fixture"],
                         "solver-plo4-profile-rows-v3.json")
        self.assertEqual(target["board"], "Ah9d7s5c2h")
        self.assertEqual(target["tree_family"],
                         "plo4-river-two-raise-sizes-v1")
        self.assertAlmostEqual(target["certificate"]["nashconv_chips"],
                               1.790377442865366, places=9)
        transferred = supported["transferred_profile"]
        certificate = transferred["certificate"]
        self.assertEqual(certificate["verdict"], "certified")
        self.assertTrue(certificate["converged"])
        self.assertEqual(certificate["tree_hash"], target["tree_hash"])
        self.assertNotEqual(transferred["strategy_hash"],
                            target["strategy_hash"])
        self.assertEqual(transferred["averaging"], "declared")
        self.assertAlmostEqual(certificate["nashconv_chips"],
                               33.30909090909091, places=9)
        self.assertAlmostEqual(certificate["exploitability_chips"],
                               16.654545454545456, places=9)
        self.assertAlmostEqual(certificate["br_gap_chips"][0],
                               9.309090909090909, places=9)
        self.assertAlmostEqual(certificate["br_gap_chips"][1],
                               24.0, places=9)
        self.assertEqual(transferred["changed_combo_columns"], 80)
        self.assertEqual(transferred["total_combo_columns"], 80)
        self.assertFalse(transferred["source_policy_equal"])
        delta = supported["paired_delta_transferred_minus_source"]
        self.assertAlmostEqual(delta["nash_conv_chips"],
                               31.518713466225545, places=9)
        self.assertAlmostEqual(delta["exploitability_chips"],
                               15.759356733112773, places=9)
        self.assertAlmostEqual(delta["br_gap_chips"][0],
                               9.118733734284763, places=9)
        self.assertAlmostEqual(delta["br_gap_chips"][1],
                               22.39997973194078, places=9)
        self.assertEqual(delta["direction"], "worse")
        self.assertEqual(len(supported["nodes"]), 20)
        self.assertTrue(all(node["uncovered_rows"] == 0
                            for node in supported["nodes"]))
        self.assertTrue(all(
            node["action_mapping_hash"] ==
            independent_mapping_hash(node["action_mapping"])
            for node in supported["nodes"]
        ))

    def test_v3_profile1_complete_transfer_is_unsupported(self) -> None:
        unsupported = next(
            item for item in self.report["experiments"]
            if item["experiment_id"] == "v2-profile1-to-v3-profile1"
        )
        self.assertEqual(unsupported["status"], "unsupported")
        self.assertEqual(unsupported["unsupported_reason"],
                         "uncovered_target_made_categories")
        self.assertEqual(unsupported["uncovered_categories"], [5, 7])
        self.assertEqual(unsupported["uncovered_rows"], 30)
        self.assertIsNone(unsupported["transferred_profile"])
        self.assertIsNone(unsupported["paired_delta_transferred_minus_source"])
        self.assertEqual(unsupported["changed_combo_columns"], 0)
        self.assertEqual(unsupported["total_combo_columns"], 80)
        self.assertEqual(unsupported["source_profile"]["profile_id"],
                         "plo4-solver-mixed-sizes-1")
        self.assertEqual(unsupported["target_profile"]["profile_id"],
                         "plo4-solver-two-raise-1")
        self.assertEqual(unsupported["target_profile"]["board"],
                         "KdKsTd8h3d")
        self.assertEqual(unsupported["target_profile"]["tree_family"],
                         "plo4-river-two-raise-sizes-v1")
        self.assertAlmostEqual(
            unsupported["target_profile"]["certificate"]["nashconv_chips"],
            11.978816418136029, places=9,
        )
        self.assertEqual(len(unsupported["nodes"]), 20)
        self.assertTrue(any(
            node["uncovered_categories"] for node in unsupported["nodes"]
        ))
        summary = self.report["summary"]
        self.assertEqual(summary["experiment_count"], 2)
        self.assertEqual(summary["supported_count"], 1)
        self.assertEqual(summary["unsupported_count"], 1)
        self.assertEqual(summary["certified_transferred_profile_count"], 1)
        self.assertEqual(summary["source_fixture_count"], 2)
        self.assertEqual(summary["target_fixture_count"], 1)
        self.assertEqual(summary["target_profile_ids"],
                         ["plo4-solver-two-raise-0",
                          "plo4-solver-two-raise-1"])
        self.assertFalse(summary["all_experiment_rows_covered"])
        self.assertTrue(summary["all_supported_rows_covered"])
        self.assertEqual(summary["profiles_where_transferred_is_worse"], 1)
        self.assertEqual(summary["profiles_where_transferred_is_better"], 0)
        self.assertEqual(summary["profiles_where_transferred_is_tied"], 0)
        self.assertEqual(summary["changed_combo_columns"], 80)
        self.assertEqual(summary["total_combo_columns"], 80)
        self.assertAlmostEqual(
            summary["transferred_nash_conv_chips"]["mean"],
            33.30909090909091, places=9,
        )
        self.assertAlmostEqual(
            summary["target_source_nash_conv_chips"]["mean"],
            1.790377442865366, places=9,
        )
        self.assertAlmostEqual(
            summary[
                "paired_delta_transferred_minus_source_nash_conv_chips"
            ]["mean"],
            31.518713466225545, places=9,
        )

    def test_complete_policy_transfer_is_deterministic_and_cli(self) -> None:
        second = evaluate_complete_policy_transfer(
            self.plan, PLAN.parent, Path(LANE_A), Path(CERTIFY),
        )
        self.assertEqual(second, self.report)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "complete-policy-transfer.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([
                    str(PLAN),
                    "--lane-a", LANE_A,
                    "--certify", CERTIFY,
                    "--output", str(output),
                ])
            self.assertEqual(status, 0)
            self.assertEqual(
                json.loads(output.read_text(encoding="utf-8")),
                self.report,
            )
            self.assertEqual(json.loads(stdout.getvalue()), self.report)


if __name__ == "__main__":
    unittest.main()
