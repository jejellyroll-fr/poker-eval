"""Synthetic contract tests for EV-aware offline concept practice."""

from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from research.strategy_knowledge.domain import (
    EvidenceArtifact,
    Observation,
    build_bundle,
    canonical_sha256,
)
from research.strategy_practice.adapter import create_comparison
from research.strategy_practice.cli import main
from research.strategy_practice.domain import (
    PracticeError,
    assess_delayed_session,
    assess_session,
    build_exercise_set,
    research_protocol,
    score_response,
    verify_plan,
)
from tests.test_strategy_knowledge import _inputs as knowledge_inputs


def _bundle(*, equal_ev: bool = False, alternate_context: bool = False) -> dict:
    data = knowledge_inputs()
    rows = list(data.observations)
    if equal_ev:
        rows[0] = replace(rows[0], action_probabilities=(0.7, 0.3),
                          conditional_action_ev=(5.0, 5.0))
        action_mix = (0.8, 0.2)
        regret = 0.0
    else:
        rows.extend([
            Observation("row-d", 3, 0xF0000, 0.1, (1.0, 0.0), (0.0, 10.0)),
            Observation("row-e", 4, 0xF00000, 0.0, (1.0, 0.0), (None, None)),
        ])
        action_mix = (2.1 / 3.1, 1.0 / 3.1)
        regret = 11.0 / 3.1
    row_projection = {"observations": [
        {"evidence_id": row.evidence_id, "row_index": row.row_index,
         "hand_mask": f"0x{row.hand_mask:016x}", "reach_weight": row.reach_weight,
         "action_probabilities": list(row.action_probabilities),
         "conditional_action_ev": list(row.conditional_action_ev)} for row in rows
    ]}
    row_artifact = EvidenceArtifact(
        "strategy_rows", "strategy_rows", "pe-strategy-rule-rows/v1",
        canonical_sha256(row_projection), row_projection,
    )
    artifacts = tuple(row_artifact if a.artifact_id == "strategy_rows" else a
                      for a in data.artifacts)
    rules = replace(data.rules, source_rows_sha256=row_artifact.sha256)
    if alternate_context:
        context_hash = "sha256:" + "7" * 64
        data = replace(data, context=replace(data.context, decision_context_hash=context_hash),
                       source=replace(data.source, decision_context_hash=context_hash),
                       rules=replace(rules, decision_context_hash=context_hash))
        rules = data.rules
    else:
        data = replace(data, rules=rules)
    if not equal_ev:
        rules = replace(rules, rows_read=5)
        source = replace(data.source, rows_expected=5, rows_read=5, rows_positive_reach=3,
                         rows_zero_reach=2, rows_with_ev=3, reach_weight_sum=3.1,
                         action_weighted_probability=action_mix, reported_mean_regret=regret)
    else:
        source = replace(data.source, action_weighted_probability=action_mix,
                         reported_mean_regret=regret)
    features = {
        "observations": [
            {"evidence_id": "row-b", "hand_mask": "0x0000000000000f00",
             "features": {"blocker": "low", "draw": "none", "board_family": "board-1",
                          "tree_family": "tree-1", "stack_depth": 80 if alternate_context else 50}},
            {"evidence_id": "row-e", "hand_mask": "0x0000000000f00000",
             "features": {"blocker": "high", "draw": "flush_draw", "board_family": "board-1",
                          "tree_family": "tree-1", "stack_depth": 50}},
        ]
    }
    feature_artifact = EvidenceArtifact("hand_features", "hand_features", "hand-features/v1",
                                        canonical_sha256(features), features)
    return build_bundle(replace(data, source=source, rules=rules, observations=tuple(rows),
                                artifacts=artifacts + (feature_artifact,)))


def _assignments(bundle: dict) -> dict[str, dict[str, str]]:
    return {f"{bundle['bundle_sha256']}#{row['evidence_id']}":
            {"family_id": "practice-board-tree-range", "split": "practice"}
            for row in bundle["evidence"]["rows"]}


