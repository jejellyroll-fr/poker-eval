#!/usr/bin/env python3
"""Exercise exact certification of complete fitted PLO4 policies (#555)."""

from __future__ import annotations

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
from solver_policy_certification import (
    REPORT_SCHEMA,
    apply_fitted_policy,
    apply_scorecard_model,
    evaluate_fitted_policy_certification,
    main,
    mixed_rule_probabilities,
    summarize_fitted_policy_certification,
)
from solver_profiles import (
    SolverProfileError,
    canonical_profile_hash,
)

FIXTURE = ROOT / (
    "research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json"
)
FIXTURE_V2 = ROOT / (
    "research/strategy_generalization/fixtures/solver-plo4-profile-rows-v2.json"
)
FIXTURE_V3 = ROOT / (
    "research/strategy_generalization/fixtures/solver-plo4-profile-rows-v3.json"
)
LANE_A = os.environ.get("PE_PLO4_LANE_A")
CERTIFY = os.environ.get("PE_PLO4_CERTIFY")
STRATEGY_RULES = os.environ.get("PE_STRATEGY_RULES")


def scorecard_doc(
    *,
    threshold: int = 0,
    predicates: list[dict] | None = None,
) -> dict:
    return {
        "version": 1,
        "validation_status": "validated",
        "threshold": threshold,
        "predicates": predicates or [],
    }


def tiny_profile() -> dict:
    return {
        "schema": "pe-plo4-frozen-strategy/v1",
        "game": "plo4_river_tree",
        "tree_hash": "sha256:" + "a" * 64,
        "range_hashes": ["sha256:" + "b" * 64, "sha256:" + "c" * 64],
        "board": ["2s", "3d", "4h", "5c", "9c"],
        "combo_width": 2,
        "averaging": "average_policy",
        "quantization": "float64",
        "strategy_hash": "sha256:" + "d" * 64,
        "decisions": [
            {
                "node": 0,
                "path": "r",
                "player": 1,
                "action_ids": ["check", "bet:1"],
                "probabilities": [[0.5, 0.5], [0.5, 0.5]],
            },
            {
                "node": 2,
                "path": "r/check/bet",
                "player": 0,
                "action_ids": ["fold", "call", "raise:1"],
                "probabilities": [
                    [0.2, 0.3],
                    [0.5, 0.4],
                    [0.3, 0.3],
                ],
            },
        ],
    }


