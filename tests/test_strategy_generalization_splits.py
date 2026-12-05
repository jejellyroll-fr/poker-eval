#!/usr/bin/env python3
"""Exercise deterministic split manifests and leakage rejection for #555."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from splits import CampaignError, SCHEMA, load_campaign, split_campaign  # noqa: E402
from candidate_replay import (  # noqa: E402
    CANDIDATE_SCHEMA, CandidateError, UnsupportedTransferError,
    evaluate_candidate, evaluate_deterministic_baselines,
)


class StrategyGeneralizationSplitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.campaign = {
            "schema": SCHEMA,
            "campaign_id": "bounded-plo4-fixture-v1",
            "seed": 19,
            "holdout_fraction": 0.4,
            "cases": [],
        }
        for index in range(8):
            board = "board-iso-a" if index in (0, 1) else f"board-iso-{index}"
            self.campaign["cases"].append({
                "case_id": f"case-{index}",
                "game_context_sha256": f"{index + 1:064x}",
                "rows_sha256": f"{index + 101:064x}",
                "tree_family": f"tree-{index}",
                "board_isomorphism_class": board,
                "range_family": f"range-{index}",
                "trajectory_id": f"trajectory-{index}",
            })

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def load(self, payload: dict) -> tuple[dict, list[dict]]:
        path = self.directory / "campaign.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return load_campaign(path)

    def test_split_is_deterministic_and_has_three_disjoint_partitions(self) -> None:
        metadata, records = self.load(self.campaign)
        first = split_campaign(metadata, records)
        second = split_campaign(metadata, records)
        self.assertEqual(first, second)
        for name in ("train", "validation", "test"):
            self.assertTrue(first[name])
        group_sets = [{row["group_id"] for row in first[name]}
                      for name in ("train", "validation", "test")]
        self.assertFalse(group_sets[0] & group_sets[1])
        self.assertFalse(group_sets[0] & group_sets[2])
        self.assertFalse(group_sets[1] & group_sets[2])
        self.assertEqual(first["group_overlap"], [])
        self.assertEqual(first["exact_context_overlap"], [])
        self.assertFalse(first["claims"]["model_numerical_claims_trusted"])

    def test_suit_isomorphic_cases_stay_in_the_same_partition(self) -> None:
        metadata, records = self.load(self.campaign)
        report = split_campaign(metadata, records)
        by_id = {row["case_id"]: row for split in ("train", "validation", "test")
                 for row in report[split]}
        self.assertEqual(by_id["case-0"]["split"], by_id["case-1"]["split"])
        self.assertEqual(by_id["case-0"]["group_id"], by_id["case-1"]["group_id"])

    def test_duplicate_case_ids_are_rejected(self) -> None:
        malformed = copy.deepcopy(self.campaign)
        malformed["cases"][1]["case_id"] = malformed["cases"][0]["case_id"]
        with self.assertRaisesRegex(CampaignError, "case_id values must be unique"):
            self.load(malformed)

    def test_exact_context_cannot_map_to_two_board_isomorphism_classes(self) -> None:
        malformed = copy.deepcopy(self.campaign)
        malformed["cases"][1]["game_context_sha256"] = malformed["cases"][0]["game_context_sha256"]
        malformed["cases"][1]["board_isomorphism_class"] = "different-board-class"
        with self.assertRaisesRegex(CampaignError, "different board classes"):
            self.load(malformed)

    def test_same_context_across_trajectories_stays_in_one_group(self) -> None:
        metadata, records = self.load(self.campaign)
        records[1]["game_context_sha256"] = records[0]["game_context_sha256"]
        records[1]["board_isomorphism_class"] = records[0]["board_isomorphism_class"]
        report = split_campaign(metadata, records)
        by_id = {row["case_id"]: row for split in ("train", "validation", "test")
                 for row in report[split]}
        self.assertEqual(by_id["case-0"]["group_id"], by_id["case-1"]["group_id"])

    def test_duplicate_export_hashes_stay_in_one_group(self) -> None:
        metadata, records = self.load(self.campaign)
        records[1]["rows_sha256"] = records[0]["rows_sha256"]
        report = split_campaign(metadata, records)
        by_id = {row["case_id"]: row for split in ("train", "validation", "test")
                 for row in report[split]}
        self.assertEqual(by_id["case-0"]["group_id"], by_id["case-1"]["group_id"])

    def test_final_split_requires_three_independent_semantic_groups(self) -> None:
        metadata, records = self.load(self.campaign)
        for record in records[1:]:
            record.update({field: records[0][field] for field in
                           ("tree_family", "board_isomorphism_class", "range_family", "trajectory_id")})
        with self.assertRaisesRegex(CampaignError, "at least three distinct groups"):
            split_campaign(metadata, records)

    def test_boolean_seed_is_not_an_integer_seed(self) -> None:
        malformed = copy.deepcopy(self.campaign)
        malformed["seed"] = True
        with self.assertRaisesRegex(CampaignError, "unsigned 64-bit integer"):
            self.load(malformed)


class StrategyCandidateReplayTests(unittest.TestCase):
    context = "a" * 64

    def candidate(self) -> dict:
        return {
            "schema": CANDIDATE_SCHEMA,
            "name": "mock-replay",
            "context_sha256": self.context,
            "features": ["made_hand_score"],
            "legal_actions": [0, 1],
            "rules": [{
                "feature": "made_hand_score",
                "operator": "ge",
                "threshold": 5,
                "action_scores": {"0": 1, "1": 0},
            }],
            "claims": {
                "nash_conv": -1000.0,
                "coverage": 0.1,
                "mean_local_regret_when_covered": -1000.0,
            },
        }

    def rows(self) -> list[dict]:
        return [
            {
                "context_sha256": self.context,
                "legal_actions": [0, 1],
                "features": {"made_hand_score": 5},
                "reach_weight": 1.0,
                "source_probabilities": {"0": 0.0, "1": 1.0},
                "conditional_action_ev": {"0": 2.0, "1": 0.0},
            },
            {
                "context_sha256": self.context,
                "legal_actions": [0, 1],
                "features": {"made_hand_score": 3},
                "reach_weight": 1.0,
                "source_probabilities": {"0": 0.5, "1": 0.5},
                "conditional_action_ev": {"0": 2.0, "1": 0.0},
            },
        ]

    def evaluate(self, candidate: dict | None = None, rows: list[dict] | None = None) -> dict:
        return evaluate_candidate(
            candidate or self.candidate(), rows or self.rows(),
            expected_context_sha256=self.context,
            allowed_features={"made_hand_score"}, legal_actions={0, 1})

    def test_numeric_claims_are_hashed_but_never_used_as_results(self) -> None:
        report = self.evaluate()
        self.assertEqual(report["certificate"], "none")
        self.assertFalse(report["numerical_claims_trusted"])
        self.assertEqual(report["independent_best_response"], "unsupported")
        self.assertEqual(report["false_claims"], ["coverage", "mean_local_regret_when_covered"])
        self.assertEqual(report["unsupported_claims"], ["nash_conv"])
        self.assertFalse(report["claims_verified"])
        self.assertEqual(report["coverage"], 0.5)
        self.assertEqual(report["mean_local_regret_when_covered"], 0.0)
        self.assertEqual(report["signed_ev_delta_vs_source_when_covered"], 2.0)
        self.assertNotEqual(report["source_claims_sha256"], "-1000")

    def test_fabricated_features_are_rejected(self) -> None:
        candidate = self.candidate()
        candidate["features"] = ["secret_card_rank"]
        candidate["rules"][0]["feature"] = "secret_card_rank"
        with self.assertRaisesRegex(CandidateError, "outside the allowlist"):
            self.evaluate(candidate)

    def test_incompatible_context_transfer_is_rejected(self) -> None:
        candidate = self.candidate()
        candidate["context_sha256"] = "b" * 64
        with self.assertRaises(UnsupportedTransferError):
            self.evaluate(candidate)

    def test_illegal_actions_are_rejected(self) -> None:
        candidate = self.candidate()
        candidate["rules"][0]["action_scores"]["2"] = 1
        with self.assertRaisesRegex(CandidateError, "illegal action"):
            self.evaluate(candidate)

    def test_overlapping_contradictory_rules_are_rejected(self) -> None:
        candidate = self.candidate()
        candidate["rules"].append({
            "feature": "made_hand_score", "operator": "ge", "threshold": 4,
            "action_scores": {"0": 0, "1": 1},
        })
        with self.assertRaisesRegex(CandidateError, "contradictory action scores"):
            self.evaluate(candidate)

    def test_heldout_context_must_match_exactly(self) -> None:
        rows = self.rows()
        rows[1]["context_sha256"] = "b" * 64
        with self.assertRaises(UnsupportedTransferError):
            self.evaluate(rows=rows)

    def test_two_deterministic_baselines_recompute_heldout_metrics(self) -> None:
        report = evaluate_deterministic_baselines(
            self.rows(), expected_context_sha256=self.context, legal_actions={0, 1})
        self.assertEqual(set(report["baselines"]),
                         {"uniform_legal_action", "lowest_action_id"})
        self.assertEqual(report["baselines"]["uniform_legal_action"]["mean_local_regret"], 1.0)
        self.assertEqual(report["baselines"]["lowest_action_id"]["mean_local_regret"], 0.0)
        self.assertEqual(report["independent_best_response"], "unsupported")


if __name__ == "__main__":
    unittest.main()
