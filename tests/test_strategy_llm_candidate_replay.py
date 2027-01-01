#!/usr/bin/env python3
"""Exercise offline replay of recorded LLM candidate proposals (#555)."""

from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from llm_candidate_replay import (
    GROUPED_FIXTURE_SCHEMA,
    REJECTION_REASONS,
    REPORT_SCHEMA,
    ReplayError,
    canonical_json_hash,
    evaluate_replay_fixture,
    main,
    validate_fixture,
)
import splits

FIXTURE = ROOT / "research/strategy_generalization/fixtures/llm-proposals-replay-v1.json"
RESULTS = ROOT / "research/strategy_generalization/results/llm-proposals-replay-v1.json"


def independent_rule_metrics(rows: list[dict], *, rule: str,
                             action_map: dict[int, int]) -> tuple[Fraction, Fraction, Fraction, Fraction]:
    total = covered = Fraction(0)
    regret = delta = tv = Fraction(0)
    for row in rows:
        weight = Fraction(str(row["reach_weight"]))
        total += weight
        score = row["features"]["made_hand_score"]
        if rule == "ge5_le2":
            if score >= 5:
                action = action_map[0]
            elif score <= 2:
                action = action_map[1]
            else:
                continue
        elif rule == "ge5":
            if score >= 5:
                action = action_map[0]
            else:
                continue
        else:
            raise AssertionError(rule)
        ev = {int(key): Fraction(str(value))
              for key, value in row["conditional_action_ev"].items()}
        source = {int(key): Fraction(str(value))
                  for key, value in row["source_probabilities"].items()}
        covered += weight
        regret += weight * (max(ev.values()) - ev[action])
        delta += weight * (ev[action] - sum(source[a] * ev[a] for a in (0, 1)))
        tv += weight * (1 - source[action])
    return covered / total, regret / covered, delta / covered, tv / covered


def independent_constant_metrics(rows: list[dict], action: int) -> tuple[Fraction, Fraction, Fraction]:
    total = covered = regret = delta = tv = Fraction(0)
    for row in rows:
        weight = Fraction(str(row["reach_weight"]))
        total += weight
        covered += weight
        ev = {int(key): Fraction(str(value))
              for key, value in row["conditional_action_ev"].items()}
        source = {int(key): Fraction(str(value))
                  for key, value in row["source_probabilities"].items()}
        regret += weight * (max(ev.values()) - ev[action])
        delta += weight * (ev[action] - sum(source[a] * ev[a] for a in (0, 1)))
        tv += weight * (1 - source[action])
    return covered / total, regret / covered, delta / covered, tv / covered