class FittedPolicyUnitTests(unittest.TestCase):
    def test_scorecard_applies_points_threshold_actions_and_ties(self) -> None:
        actions = {"low_score": 0, "high_score": 1, "tie": 0}
        model = scorecard_doc(
            threshold=0,
            predicates=[{"key": "0x0001000000000001", "points": 1}],
        )
        self.assertEqual(
            apply_scorecard_model(
                model, actions, "0x0001000000000001", 2
            ),
            [0.0, 1.0],
        )
        self.assertEqual(
            apply_scorecard_model(
                model, actions, "0x0001000000000003", 2
            ),
            [1.0, 0.0],
        )
        negative = scorecard_doc(
            threshold=-1,
            predicates=[{"key": "0x0001000000000001", "points": -1}],
        )
        self.assertEqual(
            apply_scorecard_model(
                negative, actions, "0x0001000000000001", 2
            ),
            [1.0, 0.0],
        )
        self.assertEqual(
            apply_scorecard_model(
                negative, actions, "0x0001000000000004", 2
            ),
            [0.0, 1.0],
        )

    def test_scorecard_rejects_invalid_shape_and_tie_abstention(self) -> None:
        actions = {"low_score": 0, "high_score": 1, "tie": 0}
        model = scorecard_doc()
        with self.assertRaisesRegex(SolverProfileError, "exactly two actions"):
            apply_scorecard_model(model, actions, "0x1", 3)
        with self.assertRaisesRegex(SolverProfileError, "not validated"):
            apply_scorecard_model(
                {"version": 1, "validation_status": "failed",
                 "threshold": 0, "predicates": []},
                actions, "0x1", 2,
            )
        with self.assertRaisesRegex(SolverProfileError, "tie action"):
            apply_scorecard_model(
                model, {"low_score": 0, "high_score": 1, "tie": -1},
                "0x1", 2,
            )
        with self.assertRaisesRegex(SolverProfileError, "low/high"):
            apply_scorecard_model(
                model, {"low_score": 1, "high_score": 1, "tie": 0},
                "0x1", 2,
            )

    def test_mixed_rules_match_qualifying_candidates_in_order(self) -> None:
        candidates = [
            {
                "qualifies": False,
                "predicate_dimensions": 1,
                "predicate_key": "0x0001000000000001",
                "support_weight": 1.0,
                "mean_action_probability": [0.0, 1.0, 0.0],
            },
            {
                "qualifies": True,
                "predicate_dimensions": 1,
                "predicate_key": "0x0001000000000001",
                "support_weight": 1.0,
                "mean_action_probability": [0.8, 0.1, 0.1],
            },
            {
                "qualifies": True,
                "predicate_dimensions": 1,
                "predicate_key": "0x0001000000000001",
                "support_weight": 1.0,
                "mean_action_probability": [0.2, 0.7, 0.1],
            },
            {
                "qualifies": True,
                "predicate_dimensions": 1,
                "predicate_key": "0x0001000000000003",
                "support_weight": 1.0,
                "mean_action_probability": [0.1, 0.2, 0.7],
            },
        ]
        self.assertEqual(
            mixed_rule_probabilities(
                candidates, "0x0001000000000001", 3
            ),
            [0.8, 0.1, 0.1],
        )
        self.assertEqual(
            mixed_rule_probabilities(
                candidates, "0x0001000000000003", 3
            ),
            [0.1, 0.2, 0.7],
        )
        self.assertIsNone(
            mixed_rule_probabilities(
                candidates, "0x0001000000000004", 3
            )
        )

    def test_mixed_rules_reject_unsupported_or_unusable_candidates(self) -> None:
        base = {
            "qualifies": True,
            "predicate_dimensions": 1,
            "predicate_key": "0x0001000000000001",
            "support_weight": 1.0,
            "mean_action_probability": [0.5, 0.5],
        }
        with self.assertRaisesRegex(SolverProfileError,
                                    "unsupported feature dimensions"):
            mixed_rule_probabilities(
                [{**base, "predicate_dimensions": 2}],
                "0x0001000000000001", 2,
            )
        with self.assertRaisesRegex(SolverProfileError, "positive support"):
            mixed_rule_probabilities(
                [{**base, "support_weight": 0.0}],
                "0x0001000000000001", 2,
            )
        with self.assertRaisesRegex(SolverProfileError, "normalized"):
            mixed_rule_probabilities(
                [{**base, "mean_action_probability": [0.8, 0.8]}],
                "0x0001000000000001", 2,
            )

    def test_apply_fitted_policy_replaces_rows_and_hash(self) -> None:
        source = tiny_profile()
        fitted = apply_fitted_policy(
            source,
            {
                0: [[0.0, 1.0], [1.0, 0.0]],
                2: [[1.0, 1.0], [0.0, 0.0], [0.0, 0.0]],
            },
        )
        self.assertEqual(fitted["averaging"], "declared")
        self.assertEqual(fitted["strategy_hash"],
                         canonical_profile_hash(fitted))
        self.assertNotEqual(fitted["strategy_hash"], source["strategy_hash"])
        self.assertEqual(fitted["decisions"][0]["probabilities"],
                         [[0.0, 1.0], [1.0, 0.0]])
        self.assertEqual(source["decisions"][0]["probabilities"],
                         [[0.5, 0.5], [0.5, 0.5]])

    def test_apply_fitted_policy_rejects_missing_or_invalid_matrices(self) -> None:
        source = tiny_profile()
        with self.assertRaisesRegex(SolverProfileError, "lacks decision node"):
            apply_fitted_policy(source, {0: [[1.0, 1.0], [0.0, 0.0]]})
        with self.assertRaisesRegex(SolverProfileError, "action count"):
            apply_fitted_policy(
                source,
                {
                    0: [[1.0, 1.0]],
                    2: [[1.0, 1.0], [0.0, 0.0], [0.0, 0.0]],
                },
            )
        with self.assertRaisesRegex(SolverProfileError, "normalized"):
            apply_fitted_policy(
                source,
                {
                    0: [[0.2, 0.2], [0.2, 0.2]],
                    2: [[1.0, 1.0], [0.0, 0.0], [0.0, 0.0]],
                },
            )

    def test_summary_rejects_empty_profiles(self) -> None:
        with self.assertRaisesRegex(SolverProfileError, "at least one"):
            summarize_fitted_policy_certification([])