class StrategyPracticeTests(unittest.TestCase):
    def test_frequency_memory_and_economic_scoring_are_independent(self) -> None:
        bundle = _bundle(equal_ev=True)
        assignments = _assignments(bundle)
        plan = build_exercise_set(
            [bundle], seed=77, session_budget=1,
            quotas={"near_indifference": 1}, family_assignments=assignments,
            heldout_families=["heldout-board-tree-range"], near_indifference_max_gap=0,
        )
        exercise = plan["exercises"][0]
        self.assertEqual(exercise["target_action_probabilities"], [0.7, 0.3])
        assessment = score_response(exercise, {
            "frequency_estimate": [0.7, 0.3], "played_action_counts": [70, 30],
            "selected_action_id": 1,
        })
        self.assertEqual(assessment["frequency_memory"]["brier_loss"], 0)
        self.assertEqual(assessment["mixed_policy_fidelity"]["total_variation"], 0)
        self.assertEqual(assessment["economic_decision"]["local_regret"], 0)

    def test_material_rare_unknown_and_pairs_are_selected_without_duplicates(self) -> None:
        bundle = _bundle()
        hashes = {a["artifact_id"]: a["sha256"] for a in bundle["evidence"]["artifacts"]}
        assignments = _assignments(bundle)
        pair = {
            "category": "blocker_draw_contrast",
            "left": {"bundle_sha256": bundle["bundle_sha256"], "evidence_id": "row-b",
                     "feature_artifact_id": "hand_features",
                     "feature_artifact_sha256": hashes["hand_features"]},
            "right": {"bundle_sha256": bundle["bundle_sha256"], "evidence_id": "row-e",
                      "feature_artifact_id": "hand_features",
                      "feature_artifact_sha256": hashes["hand_features"]},
            "changed_features": ["blocker", "draw"],
            "controlled_fields": ["board_family", "tree_family", "stack_depth"],
        }
        quotas = {
            "high_reach_material_ev_loss": 1, "near_indifference": 1,
            "high_cost_rare_error": 1,
            "blocker_draw_contrast": 1,
        }
        plan = build_exercise_set(
            [bundle], seed=11, session_budget=5, quotas=quotas,
            family_assignments=assignments, heldout_families=["heldout-family"],
            min_material_loss=0.1, rare_reach_fraction=0.1, min_rare_cost=0.5,
            near_indifference_max_gap=2, annotated_pairs=[pair],
        )
        verify_plan(plan, [bundle])
        categories = {exercise["category"] for exercise in plan["exercises"]}
        self.assertEqual(categories, set(quotas))
        identities = [evidence_id for ex in plan["exercises"] for evidence_id in ex["evidence_ids"]]
        self.assertEqual(len(identities), len(set(identities)))
        repeated = build_exercise_set(
            [bundle], seed=11, session_budget=5, quotas=quotas,
            family_assignments=assignments, heldout_families=["heldout-family"],
            min_material_loss=0.1, rare_reach_fraction=0.1, min_rare_cost=0.5,
            near_indifference_max_gap=2, annotated_pairs=[pair],
        )
        self.assertEqual(plan["plan_sha256"], repeated["plan_sha256"])
        unknown_plan = build_exercise_set(
            [bundle], seed=11, session_budget=1, quotas={"frequency_memory": 1},
            family_assignments=assignments, heldout_families=["heldout-family"],
        )
        unknown = unknown_plan["exercises"][0]
        self.assertEqual(unknown["evidence_ids"], ["row-b"])
        self.assertEqual(unknown["ev_status"], "unavailable")
        result = score_response(unknown, {"selected_action_id": 0})
        self.assertEqual(result["economic_decision"]["status"], "unavailable")
        self.assertIsNone(result["economic_decision"]["local_regret"])
        self.assertEqual(plan["leakage"]["status"], "verified_disjoint")

    def test_same_family_cannot_leak_into_heldout_and_stale_bundle_is_rejected(self) -> None:
        bundle = _bundle()
        assignments = _assignments(bundle)
        with self.assertRaisesRegex(PracticeError, "leak"):
            build_exercise_set([bundle], seed=1, session_budget=1,
                               quotas={"frequency_memory": 1},
                               family_assignments=assignments,
                               heldout_families=["practice-board-tree-range"])
        stale = dict(bundle)
        stale["context"] = dict(bundle["context"], decision_context_hash="sha256:" + "8" * 64)
        with self.assertRaisesRegex(PracticeError, "failed verification"):
            build_exercise_set([stale], seed=1, session_budget=1,
                               quotas={}, family_assignments=assignments,
                               heldout_families=["heldout"])

    def test_related_suit_isomorphism_family_cannot_cross_the_holdout(self) -> None:
        bundle = _bundle()
        assignments = _assignments(bundle)
        practice_key = f"{bundle['bundle_sha256']}#row-b"
        assessment_key = f"{bundle['bundle_sha256']}#row-e"
        assignments[practice_key]["related_family_ids"] = ["board-isomorphism-class-42"]
        assignments[assessment_key] = {
            "family_id": "separate-assessment-family",
            "related_family_ids": ["board-isomorphism-class-42"],
            "split": "assessment",
        }
        with self.assertRaisesRegex(PracticeError, "leak"):
            build_exercise_set(
                [bundle], seed=7, session_budget=1, quotas={"frequency_memory": 1},
                family_assignments=assignments, heldout_families=["heldout-family"],
            )

    def test_related_family_ids_are_preserved_in_the_plan(self) -> None:
        bundle = _bundle()
        assignments = _assignments(bundle)
        for assignment in assignments.values():
            assignment["related_family_ids"] = ["board-isomorphism-class-42"]
        plan = build_exercise_set(
            [bundle], seed=8, session_budget=1, quotas={"frequency_memory": 1},
            family_assignments=assignments, heldout_families=["heldout-family"],
        )
        verify_plan(plan, [bundle])
        self.assertEqual(
            plan["exercises"][0]["family_assignments"][0]["related_family_ids"],
            ["board-isomorphism-class-42"],
        )

    def test_context_counterexample_requires_two_verified_contexts_and_controls(self) -> None:
        left, right = _bundle(), _bundle(alternate_context=True)
        left_hashes = {a["artifact_id"]: a["sha256"] for a in left["evidence"]["artifacts"]}
        right_hashes = {a["artifact_id"]: a["sha256"] for a in right["evidence"]["artifacts"]}
        assignments = _assignments(left) | _assignments(right)
        pair = {
            "category": "context_counterexample",
            "left": {"bundle_sha256": left["bundle_sha256"], "evidence_id": "row-b",
                     "feature_artifact_id": "hand_features",
                     "feature_artifact_sha256": left_hashes["hand_features"]},
            "right": {"bundle_sha256": right["bundle_sha256"], "evidence_id": "row-b",
                      "feature_artifact_id": "hand_features",
                      "feature_artifact_sha256": right_hashes["hand_features"]},
            "changed_features": ["stack_depth"], "controlled_fields": ["board_family", "tree_family"],
        }
        plan = build_exercise_set(
            [left, right], seed=5, session_budget=1, quotas={"context_counterexample": 1},
            family_assignments=assignments, heldout_families=["heldout"],
            annotated_pairs=[pair],
        )
        self.assertEqual(plan["exercises"][0]["causal_claim"], "association_only")

    def test_session_protocol_does_not_claim_human_effect(self) -> None:
        bundle = _bundle(equal_ev=True)
        plan = build_exercise_set(
            [bundle], seed=3, session_budget=1, quotas={"near_indifference": 1},
            family_assignments=_assignments(bundle), heldout_families=["heldout"],
            near_indifference_max_gap=0,
        )
        exercise = plan["exercises"][0]
        session = assess_session(plan, {exercise["exercise_id"]: {"selected_action_id": 0}}, [bundle])
        self.assertEqual(session["human_learning_effectiveness"]["status"], "not_evaluated")
        abstained = assess_session(plan, {exercise["exercise_id"]: {
            "abstained": True, "uncertainty_reason": "not enough evidence",
        }}, [bundle])
        self.assertEqual(abstained["metrics"]["abstained"], 1)
        self.assertEqual(abstained["metrics"]["not_answered"], 0)
        protocol = research_protocol()
        self.assertEqual(protocol["status"], "design_only_not_run")
        self.assertTrue(protocol["data_governance"]["consent_required"])
        self.assertFalse(protocol["data_governance"]["collect_by_default"])

    def test_session_metrics_report_metric_specific_eligible_denominators(self) -> None:
        bundle = _bundle()
        plan = build_exercise_set(
            [bundle], seed=27, session_budget=3,
            quotas={"frequency_memory": 1,
                    "high_reach_material_ev_loss": 1,
                    "near_indifference": 1},
            family_assignments=_assignments(bundle), heldout_families=["heldout"],
            min_material_loss=0.1, near_indifference_max_gap=2,
        )
        self.assertEqual(len(plan["exercises"]), 3)
        missing_ev = next(exercise for exercise in plan["exercises"]
                          if exercise["ev_status"] == "unavailable")
        priced = next(exercise for exercise in plan["exercises"]
                      if exercise["ev_status"] == "available")
        session = assess_session(plan, {
            missing_ev["exercise_id"]: {"selected_action_id": 0},
            priced["exercise_id"]: {"selected_action_id": 0},
        }, [bundle])
        coverage = session["metrics"]["metric_coverage"]

        self.assertEqual(coverage["exercise_response"], {
            "scored": 2, "eligible": 3, "fraction": 2 / 3,
        })
        self.assertEqual(coverage["economic_decision"], {
            "scored": 1, "eligible": 2, "fraction": 0.5,
        })
        self.assertEqual(coverage["frequency_memory"], {
            "scored": 0, "eligible": 3, "fraction": 0.0,
        })
        self.assertEqual(coverage["mixed_policy_fidelity"], {
            "scored": 0, "eligible": 3, "fraction": 0.0,
        })

    def test_delayed_assessment_requires_and_records_elapsed_time(self) -> None:
        bundle = _bundle(equal_ev=True)
        assignments = {
            key: {"family_id": "assessment-family", "split": "assessment"}
            for key in _assignments(bundle)
        }
        plan = build_exercise_set(
            [bundle], seed=28, session_budget=1,
            quotas={"near_indifference": 1}, family_assignments=assignments,
            exercise_split="assessment", near_indifference_max_gap=0,
        )
        exercise = plan["exercises"][0]
        responses = {exercise["exercise_id"]: {"selected_action_id": 0}}
        practice_at = "2026-01-01T00:00:00Z"

        with self.assertRaisesRegex(PracticeError, "before the declared minimum delay"):
            assess_delayed_session(
                plan, responses, [bundle], practice_completed_at_utc=practice_at,
                assessment_at_utc="2026-01-01T23:59:59Z", minimum_delay_seconds=86_400,
            )
        with self.assertRaisesRegex(PracticeError, "must include a timezone"):
            assess_delayed_session(
                plan, responses, [bundle], practice_completed_at_utc="2026-01-01T00:00:00",
                assessment_at_utc="2026-01-02T00:00:00Z", minimum_delay_seconds=86_400,
            )

        session = assess_delayed_session(
            plan, responses, [bundle], practice_completed_at_utc=practice_at,
            assessment_at_utc="2026-01-02T00:00:00Z", minimum_delay_seconds=86_400,
        )
        self.assertEqual(session["assessment_timing"]["kind"], "delayed_blind_assessment")
        self.assertEqual(session["assessment_timing"]["elapsed_seconds"], 86_400)
        self.assertEqual(session["metrics"]["metric_coverage"]["economic_decision"], {
            "scored": 1, "eligible": 1, "fraction": 1.0,
        })
        self.assertEqual(session["human_learning_effectiveness"]["status"], "not_evaluated")

    def test_offline_cli_plan_assess_and_protocol(self) -> None:
        bundle = _bundle(equal_ev=True)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
            request = {
                "schema": "pe-strategy-practice-request/v1",
                "bundle_paths": ["bundle.json"],
                "family_assignments": _assignments(bundle),
                "heldout_families": ["heldout-board"],
                "selection": {
                    "seed": 45, "session_budget": 1,
                    "quotas": {"near_indifference": 1},
                    "near_indifference_max_gap": 0,
                },
            }
            request_path = root / "request.json"
            request_path.write_text(json.dumps(request), encoding="utf-8")
            plan_path = root / "plan.json"
            self.assertEqual(main(["plan", "--input", str(request_path),
                                   "--output", str(plan_path)]), 0)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            exercise = plan["exercises"][0]
            assessment_path = root / "assessment.json"
            assessment_path.write_text(json.dumps({
                "schema": "pe-strategy-practice-assessment/v1",
                "bundle_paths": ["bundle.json"], "plan_path": "plan.json",
                "responses": {exercise["exercise_id"]: {"selected_action_id": 0}},
            }), encoding="utf-8")
            session_path = root / "session.json"
            self.assertEqual(main(["assess", "--input", str(assessment_path),
                                   "--output", str(session_path)]), 0)
            session = json.loads(session_path.read_text(encoding="utf-8"))
            self.assertEqual(session["responses_recorded"], 1)
            protocol_path = root / "protocol.json"
            self.assertEqual(main(["protocol", "--output", str(protocol_path)]), 0)
            self.assertEqual(json.loads(protocol_path.read_text(encoding="utf-8"))["status"],
                             "design_only_not_run")

    def test_equal_budget_comparison_builds_deterministic_policy_plans(self) -> None:
        bundles = [_bundle(), _bundle(alternate_context=True)]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bundle_paths = []
            assignments = {}
            for index, bundle in enumerate(bundles):
                bundle_path = root / f"bundle-{index}.json"
                bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
                bundle_paths.append(bundle_path.name)
                assignments.update(_assignments(bundle))
            modes = ("adaptive", "fixed_curriculum", "uniform_random", "ev_only")
            comparison = {
                "schema": "pe-strategy-practice-comparison-request/v1",
                "bundle_paths": bundle_paths,
                "family_assignments": assignments,
                "heldout_families": ["heldout-board-tree-range"],
                "comparison": {
                    "seed": 31,
                    "session_budget": 1,
                    "study_time_budget_seconds": 600,
                    "policies": {
                        mode: {"quotas": {"high_reach_material_ev_loss": 1}}
                        for mode in modes
                    },
                },
            }
            request_path = root / "comparison-request.json"
            request_path.write_text(json.dumps(comparison), encoding="utf-8")
            output_path = root / "comparison.json"
            self.assertEqual(main(["compare", "--input", str(request_path),
                                   "--output", str(output_path)]), 0)
            first = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(main(["compare", "--input", str(request_path),
                                   "--output", str(output_path)]), 0)
            second = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(first["comparison_sha256"], second["comparison_sha256"])
            self.assertTrue(first["equal_item_budget"])
            self.assertEqual(set(first["plans"]), set(modes))
            self.assertTrue(first["equal_time_budget"])
            self.assertEqual(first["study_time_budget_seconds"], 600)
            self.assertNotEqual(
                first["plans"]["fixed_curriculum"]["selected_exercise_ids"],
                first["plans"]["uniform_random"]["selected_exercise_ids"],
            )
            for mode, artifact in first["plans"].items():
                plan = json.loads((root / artifact["path"]).read_text(encoding="utf-8"))
                self.assertEqual(plan["selection_config"]["selection_mode"], mode)
                self.assertEqual(len(plan["exercises"]), 1)
                self.assertEqual(plan["session_budget"], 1)
                self.assertEqual(artifact["plan_sha256"], plan["plan_sha256"])
            self.assertEqual(first["assessment_outcomes"], "not_run")
            comparison["comparison"]["policies"]["fixed_curriculum"]["quotas"] = {
                "context_counterexample": 1
            }
            request_path.write_text(json.dumps(comparison), encoding="utf-8")
            with self.assertRaisesRegex(PracticeError, "equal item budget"):
                create_comparison(request_path, output_path)

    def test_uniform_selection_reserves_the_only_candidate_for_a_rare_quota(self) -> None:
        bundle = _bundle()
        assignments = _assignments(bundle)
        assignments[f"{bundle['bundle_sha256']}#row-e"] = {
            "family_id": "heldout", "split": "assessment",
        }
        plan = build_exercise_set(
            [bundle], seed=0, session_budget=2,
            quotas={"high_reach_material_ev_loss": 1, "high_cost_rare_error": 1},
            family_assignments=assignments, heldout_families=["heldout"],
            selection_mode="uniform_random",
        )
        self.assertEqual(plan["coverage"]["high_cost_rare_error"]["selected"], 1)
        self.assertEqual(plan["coverage"]["high_reach_material_ev_loss"]["selected"], 1)

    def test_assessment_cli_writes_separate_blind_view_without_answer_key(self) -> None:
        bundle = _bundle(equal_ev=True)
        assignments = {
            key: {"family_id": "assessment-board-tree-range", "split": "assessment"}
            for key in _assignments(bundle)
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")
            request = {
                "schema": "pe-strategy-practice-request/v1",
                "bundle_paths": ["bundle.json"],
                "family_assignments": assignments,
                "heldout_families": [],
                "selection": {
                    "seed": 46, "session_budget": 1, "exercise_split": "assessment",
                    "quotas": {"near_indifference": 1},
                    "near_indifference_max_gap": 0,
                },
            }
            request_path = root / "request.json"
            request_path.write_text(json.dumps(request), encoding="utf-8")
            private_path, learner_path = root / "private-plan.json", root / "learner-view.json"
            self.assertEqual(main(["plan", "--input", str(request_path), "--output", str(private_path),
                                   "--learner-output", str(learner_path)]), 0)
            private = json.loads(private_path.read_text(encoding="utf-8"))
            learner = json.loads(learner_path.read_text(encoding="utf-8"))
            self.assertEqual(learner["schema"], "pe-strategy-practice-blind-assessment/v1")
            self.assertEqual(learner["plan_sha256"], private["plan_sha256"])
            public = json.dumps(learner)
            self.assertNotIn("target_action_probabilities", public)
            self.assertNotIn("conditional_action_ev", public)
            self.assertNotIn("explanation", public)
            self.assertNotIn("evidence_ids", public)
            self.assertNotIn(bundle["bundle_sha256"], public)
            self.assertIn("board_mask", public)
            self.assertIn("hand_mask", public)
            exercise = private["exercises"][0]
            assessment_path = root / "assessment.json"
            assessment_path.write_text(json.dumps({
                "schema": "pe-strategy-practice-assessment/v1",
                "bundle_paths": ["bundle.json"], "plan_path": "private-plan.json",
                "learner_view_path": "learner-view.json",
                "practice_completed_at_utc": "2026-01-01T00:00:00Z",
                "assessment_at_utc": "2026-01-02T00:00:00Z",
                "minimum_delay_seconds": 86_400,
                "responses": {exercise["exercise_id"]: {"selected_action_id": 0}},
            }), encoding="utf-8")
            session_path = root / "session.json"
            self.assertEqual(main(["assess", "--input", str(assessment_path),
                                   "--output", str(session_path)]), 0)
            session = json.loads(session_path.read_text(encoding="utf-8"))
            self.assertEqual(session["responses_recorded"], 1)
            self.assertEqual(session["assessment_timing"]["elapsed_seconds"], 86_400)
            with self.assertRaises(PracticeError):
                assess_session(learner, {exercise["exercise_id"]: {"selected_action_id": 0}}, [bundle])


if __name__ == "__main__":
    unittest.main()