class LlmCandidateReplayTests(unittest.TestCase):
    def test_grouped_split_binds_rows_and_rejects_leakage(self):
        fixture = json.loads(FIXTURE.read_text())
        fixture["schema"] = GROUPED_FIXTURE_SCHEMA
        rows, cases = [], []
        for index in range(8):
            row = copy.deepcopy(fixture["training_rows"][0])
            row["features"]["made_hand_score"] = index
            identity = {"game_context_sha256": canonical_json_hash(["game", index]),
                        "tree_family": f"tree-{index}",
                        "board_isomorphism_class": f"board-{index}",
                        "range_family": f"range-{index}", "trajectory_id": f"run-{index}"}
            row["split_identity"] = identity
            rows.append(row)
            cases.append({"case_id": str(index), "rows_sha256": canonical_json_hash(row), **identity})
        campaign = {"schema": splits.SCHEMA, "campaign_id": "test", "seed": 7,
                    "holdout_fraction": 0.5, "cases": cases}
        metadata, records = splits.parse_campaign(json.dumps(campaign).encode())
        report = splits.split_campaign(metadata, records)
        fixture["split_campaign"] = campaign
        fixture["training_rows"] = [rows[int(case["case_id"])] for case in report["train"]]
        fixture["heldout_rows"] = [rows[int(case["case_id"])] for case in report["test"]]
        audit = evaluate_replay_fixture(fixture)["split_audit"]
        self.assertTrue(audit["grouped_split_verified"])
        self.assertEqual(audit["validation_rows_excluded"], len(report["validation"]))
        for mutate in (
            lambda f: f["heldout_rows"].append(copy.deepcopy(f["training_rows"][0])),
            lambda f: f["heldout_rows"].pop(),
            lambda f: f["heldout_rows"][0]["features"].update(made_hand_score=99),
            lambda f: f["split_campaign"]["cases"][int(report["train"][0]["case_id"])].update(
                board_isomorphism_class="other"),
        ):
            invalid = copy.deepcopy(fixture)
            mutate(invalid)
            with self.assertRaises(ReplayError):
                validate_fixture(invalid)
        leaked = copy.deepcopy(fixture)
        test_row = leaked["heldout_rows"][0]
        old_digest = canonical_json_hash(test_row)
        test_row["split_identity"]["board_isomorphism_class"] = (
            leaked["training_rows"][0]["split_identity"]["board_isomorphism_class"])
        case = next(c for c in leaked["split_campaign"]["cases"] if c["rows_sha256"] == old_digest)
        case.update(board_isomorphism_class=test_row["split_identity"]["board_isomorphism_class"],
                    rows_sha256=canonical_json_hash(test_row))
        with self.assertRaises(ReplayError):
            validate_fixture(leaked)

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.report = evaluate_replay_fixture(cls.fixture)

    def runs_by_id(self, report: dict | None = None) -> dict[str, dict]:
        source = self.report if report is None else report
        return {run["run_id"]: run for run in source["runs"]}

    def test_evaluated_runs_match_independent_rational_oracle(self) -> None:
        runs = self.runs_by_id()
        coverage, regret, delta, tv = independent_rule_metrics(
            self.fixture["heldout_rows"], rule="ge5_le2", action_map={0: 0, 1: 1})
        self.assertEqual((coverage, regret, delta, tv),
                         (Fraction(4, 5), Fraction(5, 2), Fraction(-7, 8),
                          Fraction(47, 80)))
        run = runs["mock-llm-run-0"]
        self.assertEqual(run["status"], "evaluated")
        self.assertAlmostEqual(run["coverage"], float(coverage), places=12)
        self.assertAlmostEqual(run["mean_local_regret_when_covered"], float(regret), places=12)
        self.assertAlmostEqual(run["signed_ev_delta_vs_source_when_covered"],
                               float(delta), places=12)
        self.assertAlmostEqual(run["mean_total_variation_vs_source_when_covered"],
                               float(tv), places=12)
        coverage, regret, delta, tv = independent_rule_metrics(
            self.fixture["heldout_rows"], rule="ge5", action_map={0: 0, 1: 1})
        self.assertEqual((coverage, regret, delta, tv),
                         (Fraction(3, 5), Fraction(10, 3), Fraction(-5, 3), Fraction(7, 10)))
        run = runs["mock-llm-run-1"]
        self.assertEqual(run["status"], "evaluated")
        self.assertAlmostEqual(run["coverage"], float(coverage), places=12)
        self.assertAlmostEqual(run["mean_local_regret_when_covered"], float(regret), places=12)
        self.assertAlmostEqual(run["signed_ev_delta_vs_source_when_covered"],
                               float(delta), places=12)
        self.assertAlmostEqual(run["mean_total_variation_vs_source_when_covered"],
                               float(tv), places=12)

    def test_deterministic_baselines_match_independent_oracle(self) -> None:
        report_baselines = self.report["baselines"]
        constant = report_baselines["constant_action_selected_by_training_ev"]
        self.assertEqual(constant["action_id"], 1)
        expected_training_ev = {"0": 3.0, "1": 9.0}
        for action, value in expected_training_ev.items():
            self.assertAlmostEqual(
                constant["training_conditional_action_ev"][action], value, places=12)
        coverage, regret, delta, tv = independent_constant_metrics(
            self.fixture["heldout_rows"], action=1)
        self.assertEqual((coverage, regret, delta, tv),
                         (Fraction(1), Fraction(6, 5), Fraction(1, 10), Fraction(33, 100)))
        self.assertEqual(constant["coverage"], 1.0)
        self.assertAlmostEqual(constant["mean_local_regret"], float(regret), places=12)
        self.assertAlmostEqual(constant["signed_ev_delta_vs_source"], float(delta), places=12)
        self.assertAlmostEqual(constant["mean_total_variation_vs_source"],
                               float(tv), places=12)
        self.assertAlmostEqual(
            report_baselines["uniform_legal_action"]["mean_local_regret"], 2.2, places=12)
        self.assertAlmostEqual(
            report_baselines["lowest_action_id"]["mean_local_regret"], 3.2, places=12)

    def test_claims_are_recomputed_and_never_trusted(self) -> None:
        runs = self.runs_by_id()
        clean = runs["mock-llm-run-0"]
        self.assertEqual(clean["false_claims"], [])
        self.assertEqual(clean["unsupported_claims"], [])
        self.assertTrue(clean["claims_verified"])
        self.assertFalse(clean["numerical_claims_trusted"])
        self.assertEqual(clean["certificate"], "none")
        dishonest = runs["mock-llm-run-1"]
        self.assertEqual(dishonest["false_claims"], ["mean_local_regret_when_covered"])
        self.assertEqual(dishonest["unsupported_claims"], ["certificate"])
        self.assertFalse(dishonest["claims_verified"])
        self.assertFalse(dishonest["numerical_claims_trusted"])
        self.assertEqual(dishonest["certificate"], "none")
        self.assertEqual(dishonest["independent_best_response"], "unsupported")
        # Recomputed metrics ignore the claimed wrong regret value.
        self.assertAlmostEqual(dishonest["mean_local_regret_when_covered"],
                               10.0 / 3.0, places=12)
        for run in self.report["runs"]:
            self.assertFalse(run["numerical_claims_trusted"])
            self.assertEqual(run["certificate"], "none")

    def test_paired_baselines_use_only_candidate_support(self) -> None:
        run = self.runs_by_id()["mock-llm-run-0"]
        paired = run["paired_baseline_metrics"]
        rows = [row for row in self.fixture["heldout_rows"]
                if row["features"]["made_hand_score"] >= 5
                or row["features"]["made_hand_score"] <= 2]
        _, candidate_regret, _, _ = independent_rule_metrics(
            self.fixture["heldout_rows"], rule="ge5_le2", action_map={0: 0, 1: 1})
        _, constant_regret, _, _ = independent_constant_metrics(rows, action=1)
        self.assertEqual(paired["coverage"], 0.8)
        self.assertEqual(paired["covered_rows"], len(rows))
        self.assertAlmostEqual(paired["candidate_mean_regret"], float(candidate_regret))
        baseline = paired["baselines"]["constant_action_selected_by_training_ev"]
        self.assertAlmostEqual(baseline["mean_regret"], float(constant_regret))
        self.assertAlmostEqual(baseline["candidate_minus_baseline_regret"],
                               float(candidate_regret - constant_regret))

    def test_rejected_and_abstaining_runs_are_preserved_with_reasons(self) -> None:
        runs = self.runs_by_id()
        summary = self.report["summary"]
        self.assertEqual(summary["recorded_runs"], 10)
        self.assertEqual(summary["evaluated_runs"], 2)
        self.assertEqual(summary["rejected_runs"], 7)
        self.assertEqual(summary["abstained_runs"], 1)
        self.assertEqual(summary["rejection_counts"],
                         {reason: 1 for reason in REJECTION_REASONS})
        expected = {
            "mock-llm-run-3": "fabricated_feature",
            "mock-llm-run-4": "illegal_action",
            "mock-llm-run-5": "missing_or_mismatched_context",
            "mock-llm-run-6": "contradictory_predicates",
            "mock-llm-run-7": "unbounded_program",
            "mock-llm-run-8": "provenance_mismatch",
            "mock-llm-run-9": "malformed_candidate",
        }
        for run_id, reason in expected.items():
            with self.subTest(run_id=run_id):
                self.assertEqual(runs[run_id]["status"], "rejected")
                self.assertEqual(runs[run_id]["reason"], reason)
                self.assertTrue(runs[run_id]["detail"])
        abstained = runs["mock-llm-run-2"]
        self.assertEqual(abstained["status"], "abstained")
        self.assertEqual(abstained["coverage"], 0.0)
        self.assertEqual(abstained["covered_rows"], 0)
        self.assertFalse(abstained["claims_evaluated"])
        for run in self.report["runs"]:
            self.assertTrue(run["license"])
            self.assertIn("tokens_in", run)
            self.assertIn("tokens_out", run)
            self.assertIn("wall_time_ms", run)
            self.assertIn("cost_usd", run)
            self.assertIn("settings", run)
        self.assertTrue(summary["license_metadata_present"])
        self.assertTrue(summary["all_runs_carry_cost_token_time_metadata"])

    def test_repeated_run_groups_cover_every_recorded_run(self) -> None:
        groups = self.report["repeated_run_groups"]
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["model_id"], "recorded-mock-llm-v1")
        self.assertEqual(groups[0]["prompt_version"], "candidate-prompt-v1")
        self.assertEqual(groups[0]["run_ids"],
                         [f"mock-llm-run-{index}" for index in range(10)])
        seeds = [run["settings"]["seed"] for run in self.report["runs"]]
        self.assertEqual(len(seeds), len(set(seeds)))

    def test_go_no_go_is_no_go_without_improvement_over_baselines(self) -> None:
        decision = self.report["go_no_go"]
        self.assertEqual(decision["decision"], "NO-GO")
        self.assertEqual(decision["qualifying_run_ids"], [])
        self.assertEqual(decision["evaluated_run_ids_below_best_baseline_by_regret"], [])
        self.assertEqual(decision["evaluated_run_ids_improving_over_constant_baseline"], [])
        self.assertEqual(decision["evaluated_run_ids_with_false_claims"], ["mock-llm-run-1"])
        self.assertEqual(decision["evaluated_run_ids_with_unsupported_claims"],
                         ["mock-llm-run-1"])
        self.assertEqual(decision["evaluated_run_ids_below_best_baseline_with_insufficient_coverage"],
                         [])
        self.assertEqual(decision["best_deterministic_baseline"],
                         {"name": "constant_action_selected_by_training_ev",
                          "mean_local_regret": 1.2})
        self.assertFalse(decision["runtime_dependency_added"])
        self.assertFalse(decision["live_model_calls_made"])
        self.assertEqual(decision["real_model_experiment"],
                         "not_included_in_this_offline_replay")
        self.assertTrue(decision["reasoning"])
        self.assertIn("NO-GO", decision["decision_rule"])

    def test_go_decision_requires_claim_clean_proposal_below_best_baseline(self) -> None:
        improved = copy.deepcopy(self.fixture)
        run = improved["recorded_runs"][0]
        run["candidate"]["features"] = ["blocker_strength"]
        run["candidate"]["rules"] = [
            {"feature": "blocker_strength", "operator": "lt", "threshold": 5,
             "action_scores": {"0": 1, "1": 0}},
            {"feature": "blocker_strength", "operator": "ge", "threshold": 5,
             "action_scores": {"0": 0, "1": 1}},
        ]
        run["candidate"]["claims"] = {}
        run["candidate_sha256"] = canonical_json_hash(run["candidate"])
        report = evaluate_replay_fixture(improved)
        decision = report["go_no_go"]
        self.assertEqual(decision["decision"], "GO")
        self.assertEqual(decision["minimum_required_coverage"], 1.0)
        self.assertEqual(decision["qualifying_run_ids"], ["mock-llm-run-0"])
        self.assertEqual(decision["evaluated_run_ids_below_best_baseline_by_regret"],
                         ["mock-llm-run-0"])
        self.assertEqual(decision["evaluated_run_ids_with_false_claims"],
                         ["mock-llm-run-1"])

    def test_partial_coverage_cannot_qualify_on_covered_regret(self) -> None:
        partial = copy.deepcopy(self.fixture)
        run = partial["recorded_runs"][0]
        run["candidate"]["features"] = ["blocker_strength"]
        run["candidate"]["rules"] = [
            {"feature": "blocker_strength", "operator": "ge", "threshold": 5,
             "action_scores": {"0": 0, "1": 1}},
        ]
        run["candidate"]["claims"] = {}
        run["candidate_sha256"] = canonical_json_hash(run["candidate"])
        report = evaluate_replay_fixture(partial)
        decision = report["go_no_go"]
        self.assertEqual(decision["decision"], "NO-GO")
        self.assertEqual(decision["qualifying_run_ids"], [])
        self.assertEqual(decision["evaluated_run_ids_below_best_baseline_by_regret"],
                         ["mock-llm-run-0"])
        self.assertEqual(
            decision["evaluated_run_ids_below_best_baseline_with_insufficient_coverage"],
            ["mock-llm-run-0"])

    def test_partial_and_reordered_export_leakage_is_rejected(self) -> None:
        for index in range(len(self.fixture["training_rows"])):
            with self.subTest(training_row=index):
                leaked = copy.deepcopy(self.fixture)
                row = copy.deepcopy(leaked["training_rows"][index])
                leaked["heldout_rows"].insert(1, dict(reversed(list(row.items()))))
                with self.assertRaisesRegex(ReplayError, "identical exported row"):
                    validate_fixture(leaked)

    def test_numeric_representation_cannot_hide_split_leakage(self):
        leaked = copy.deepcopy(self.fixture)
        row = copy.deepcopy(leaked["training_rows"][0])
        row["reach_weight"] = float(row["reach_weight"])
        leaked["heldout_rows"].append(row)
        with self.assertRaisesRegex(ReplayError, "identical exported row"):
            validate_fixture(leaked)

    def test_same_features_with_different_labels_are_not_exact_duplicates(self) -> None:
        distinct = copy.deepcopy(self.fixture)
        row = copy.deepcopy(distinct["training_rows"][0])
        row["conditional_action_ev"]["0"] += 0.125
        distinct["heldout_rows"].append(row)
        validate_fixture(distinct)

    def test_tampered_candidate_content_breaks_provenance(self) -> None:
        tampered = copy.deepcopy(self.fixture)
        tampered["recorded_runs"][0]["candidate"]["rules"][0]["threshold"] = 6
        report = evaluate_replay_fixture(tampered)
        run = self.runs_by_id(report)["mock-llm-run-0"]
        self.assertEqual(run["status"], "rejected")
        self.assertEqual(run["reason"], "provenance_mismatch")
        self.assertNotEqual(run["computed_candidate_sha256"],
                            run["declared_candidate_sha256"])
        self.assertNotEqual(report["replay_input_sha256"],
                            self.report["replay_input_sha256"])

    def test_fixture_rejects_malformed_metadata_and_structure(self) -> None:
        cases = [
            lambda f: f.__setitem__("schema", "bad"),
            lambda f: f.__setitem__("unknown", True),
            lambda f: f.__setitem__("recorded_runs", []),
            lambda f: f["context"].__setitem__("variant_id", 0),
            lambda f: f["budget"].__setitem__("max_rules", 0),
            lambda f: f.__setitem__("heldout_rows", copy.deepcopy(f["training_rows"])),
            lambda f: f["recorded_runs"][0].__setitem__("run_id", "mock-llm-run-1"),
            lambda f: f["recorded_runs"][0].__setitem__("unknown", True),
            lambda f: f["recorded_runs"][0]["settings"].__setitem__("seed", -1),
            lambda f: f["recorded_runs"][0].__setitem__("license", ""),
            lambda f: f["recorded_runs"][0].__setitem__("tokens_in", -1),
            lambda f: f["recorded_runs"][0].__setitem__("cost_usd", True),
            lambda f: f["recorded_runs"][0].__setitem__("candidate_sha256", "xyz"),
        ]
        for index, mutate in enumerate(cases):
            with self.subTest(case=index):
                malformed = copy.deepcopy(self.fixture)
                mutate(malformed)
                with self.assertRaises(ReplayError):
                    validate_fixture(malformed)

    def test_report_is_deterministic_serializable_and_path_free(self) -> None:
        second = evaluate_replay_fixture(copy.deepcopy(self.fixture))
        self.assertEqual(self.report, second)
        encoded = json.dumps(self.report, sort_keys=True, allow_nan=False)
        self.assertEqual(self.report["schema"], REPORT_SCHEMA)
        self.assertNotIn("/tmp", encoded)
        self.assertNotIn(str(ROOT), encoded)
        self.assertEqual(self.report["uncertainty"],
                         "not_estimated_for_finite_fixture")
        self.assertFalse(self.report["numerical_claims_trusted"])
        self.assertEqual(self.report["independent_best_response"], "unsupported")

    def test_checked_in_report_matches_direct_evaluation(self) -> None:
        written = json.loads(RESULTS.read_text(encoding="utf-8"))
        self.assertEqual(written, self.report)

    def test_cli_writes_report_and_rejects_malformed_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "llm-replay.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([str(FIXTURE), "--output", str(output)])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")),
                             self.report)
            self.assertEqual(json.loads(stdout.getvalue()), self.report)
            malformed_path = Path(directory) / "malformed.json"
            malformed = copy.deepcopy(self.fixture)
            malformed["recorded_runs"][0]["candidate_sha256"] = "xyz"
            malformed_path.write_text(json.dumps(malformed), encoding="utf-8")
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                status = main([str(malformed_path)])
            self.assertEqual(status, 2)
            self.assertRegex(stderr.getvalue(), "candidate_sha256")


if __name__ == "__main__":
    unittest.main()