@unittest.skipUnless(
    LANE_A and CERTIFY and STRATEGY_RULES and
    Path(LANE_A).is_file() and Path(CERTIFY).is_file() and
    Path(STRATEGY_RULES).is_file(),
    "pe-plo4-lane-a, pe-plo4-certify and pe-strategy-rules paths "
    "are not configured",
)
class FittedPolicyCertificationIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixtures = {
            "v1": json.loads(FIXTURE.read_text(encoding="utf-8")),
            "v2": json.loads(FIXTURE_V2.read_text(encoding="utf-8")),
            "v3": json.loads(FIXTURE_V3.read_text(encoding="utf-8")),
        }
        cls.reports = {
            name: evaluate_fitted_policy_certification(
                fixture, Path(LANE_A), Path(CERTIFY), Path(STRATEGY_RULES)
            )
            for name, fixture in cls.fixtures.items()
        }

    def test_all_fixtures_certify_complete_fitted_policies(self) -> None:
        expected = {
            "v1": {
                "tree_family": "plo4-river-multi-size-raise-v1",
                "profiles": 2,
                "nodes": 24,
                "scorecards": 8,
                "rules": 16,
                "columns": 96,
                "changed": 60,
                "worse": 1,
                "better": 1,
                "nash": {
                    "plo4-solver-multi-size-0": (
                        5.935536083849741, 5.827445302843068,
                        -0.10809078100667335,
                    ),
                    "plo4-solver-multi-size-1": (
                        3.6579170150384224, 27.627236038474976,
                        23.969319023436555,
                    ),
                },
            },
            "v2": {
                "tree_family": "plo4-river-mixed-sizes-v1",
                "profiles": 3,
                "nodes": 48,
                "scorecards": 12,
                "rules": 36,
                "columns": 192,
                "changed": 150,
                "worse": 3,
                "better": 0,
                "nash": {
                    "plo4-solver-mixed-sizes-0": (
                        2.4426515706058787, 4.450748664345103,
                        2.0080970937392246,
                    ),
                    "plo4-solver-mixed-sizes-1": (
                        5.00599120613921, 7.731277356639429,
                        2.725286150500219,
                    ),
                    "plo4-solver-mixed-sizes-2": (
                        2.9429182460906986, 16.104767790953275,
                        13.161849544862577,
                    ),
                },
            },
            "v3": {
                "tree_family": "plo4-river-two-raise-sizes-v1",
                "profiles": 2,
                "nodes": 40,
                "scorecards": 16,
                "rules": 24,
                "columns": 160,
                "changed": 106,
                "worse": 2,
                "better": 0,
                "nash": {
                    "plo4-solver-two-raise-0": (
                        1.790377442865366, 1.8080883924281237,
                        0.01771094956275765,
                    ),
                    "plo4-solver-two-raise-1": (
                        11.978816418136029, 14.220117177994425,
                        2.2413007598583956,
                    ),
                },
            },
        }
        for name, report in self.reports.items():
            with self.subTest(fixture=name):
                spec = expected[name]
                self.assertEqual(report["schema"], REPORT_SCHEMA)
                self.assertEqual(report["tree_family"], spec["tree_family"])
                self.assertTrue(report["distinct_from_legacy_tree_family"])
                summary = report["summary"]
                self.assertEqual(summary["profile_count"], spec["profiles"])
                self.assertEqual(summary["certified_fitted_profile_count"],
                                 spec["profiles"])
                self.assertTrue(summary["all_fit_nodes_complete"])
                self.assertTrue(summary["all_rows_covered"])
                self.assertEqual(
                    summary["decision_node_count"], spec["nodes"]
                )
                self.assertEqual(
                    summary["scorecard_node_count"], spec["scorecards"]
                )
                self.assertEqual(
                    summary["mixed_rule_node_count"], spec["rules"]
                )
                self.assertEqual(
                    summary["changed_combo_columns"], spec["changed"]
                )
                self.assertEqual(
                    summary["total_combo_columns"], spec["columns"]
                )
                self.assertEqual(summary["profiles_where_fitted_is_worse"],
                                 spec["worse"])
                self.assertEqual(summary["profiles_where_fitted_is_better"],
                                 spec["better"])
                self.assertEqual(summary["profiles_where_fitted_is_tied"], 0)
                for profile in report["profiles"]:
                    profile_id = profile["profile_id"]
                    source = profile["source_profile"]
                    fitted = profile["fitted_profile"]
                    self.assertEqual(source["certificate"]["verdict"],
                                     "certified")
                    self.assertEqual(fitted["certificate"]["verdict"],
                                     "certified")
                    self.assertTrue(source["certificate"]["converged"])
                    self.assertTrue(fitted["certificate"]["converged"])
                    self.assertEqual(
                        source["certificate"]["tree_hash"],
                        fitted["certificate"]["tree_hash"],
                    )
                    self.assertNotEqual(source["strategy_hash"],
                                        fitted["strategy_hash"])
                    self.assertEqual(fitted["averaging"], "declared")
                    self.assertEqual(fitted["decision_nodes"],
                                     len(profile["nodes"]))
                    self.assertFalse(fitted["source_policy_equal"])
                    expected_source, expected_fitted, expected_delta = (
                        spec["nash"][profile_id]
                    )
                    self.assertAlmostEqual(
                        source["certificate"]["nashconv_chips"],
                        expected_source, places=9,
                    )
                    self.assertAlmostEqual(
                        fitted["certificate"]["nashconv_chips"],
                        expected_fitted, places=9,
                    )
                    delta = profile["paired_delta_fitted_minus_source"]
                    self.assertAlmostEqual(
                        delta["nash_conv_chips"], expected_delta, places=9
                    )
                    expected_direction = (
                        "better" if expected_delta < 0 else
                        "worse" if expected_delta > 0 else "tied"
                    )
                    self.assertEqual(delta["direction"], expected_direction)
                    self.assertAlmostEqual(
                        delta["exploitability_chips"] * 2.0,
                        delta["nash_conv_chips"], places=7,
                    )
                    self.assertAlmostEqual(
                        sum(delta["br_gap_chips"]),
                        delta["nash_conv_chips"], places=7,
                    )
                    for node in profile["nodes"]:
                        self.assertTrue(node["fit_complete"])
                        self.assertEqual(node["fit_status"], "complete")
                        self.assertEqual(node["uncovered_rows"], 0)
                        self.assertEqual(node["row_count"], 4)
                        if node["action_count"] == 2:
                            self.assertEqual(node["fit_kind"], "scorecard")
                        else:
                            self.assertEqual(
                                node["fit_kind"],
                                "rules_mixed_distribution",
                            )

    def test_v2_fitted_policy_certification_is_deterministic_and_cli(self) -> None:
        first = self.reports["v2"]
        second = evaluate_fitted_policy_certification(
            self.fixtures["v2"], Path(LANE_A), Path(CERTIFY),
            Path(STRATEGY_RULES),
        )
        self.assertEqual(second, first)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "fitted-certification-v2.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([
                    str(FIXTURE_V2),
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


    def test_v3_fitted_policy_certification_is_deterministic_and_cli(self) -> None:
        first = self.reports["v3"]
        second = evaluate_fitted_policy_certification(
            self.fixtures["v3"], Path(LANE_A), Path(CERTIFY),
            Path(STRATEGY_RULES),
        )
        self.assertEqual(second, first)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "fitted-certification-v3.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([
                    str(FIXTURE_V3),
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
