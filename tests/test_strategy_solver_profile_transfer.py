#!/usr/bin/env python3
"""Exercise cross-context transfer on real PLO4 solver-profile rows (#555)."""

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
from cross_context_transfer import (
    REPORT_SCHEMA as TRANSFER_REPORT_SCHEMA,
)
from cross_context_transfer import (
    TransferError,
    canonical_action_mapping_hash,
)
from solver_profile_transfer import (
    REPORT_SCHEMA,
    build_pair_fixture,
    build_source_candidate,
    build_transfer_rows,
    evaluate_solver_profile_transfer,
    main,
    summarize_solver_profile_transfer,
    validate_transfer_plan,
)

PLAN = ROOT / (
    "research/strategy_generalization/fixtures/solver-profile-transfer-v1.json"
)
LANE_A = os.environ.get("PE_PLO4_LANE_A")
CERTIFY = os.environ.get("PE_PLO4_CERTIFY")
STRATEGY_RULES = os.environ.get("PE_STRATEGY_RULES")


def independent_mapping_hash(mapping: dict[str, int]) -> str:
    payload = json.dumps(mapping, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def tiny_node() -> dict:
    return {
        "node": 12,
        "path": "r/check/bet",
        "player": 0,
        "action_count": 2,
        "action_ids": ["fold", "call-all-in"],
        "decision_context_hash": "sha256:" + "a" * 64,
        "rows_csv_sha256": "sha256:" + "b" * 64,
        "row_count": 3,
        "rows": [
            {
                "hand_mask": 1,
                "hand": "AsAhKdKd",
                "made_category": 1,
                "made_predicate_key": "0x0001000000000001",
                "reach_weight": 1.0,
                "action_probabilities": [0.8, 0.2],
                "conditional_action_ev": [-10.0, -15.0],
            },
            {
                "hand_mask": 2,
                "hand": "KsKhQdQd",
                "made_category": 3,
                "made_predicate_key": "0x0001000000000003",
                "reach_weight": 2.0,
                "action_probabilities": [0.3, 0.7],
                "conditional_action_ev": [-10.0, 5.0],
            },
            {
                "hand_mask": 3,
                "hand": "QsQhJdJd",
                "made_category": 4,
                "made_predicate_key": "0x0001000000000004",
                "reach_weight": 1.0,
                "action_probabilities": [0.5, 0.5],
                "conditional_action_ev": [2.0, 2.0],
            },
        ],
    }


class SolverProfileTransferUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.plan = json.loads(PLAN.read_text(encoding="utf-8"))

    def test_plan_is_valid_and_mapping_hash_is_independently_bound(self) -> None:
        parsed = validate_transfer_plan(self.plan)
        self.assertEqual(len(parsed["fixtures"]), 3)
        self.assertEqual({pair["source_fixture"] for pair in parsed["pairs"]},
                         {"v1", "v2"})
        self.assertEqual({pair["target_fixture"] for pair in parsed["pairs"]},
                         {"v1", "v2", "v3"})
        self.assertEqual(len(parsed["pairs"]), 12)
        self.assertEqual(
            {fixture: sum(1 for pair in parsed["pairs"]
                          if pair["target_fixture"] == fixture)
             for fixture in ("v1", "v2", "v3")},
            {"v1": 3, "v2": 5, "v3": 4},
        )
        self.assertEqual(
            sum(1 for pair in parsed["pairs"]
                if pair["source_fixture"] != pair["target_fixture"]),
            4,
        )
        expected_mappings = {
            "v1-profile0-node24-to-profile1-node27": {"0": 0, "1": 2},
            "v1-profile0-node9-to-profile1-node12-seat1": {"0": 0, "1": 2},
            "v1-profile0-node18-to-profile1-node18-raise1-identity":
                {"0": 0, "1": 1, "2": 2},
            "v2-profile0-node12-to-profile1-node30": {"0": 0, "1": 2},
            "v2-profile0-node24-to-profile1-node36-raise05-identity":
                {"0": 0, "1": 1, "2": 2},
            "v2-profile0-node18-to-profile1-node30-all-in-identity":
                {"0": 0, "1": 1, "2": 2},
            "v2-profile0-node33-to-profile2-node39-seat1": {"0": 0, "1": 2},
            "v2-profile0-node27-to-profile2-node15-seat1-identity":
                {"0": 0, "1": 1, "2": 2},
            "v1-profile0-node24-to-v3-profile0-node42-seat0":
                {"0": 0, "1": 1},
            "v1-profile0-node12-to-v3-profile0-node18-seat1":
                {"0": 0, "1": 1, "2": 3},
            "v2-profile1-node30-to-v3-profile1-node12-seat0":
                {"0": 0, "1": 1, "2": 2},
            "v2-profile1-node39-to-v3-profile1-node39-seat1":
                {"0": 0, "1": 1, "2": 2},
        }
        self.assertEqual({pair["pair_id"] for pair in parsed["pairs"]},
                         set(expected_mappings))
        for pair in parsed["pairs"]:
            self.assertEqual(pair["action_mapping"],
                             expected_mappings[pair["pair_id"]])
            self.assertEqual(
                pair["action_mapping_hash"],
                independent_mapping_hash(pair["action_mapping"]),
            )
            self.assertEqual(
                canonical_action_mapping_hash(pair["action_mapping"]),
                independent_mapping_hash(pair["action_mapping"]),
            )

    def test_plan_rejects_mapping_hash_mismatch(self) -> None:
        malformed = copy.deepcopy(self.plan)
        malformed["pairs"][0]["action_mapping_hash"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(TransferError, "action_mapping_hash"):
            validate_transfer_plan(malformed)

    def test_plan_rejects_invalid_shape_and_paths(self) -> None:
        cases = [
            ("schema", "bad", "schema"),
            ("extra", True, "unsupported fields"),
            ("fixtures", [{"fixture_id": "v1", "path": "../escape.json"}],
             "relative path"),
            ("pairs", [], "non-empty list"),
        ]
        for field, value, pattern in cases:
            with self.subTest(field=field):
                malformed = copy.deepcopy(self.plan)
                malformed[field] = value
                with self.assertRaisesRegex(TransferError, pattern):
                    validate_transfer_plan(malformed)

    def test_plan_rejects_duplicate_ids_and_same_profile_pair(self) -> None:
        malformed = copy.deepcopy(self.plan)
        malformed["pairs"][1]["pair_id"] = malformed["pairs"][0]["pair_id"]
        with self.assertRaisesRegex(TransferError, "unique pair_id"):
            validate_transfer_plan(malformed)
        malformed = copy.deepcopy(self.plan)
        malformed["pairs"][0]["target_profile"] = (
            malformed["pairs"][0]["source_profile"])
        with self.assertRaisesRegex(TransferError, "distinct source and target"):
            validate_transfer_plan(malformed)

    def test_plan_rejects_unknown_cross_fixture_reference(self) -> None:
        malformed = copy.deepcopy(self.plan)
        cross_pair = next(
            pair for pair in malformed["pairs"] if "target_fixture" in pair
        )
        cross_pair["target_fixture"] = "v9"
        with self.assertRaisesRegex(TransferError,
                                    "declared source and target fixtures"):
            validate_transfer_plan(malformed)

    def test_plan_rejects_noncanonical_mapping_keys(self) -> None:
        malformed = copy.deepcopy(self.plan)
        malformed["pairs"][0]["action_mapping"] = {"00": 0}
        malformed["pairs"][0]["action_mapping_hash"] = (
            canonical_action_mapping_hash({"00": 0})
        )
        with self.assertRaisesRegex(TransferError, "decimal action IDs"):
            validate_transfer_plan(malformed)

    def test_build_transfer_rows_converts_real_solver_row_contract(self) -> None:
        node = tiny_node()
        rows = build_transfer_rows(node, "a" * 64)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["context_sha256"], "a" * 64)
        self.assertEqual(rows[0]["legal_actions"], [0, 1])
        self.assertEqual(rows[0]["features"], {"made_hand_score": 1})
        self.assertEqual(rows[0]["reach_weight"], 1.0)
        self.assertEqual(rows[0]["source_probabilities"],
                         {"0": 0.8, "1": 0.2})
        self.assertEqual(rows[0]["conditional_action_ev"],
                         {"0": -10.0, "1": -15.0})

    def test_build_transfer_rows_rejects_invalid_rows(self) -> None:
        for mutate, pattern in (
            (lambda node: node["rows"][0].update(
                conditional_action_ev=[None, 1.0]), "conditional EVs"),
            (lambda node: node["rows"][0].update(
                action_probabilities=[0.8, 0.8]), "not normalized"),
            (lambda node: node.update(rows=[]), "no exported rows"),
        ):
            with self.subTest(pattern=pattern):
                node = tiny_node()
                mutate(node)
                with self.assertRaisesRegex(TransferError, pattern):
                    build_transfer_rows(node, "a" * 64)

    def test_build_source_candidate_uses_weighted_made_category_ev(self) -> None:
        candidate = build_source_candidate(tiny_node(), "a" * 64)
        self.assertEqual(candidate["features"], ["made_hand_score"])
        self.assertEqual(candidate["legal_actions"], [0, 1])
        self.assertEqual(candidate["context_sha256"], "a" * 64)
        self.assertEqual(
            [(rule["threshold"], rule["action_scores"])
             for rule in candidate["rules"]],
            [
                (1, {"0": 1, "1": 0}),
                (3, {"0": 0, "1": 1}),
                (4, {"0": 1, "1": 0}),
            ],
        )

    def test_pair_fixture_rejects_bad_mapping_and_actor_context(self) -> None:
        parsed = validate_transfer_plan(self.plan)
        node = tiny_node()
        pair = copy.deepcopy(parsed["pairs"][0])
        pair["source_node"] = node["node"]
        profile = {
            "profile_id": pair["source_profile"],
            "board": "Ks9d4c2hTs",
            "tree_family": "plo4-river-multi-size-raise-v1",
            "nodes": [node],
        }
        target_node = copy.deepcopy(node)
        target_node["node"] = 27
        target_node["decision_context_hash"] = "sha256:" + "c" * 64
        target_node["action_count"] = 3
        target_node["action_ids"] = ["fold", "call", "all-in"]
        for row in target_node["rows"]:
            row["action_probabilities"] = [0.2, 0.5, 0.3]
            row["conditional_action_ev"] = [0.0, 1.0, 2.0]
        pair["target_node"] = target_node["node"]
        target_profile = {
            "profile_id": pair["target_profile"],
            "board": "AhQd8s6c4h",
            "tree_family": "plo4-river-multi-size-raise-v1",
            "nodes": [target_node],
        }
        report = {"profiles": [profile, target_profile]}
        built = build_pair_fixture(parsed, pair, report)
        self.assertEqual(built["transfer"]["action_mapping"],
                         {"0": 0, "1": 2})
        bad_pair = copy.deepcopy(pair)
        bad_pair["action_mapping"] = {"0": 0, "1": 3}
        bad_pair["action_mapping_hash"] = canonical_action_mapping_hash(
            bad_pair["action_mapping"])
        with self.assertRaisesRegex(TransferError, "illegal target action"):
            build_pair_fixture(parsed, bad_pair, report)
        bad_pair = copy.deepcopy(pair)
        bad_pair["action_mapping"] = {"0": 0}
        bad_pair["action_mapping_hash"] = canonical_action_mapping_hash(
            bad_pair["action_mapping"])
        with self.assertRaisesRegex(TransferError, "every source legal action"):
            build_pair_fixture(parsed, bad_pair, report)
        target_node["player"] = 1
        with self.assertRaisesRegex(TransferError, "acting seats"):
            build_pair_fixture(parsed, pair, report)

    def test_summary_rejects_empty_pairs(self) -> None:
        with self.assertRaisesRegex(TransferError, "at least one transfer pair"):
            summarize_solver_profile_transfer([])


@unittest.skipUnless(
    LANE_A and CERTIFY and STRATEGY_RULES and
    Path(LANE_A).is_file() and Path(CERTIFY).is_file() and
    Path(STRATEGY_RULES).is_file(),
    "pe-plo4-lane-a, pe-plo4-certify and pe-strategy-rules paths "
    "are not configured",
)
class SolverProfileTransferIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.plan = json.loads(PLAN.read_text(encoding="utf-8"))
        cls.report = evaluate_solver_profile_transfer(
            cls.plan, PLAN.parent, Path(LANE_A), Path(CERTIFY),
            Path(STRATEGY_RULES),
        )

    def test_real_v1_v2_rows_transfer_with_explicit_mapping(self) -> None:
        report = self.report
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(len(report["solver_profile_exports"]), 3)
        self.assertEqual(
            {entry["fixture_id"] for entry in report["solver_profile_exports"]},
            {"v1", "v2", "v3"},
        )
        self.assertEqual(
            {entry["tree_family"] for entry in report["solver_profile_exports"]},
            {"plo4-river-multi-size-raise-v1",
             "plo4-river-mixed-sizes-v1",
             "plo4-river-two-raise-sizes-v1"},
        )
        exports = {entry["fixture_id"]: entry
                   for entry in report["solver_profile_exports"]}
        self.assertEqual(exports["v1"]["profile_count"], 2)
        self.assertEqual(exports["v2"]["profile_count"], 3)
        self.assertEqual(exports["v2"]["exported_decision_nodes"], 48)
        self.assertEqual(exports["v2"]["exported_row_count"], 192)
        self.assertEqual(exports["v3"]["profile_count"], 2)
        self.assertEqual(exports["v3"]["exported_decision_nodes"], 40)
        self.assertEqual(exports["v3"]["exported_row_count"], 160)
        pairs = {pair["pair_id"]: pair for pair in report["pairs"]}
        expected = {
            "v1-profile0-node24-to-profile1-node27": {
                "source": ("plo4-solver-multi-size-0", 24, 0,
                           ["fold", "call-all-in"]),
                "target": ("plo4-solver-multi-size-1", 27, 0,
                           ["fold", "call", "all-in"]),
                "mapping": {"0": 0, "1": 2},
                "domain": (1.0, 0.0, 1.51489750745493,
                           0.05204768327961281),
                "heldout": (1.0, 4, 7.674840637022828,
                            -4.135452641762393,
                            0.2971583504595478),
                "false_claims": [
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v1-profile0-node9-to-profile1-node12-seat1": {
                "source": ("plo4-solver-multi-size-0", 9, 1,
                           ["fold", "call-all-in"]),
                "target": ("plo4-solver-multi-size-1", 12, 1,
                           ["fold", "call", "all-in"]),
                "mapping": {"0": 0, "1": 2},
                "domain": (1.0, 0.0, 7.141560628962112,
                           0.09161670335797781),
                "heldout": (1.0, 4, 1.4445939270150117,
                            82.7185661598124,
                            0.8950617051946578),
                "false_claims": [
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v1-profile0-node18-to-profile1-node18-raise1-identity": {
                "source": ("plo4-solver-multi-size-0", 18, 0,
                           ["fold", "call", "raise:1"]),
                "target": ("plo4-solver-multi-size-1", 18, 0,
                           ["fold", "call", "raise:1"]),
                "mapping": {"0": 0, "1": 1, "2": 2},
                "domain": (1.0, 0.0, 2.3469262907136503,
                           0.3601154692058809),
                "heldout": (1.0, 4, 5.591003713413171,
                            -4.140880822042289,
                            0.3628017097498804),
                "false_claims": [
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v2-profile0-node12-to-profile1-node30": {
                "source": ("plo4-solver-mixed-sizes-0", 12, 0,
                           ["fold", "call-all-in"]),
                "target": ("plo4-solver-mixed-sizes-1", 30, 0,
                           ["fold", "call", "all-in"]),
                "mapping": {"0": 0, "1": 2},
                "domain": (1.0, 0.0, 0.27464756336445856,
                           0.003493297194156743),
                "heldout": (0.791006145343142, 1, 19.94028982527705,
                            -18.824236848586857,
                            0.9549659967759386),
                "false_claims": [
                    "coverage",
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v2-profile0-node24-to-profile1-node36-raise05-identity": {
                "source": ("plo4-solver-mixed-sizes-0", 24, 0,
                           ["fold", "call", "raise:0.5"]),
                "target": ("plo4-solver-mixed-sizes-1", 36, 0,
                           ["fold", "call", "raise:0.5"]),
                "mapping": {"0": 0, "1": 1, "2": 2},
                "domain": (1.0, 0.0573322410797208,
                           1.916999719237222,
                           0.4112085541875214),
                "heldout": (0.37634062971029414, 1,
                            61.69325458378607,
                            -58.66139388481905,
                            0.9523155885304543),
                "false_claims": [
                    "coverage",
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v2-profile0-node18-to-profile1-node30-all-in-identity": {
                "source": ("plo4-solver-mixed-sizes-0", 18, 0,
                           ["fold", "call", "all-in"]),
                "target": ("plo4-solver-mixed-sizes-1", 30, 0,
                           ["fold", "call", "all-in"]),
                "mapping": {"0": 0, "1": 1, "2": 2},
                "domain": (1.0, 0.0422604707576564,
                           4.638262275285839,
                           0.32200402419175334),
                "heldout": (0.791006145343142, 1,
                            19.94028982527705,
                            -18.824236848586857,
                            0.9549659967759386),
                "false_claims": [
                    "coverage",
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v2-profile0-node33-to-profile2-node39-seat1": {
                "source": ("plo4-solver-mixed-sizes-0", 33, 1,
                           ["fold", "call-all-in"]),
                "target": ("plo4-solver-mixed-sizes-2", 39, 1,
                           ["fold", "call", "all-in"]),
                "mapping": {"0": 0, "1": 2},
                "domain": (1.0, 0.5299794438033688,
                           28.726025327301112,
                           0.9611480503039017),
                "heldout": (1.0, 4, 124.34421581969269,
                            -61.67654180701045,
                            0.614838058182164),
                "false_claims": [
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v2-profile0-node27-to-profile2-node15-seat1-identity": {
                "source": ("plo4-solver-mixed-sizes-0", 27, 1,
                           ["fold", "call", "raise:0.5"]),
                "target": ("plo4-solver-mixed-sizes-2", 15, 1,
                           ["fold", "call", "raise:0.5"]),
                "mapping": {"0": 0, "1": 1, "2": 2},
                "domain": (1.0, 13.904183921628801,
                           25.20356772392908,
                           0.9155249853776999),
                "heldout": (1.0, 4, 48.04246483622595,
                            -22.712470146581527,
                            0.9567920969926117),
                "false_claims": [
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v1-profile0-node24-to-v3-profile0-node42-seat0": {
                "source": ("plo4-solver-multi-size-0", 24, 0,
                           ["fold", "call-all-in"]),
                "target": ("plo4-solver-two-raise-0", 42, 0,
                           ["fold", "call-all-in"]),
                "mapping": {"0": 0, "1": 1},
                "domain": (1.0, 0.0, 1.51489750745493,
                           0.05204768327961281),
                "heldout": (1.0, 4, 176.7465101976036,
                            -176.53929985557238,
                            0.5868581956364876),
                "false_claims": [
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v1-profile0-node12-to-v3-profile0-node18-seat1": {
                "source": ("plo4-solver-multi-size-0", 12, 1,
                           ["fold", "call", "all-in"]),
                "target": ("plo4-solver-two-raise-0", 18, 1,
                           ["fold", "call", "raise:0.5", "all-in"]),
                "mapping": {"0": 0, "1": 1, "2": 3},
                "domain": (1.0, 0.0, 10.082275570221803,
                           0.3585326871507004),
                "heldout": (1.0, 4, 29.980365998226,
                            -14.006206290325801,
                            0.11136034036063339),
                "false_claims": [
                    "mean_local_regret_when_covered",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v2-profile1-node30-to-v3-profile1-node12-seat0": {
                "source": ("plo4-solver-mixed-sizes-1", 30, 0,
                           ["fold", "call", "all-in"]),
                "target": ("plo4-solver-two-raise-1", 12, 0,
                           ["fold", "call", "all-in"]),
                "mapping": {"0": 0, "1": 1, "2": 2},
                "domain": (1.0, 0.0, 3.3659462814729966,
                           0.09391501684096772),
                "heldout": (0.526028623777641, 3, 0.0,
                            12.71307757288703,
                            0.15578514076729072),
                "false_claims": [
                    "coverage",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
            "v2-profile1-node39-to-v3-profile1-node39-seat1": {
                "source": ("plo4-solver-mixed-sizes-1", 39, 1,
                           ["fold", "call", "all-in"]),
                "target": ("plo4-solver-two-raise-1", 39, 1,
                           ["fold", "call", "all-in"]),
                "mapping": {"0": 0, "1": 1, "2": 2},
                "domain": (1.0, 0.0, 22.958257631221404,
                           0.21722652607005768),
                "heldout": (0.15838859617985618, 2, 0.0,
                            186.5958810428851,
                            0.908430964445681),
                "false_claims": [
                    "coverage",
                    "mean_total_variation_vs_source_when_covered",
                    "signed_ev_delta_vs_source_when_covered",
                ],
            },
        }
        self.assertEqual(set(pairs), set(expected))
        for pair_id, values in expected.items():
            with self.subTest(pair_id=pair_id):
                pair = pairs[pair_id]
                self.assertEqual(pair["action_mapping"], values["mapping"])
                self.assertEqual(
                    pair["action_mapping_hash"],
                    independent_mapping_hash(values["mapping"]),
                )
                source = pair["source"]
                target = pair["target"]
                self.assertEqual(
                    (source["profile_id"], source["node"],
                     source["player"], source["action_ids"]),
                    values["source"],
                )
                self.assertEqual(
                    (target["profile_id"], target["node"],
                     target["player"], target["action_ids"]),
                    values["target"],
                )
                self.assertEqual(source["player"], target["player"])
                self.assertEqual(source["row_count"], 4)
                self.assertEqual(target["row_count"], 4)
                expected_fractions = {
                    "v1": ([0.5, 1.0], [1.0]),
                    "v2": ([0.25, 0.75], [0.5]),
                    "v3": ([0.5, 1.0], [0.5, 1.0]),
                }
                source_bets, source_raises = expected_fractions[
                    pair["source_fixture_id"]
                ]
                target_bets, target_raises = expected_fractions[
                    pair["target_fixture_id"]
                ]
                self.assertEqual(source["fixture_id"],
                                 pair["source_fixture_id"])
                self.assertEqual(target["fixture_id"],
                                 pair["target_fixture_id"])
                self.assertEqual(source["tree_bet_fractions"], source_bets)
                self.assertEqual(source["tree_raise_fractions"], source_raises)
                self.assertEqual(target["tree_bet_fractions"], target_bets)
                self.assertEqual(target["tree_raise_fractions"], target_raises)
                self.assertNotEqual(source["decision_context_hash"],
                                    target["decision_context_hash"])
                self.assertTrue(source["rows_csv_sha256"].startswith(
                    "sha256:"))
                self.assertTrue(target["rows_csv_sha256"].startswith(
                    "sha256:"))
                transfer = pair["transfer_report"]
                self.assertEqual(transfer["schema"], TRANSFER_REPORT_SCHEMA)
                self.assertEqual(transfer["action_mapping"], values["mapping"])
                expected_changed = ["board_family", "range_family"]
                if pair["source_fixture_id"] != pair["target_fixture_id"]:
                    expected_changed = [
                        "board_family", "range_family", "tree_family"
                    ]
                self.assertEqual(
                    transfer["contexts"]["changed_families"],
                    expected_changed,
                )
                domain = transfer["in_domain"]
                self.assertAlmostEqual(domain["coverage"],
                                       values["domain"][0], places=12)
                self.assertAlmostEqual(
                    domain["mean_local_regret_when_covered"],
                    values["domain"][1], places=12)
                self.assertAlmostEqual(
                    domain["signed_ev_delta_vs_source_when_covered"],
                    values["domain"][2], places=12)
                self.assertAlmostEqual(
                    domain["mean_total_variation_vs_source_when_covered"],
                    values["domain"][3], places=12)
                self.assertTrue(domain["claims_verified"])
                heldout = transfer["held_out_context"]
                self.assertAlmostEqual(heldout["coverage"],
                                       values["heldout"][0], places=12)
                self.assertEqual(heldout["covered_rows"],
                                 values["heldout"][1])
                self.assertAlmostEqual(
                    heldout["mean_local_regret_when_covered"],
                    values["heldout"][2], places=12)
                self.assertAlmostEqual(
                    heldout["signed_ev_delta_vs_source_when_covered"],
                    values["heldout"][3], places=12)
                self.assertAlmostEqual(
                    heldout["mean_total_variation_vs_source_when_covered"],
                    values["heldout"][4], places=12)
                self.assertAlmostEqual(
                    heldout["mean_transfer_loss_vs_target_baseline_when_covered"],
                    -values["heldout"][3], places=12)
                self.assertEqual(heldout["false_claims"],
                                 values["false_claims"])
                self.assertFalse(heldout["claims_verified"])
                self.assertEqual(heldout["independent_best_response"],
                                 "unsupported")
                self.assertEqual(heldout["certificate"], "none")
                self.assertTrue(pair["candidate"]["rules"])
                self.assertTrue(all(
                    rule["feature"] == "made_hand_score"
                    for rule in pair["candidate"]["rules"]
                ))
        summary = report["summary"]
        self.assertEqual(summary["pair_count"], 12)
        self.assertEqual(summary["fixture_count"], 3)
        self.assertEqual(summary["source_fixture_ids"], ["v1", "v2"])
        self.assertEqual(summary["target_fixture_ids"], ["v1", "v2", "v3"])
        self.assertEqual(summary["cross_fixture_pair_count"], 4)
        self.assertEqual(summary["pairs_per_fixture"],
                         {"v1": 3, "v2": 5, "v3": 4})
        self.assertEqual(summary["acting_seats_covered"], [0, 1])
        self.assertEqual(summary["acting_seats_by_fixture"],
                         {"v1": [0, 1], "v2": [0, 1], "v3": [0, 1]})
        self.assertEqual(summary["bet_fractions_covered"],
                         [0.25, 0.5, 0.75, 1.0])
        self.assertEqual(summary["raise_fractions_covered"], [0.5, 1.0])
        self.assertEqual(
            summary["mapping_ids_covered"],
            [
                "v1-call-all-in-to-all-in-v1",
                "v1-fold-call-raise-identity-v1",
                "v2-call-all-in-to-all-in-v1",
                "v2-fold-call-all-in-identity-v1",
                "v2-fold-call-raise-identity-v1",
                "v3-call-all-in-identity-v1",
                "v3-fold-call-all-in-identity-v1",
                "v3-fold-call-all-in-to-raise05-all-in-v1",
            ],
        )
        self.assertEqual(summary["source_row_count"], 48)
        self.assertEqual(summary["target_row_count"], 48)
        self.assertEqual(summary["pairs_with_held_out_false_claims"], 12)
        self.assertEqual(
            summary["pairs_where_heldout_regret_exceeds_in_domain"], 10)
        self.assertEqual(summary["in_domain_coverage_range"], [1.0, 1.0])
        self.assertAlmostEqual(summary["held_out_coverage_range"][0],
                               0.15838859617985618, places=12)
        self.assertEqual(summary["held_out_coverage_range"][1], 1.0)
        self.assertEqual(summary["held_out_local_regret_range"][0], 0.0)
        self.assertAlmostEqual(summary["held_out_local_regret_range"][1],
                               176.7465101976036, places=12)
        self.assertAlmostEqual(summary["held_out_signed_ev_delta_range"][0],
                               -176.53929985557238, places=12)
        self.assertAlmostEqual(summary["held_out_signed_ev_delta_range"][1],
                               186.5958810428851, places=12)

    def test_solver_profile_transfer_is_deterministic_and_cli(self) -> None:
        first = self.report
        second = evaluate_solver_profile_transfer(
            self.plan, PLAN.parent, Path(LANE_A), Path(CERTIFY),
            Path(STRATEGY_RULES),
        )
        self.assertEqual(second, first)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "solver-profile-transfer.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([
                    str(PLAN),
                    "--lane-a", LANE_A,
                    "--certify", CERTIFY,
                    "--strategy-rules", STRATEGY_RULES,
                    "--output", str(output),
                ])
            self.assertEqual(status, 0)
            self.assertEqual(
                json.loads(output.read_text(encoding="utf-8")), first
            )
            self.assertEqual(json.loads(stdout.getvalue()), first)


if __name__ == "__main__":
    unittest.main()
