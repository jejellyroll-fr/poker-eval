from __future__ import annotations

import copy
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
import matched_fit_transfer
from candidate_replay import evaluate_candidate
from decision_signature_mapping import (
    MappingResolutionError,
    resolve_certified_source_node,
    resolve_node_mapping,
    validate_certified_node_pair,
)
from matched_fit_transfer import (
    CERTIFIED_PLAN,
    SOURCE_REPORT,
    TARGET_REPORT,
    _map_candidate_actions,
    _profile,
    evaluate,
)
from solver_profile_transfer import build_source_candidate, build_transfer_rows


def assert_same_report(case: unittest.TestCase, actual, expected, path="report") -> None:
    """Exact structure and text; floats within rounding of the summation used."""
    if isinstance(expected, float) and not isinstance(actual, bool):
        case.assertTrue(math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12),
                        f"{path}: {actual!r} != {expected!r}")
    elif isinstance(expected, dict):
        case.assertEqual(sorted(actual), sorted(expected), path)
        for key in expected:
            assert_same_report(case, actual[key], expected[key], f"{path}.{key}")
    elif isinstance(expected, list):
        case.assertEqual(len(actual), len(expected), path)
        for index, (left, right) in enumerate(zip(actual, expected)):
            assert_same_report(case, left, right, f"{path}[{index}]")
    else:
        case.assertEqual(actual, expected, path)


def certification_with(mutate) -> dict:
    """Run the report against a modified copy of the complete-policy artifact."""
    artifact = json.loads(
        matched_fit_transfer.COMPLETE_TRANSFER_REPORT.read_text(encoding="utf-8")
    )
    mutate(next(e for e in artifact["experiments"]
                if e["experiment_id"] == "v4-profile0-to-v3-profile1"))
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "artifact.json"
        path.write_text(json.dumps(artifact), encoding="utf-8")
        with mock.patch.object(matched_fit_transfer, "COMPLETE_TRANSFER_REPORT", path):
            return evaluate()["certification_artifact"]


def node15(experiment: dict) -> dict:
    return next(n for n in experiment["nodes"] if n["node"] == 15)


def profiles() -> tuple[dict, dict, list[dict]]:
    source = _profile(SOURCE_REPORT, "plo4-solver-flush-quads-0")
    target = _profile(TARGET_REPORT, "plo4-solver-two-raise-1")
    plan = json.loads(CERTIFIED_PLAN.read_text(encoding="utf-8"))
    experiment = next(x for x in plan["experiments"]
                      if x["experiment_id"] == "v4-profile0-to-v3-profile1")
    return source, target, experiment["node_type_mappings"]


class DecisionSignatureMappingTests(unittest.TestCase):
    def test_published_summary_values_are_recomputed_for_each_mapping(self) -> None:
        report = evaluate()
        expected = {
            "identity_node_id": (11.857092640145366, 3, 17),
            "certified_decision_signature": (7.442930811889029, 2, 18),
        }
        for strategy, (maximum, worse_count, equal_count) in expected.items():
            nodes = report["mapping_strategies"][strategy]["nodes"]
            fit = [n["target_fit"]["mean_local_regret_when_covered"] for n in nodes]
            transfer = [n["source_transfer"]["mean_local_regret_when_covered"]
                        for n in nodes]
            self.assertEqual(len(nodes), 20)
            self.assertTrue(math.isclose(max(transfer), maximum, abs_tol=1e-12))
            self.assertEqual(sum(t > f + 1e-10 for t, f in zip(transfer, fit)),
                             worse_count)
            self.assertEqual(sum(math.isclose(t, f, abs_tol=1e-10)
                                 for t, f in zip(transfer, fit)), equal_count)

    def test_nonidentity_action_map_is_applied_before_transfer_evaluation(self) -> None:
        source, target, _ = profiles()
        source_node = next(n for n in source["nodes"] if n["node"] == 9)
        target_node = next(n for n in target["nodes"] if n["node"] == 15)
        digest = target_node["decision_context_hash"].removeprefix("sha256:")
        common = sorted({int(row["made_category"]) for row in source_node["rows"]} &
                        {int(row["made_category"]) for row in target_node["rows"]})
        candidate = build_source_candidate(source_node, digest)
        candidate["rules"] = [r for r in candidate["rules"]
                               if int(r["threshold"]) in common]
        rows = build_transfer_rows(target_node, digest)
        identity = evaluate_candidate(
            candidate, rows, expected_context_sha256=digest,
            allowed_features={"made_hand_score"}, legal_actions={0, 1},
        )
        mapped_candidate = _map_candidate_actions(candidate, {0: 1, 1: 0})
        mapped = evaluate_candidate(
            mapped_candidate, rows, expected_context_sha256=digest,
            allowed_features={"made_hand_score"}, legal_actions={0, 1},
        )
        self.assertNotEqual(identity["mean_local_regret_when_covered"],
                            mapped["mean_local_regret_when_covered"])
        for original, mapped_rule in zip(candidate["rules"], mapped_candidate["rules"]):
            self.assertEqual(mapped_rule["action_scores"], {
                str(1 - int(action)): score
                for action, score in original["action_scores"].items()
            })

    def test_complete_transfer_pair_contract_checks_seat_and_action_order(self) -> None:
        source, target, mappings = profiles()
        mapping = next(m for m in mappings
                       if m["target_action_ids"] == ["fold", "call-all-in"])
        source_node = next(n for n in source["nodes"] if n["node"] == 9)
        target_node = next(n for n in target["nodes"] if n["node"] == 15)
        self.assertIsNone(validate_certified_node_pair(
            source_node, target_node,
            source_action_ids=mapping["source_action_ids"],
            target_action_ids=mapping["target_action_ids"],
            action_mapping=mapping["action_mapping"],
        ))
        altered = copy.deepcopy(target_node)
        altered["action_ids"].reverse()
        self.assertEqual(validate_certified_node_pair(
            source_node, altered,
            source_action_ids=mapping["source_action_ids"],
            target_action_ids=mapping["target_action_ids"],
            action_mapping=mapping["action_mapping"],
        ), "target_action_order_mismatch")
        source_nodes = {int(n["node"]): n for n in source["nodes"]}
        node_id, resolved, reason = resolve_certified_source_node(
            source_nodes, target_node, mapping
        )
        self.assertEqual(node_id, 9)
        self.assertIs(resolved, source_nodes[9])
        self.assertIsNone(reason)

    def test_strategies_are_distinct_and_reproduce_target_15_discrepancy(self) -> None:
        report = evaluate()
        identity = report["mapping_strategies"]["identity_node_id"]
        certified = report["mapping_strategies"]["certified_decision_signature"]
        self.assertEqual(identity["resolved_count"] + identity["rejected_count"],
                         identity["target_node_count"])
        self.assertEqual(certified["resolved_count"] + certified["rejected_count"],
                         certified["target_node_count"])
        left = next(n for n in identity["nodes"] if n["target_node"] == 15)
        right = next(n for n in certified["nodes"] if n["target_node"] == 15)
        self.assertNotEqual(left["source_node"], right["source_node"])
        self.assertEqual(left["source_transfer"]["coverage"], 1.0)
        self.assertEqual(right["source_transfer"]["coverage"], 1.0)
        self.assertNotEqual(left["source_transfer_per_combo"],
                            right["source_transfer_per_combo"])
        self.assertGreater(left["additional_transfer_regret_chips"],
                           right["additional_transfer_regret_chips"])
        comparison = next(n for n in report["nodes"] if n["target_node"] == 15)
        self.assertEqual(comparison["compared_combo_count"], len(left["source_transfer_per_combo"]))
        self.assertGreater(comparison["differing_combo_action_distributions"], 0)

    def test_resolution_reports_tree_range_history_and_provenance(self) -> None:
        source, target, mappings = profiles()
        resolved = resolve_node_mapping(
            source, target, strategy="certified-decision-signature",
            certified_mappings=mappings,
        )
        self.assertEqual(resolved["source_tree_hash"], source["tree"]["hash"])
        self.assertEqual(resolved["target_tree_hash"], target["tree"]["hash"])
        self.assertNotEqual(resolved["source_range_hashes"],
                            resolved["target_range_hashes"])
        self.assertNotEqual(resolved["source_game_context"]["pot"],
                            resolved["target_game_context"]["pot"])
        self.assertNotEqual(resolved["source_game_context"]["stack"],
                            resolved["target_game_context"]["stack"])
        node15 = next(n for n in resolved["resolved"] if n["target_node"] == 15)
        self.assertFalse(node15["public_history_exact_match"])
        self.assertTrue(node15["source_decision_context_hash"].startswith("sha256:"))
        self.assertTrue(node15["source_rows_hash"].startswith("sha256:"))
        self.assertTrue(node15["source_supported_categories"])

    def test_rejects_stale_hash_missing_context_and_incompatible_seat(self) -> None:
        source, target, mappings = profiles()
        stale = copy.deepcopy(source)
        stale["nodes"][0]["rows_csv_sha256"] = "stale"
        with self.assertRaisesRegex(MappingResolutionError, "rows_csv_sha256"):
            resolve_node_mapping(stale, target, strategy="identity-node-id")
        stale_mapping = copy.deepcopy(mappings)
        stale_mapping[0]["action_mapping_hash"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(MappingResolutionError,
                                    "certified_mapping_hash_mismatch"):
            resolve_node_mapping(source, target,
                                 strategy="certified-decision-signature",
                                 certified_mappings=stale_mapping)
        missing = copy.deepcopy(target)
        del missing["nodes"][0]["decision_context_hash"]
        with self.assertRaisesRegex(MappingResolutionError, "decision_context_hash"):
            resolve_node_mapping(source, missing, strategy="identity-node-id")
        bad_seat = copy.deepcopy(source)
        next(n for n in bad_seat["nodes"] if n["node"] == 9)["player"] = 0
        certified = resolve_node_mapping(
            bad_seat, target, strategy="certified-decision-signature",
            certified_mappings=mappings,
        )
        self.assertIn("certified_acting_seat_mismatch",
                      certified["rejection_reasons"])

    def test_rejects_reordered_actions_and_incomplete_mapping_coverage(self) -> None:
        source, target, mappings = profiles()
        reordered = copy.deepcopy(source)
        reordered["nodes"][15]["action_ids"].reverse()
        result = resolve_node_mapping(reordered, target,
                                      strategy="identity-node-id")
        self.assertIn("identity_seat_or_ordered_actions_mismatch",
                      result["rejection_reasons"])
        incomplete = copy.deepcopy(mappings)
        incomplete = [m for m in incomplete
                      if m["target_action_ids"] != ["fold", "call-all-in"]]
        result = resolve_node_mapping(
            source, target, strategy="certified-decision-signature",
            certified_mappings=incomplete,
        )
        self.assertIn("no_certified_action_signature_mapping",
                      result["rejection_reasons"])
        self.assertLess(result["resolved_count"], result["target_node_count"])

    def test_exact_complete_policy_rules_match_resolver_per_combo(self) -> None:
        report = evaluate()
        comparison = report["certification_artifact"]
        self.assertEqual(comparison["path"],
                         "solver-complete-policy-transfer-canonical-v2.json")
        self.assertEqual(comparison["schema"],
                         "pe-strategy-generalization-complete-policy-transfer/v1")
        self.assertEqual(comparison["experiment_id"],
                         "v4-profile0-to-v3-profile1")
        self.assertEqual(comparison["status"], "verified_exact_match")
        self.assertEqual(comparison["exact_match_count"], comparison["node_count"])
        self.assertEqual(comparison["node_count"], 20)
        self.assertEqual(comparison["mismatch_count"], 0)
        self.assertEqual(comparison["rejected_count"], 0)
        self.assertEqual(comparison["target_strategy_hash"],
                         "sha256:c91600ea453419b36c5089f9cf2c59549f0d9f2f0f5957c32ba751c284f02bec")
        self.assertTrue(any("baselines are absent" in item
                            for item in report["limitations"]))

    def test_certification_status_follows_the_node_comparisons(self) -> None:
        def flip_rules(experiment: dict) -> None:
            for rule in node15(experiment)["category_rules"]:
                rule["target_action"] = 1 - rule["target_action"]

        cases = (
            ("missing node", lambda e: e["nodes"].remove(node15(e)),
             "incomplete", "rejected_count"),
            ("other source node", lambda e: node15(e).update(source_node=0),
             "mismatch", "mismatch_count"),
            ("other actions", flip_rules, "mismatch", "mismatch_count"),
        )
        for label, mutate, status, counter in cases:
            with self.subTest(label):
                report = certification_with(mutate)
                self.assertEqual(report["status"], status)
                self.assertEqual(report["node_count"], 20)
                self.assertEqual(report["exact_match_count"], 19)
                self.assertEqual(report[counter], 1)

    def test_certification_counts_unresolved_target_nodes(self) -> None:
        mappings = [m for m in matched_fit_transfer._mapping_for_target()
                    if m["target_action_ids"] != ["fold", "call-all-in"]]
        with mock.patch.object(matched_fit_transfer, "_mapping_for_target",
                               return_value=mappings):
            report = evaluate()["certification_artifact"]
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["node_count"], 20)
        self.assertGreater(report["rejected_count"], 0)
        self.assertEqual(report["exact_match_count"] + report["rejected_count"], 20)

    def test_certification_rejects_foreign_or_malformed_artifacts(self) -> None:
        cases = (
            ("source ranges", lambda e: e["source_profile"].update(
                ranges=e["target_profile"]["ranges"]), "source row fixtures"),
            ("target strategy", lambda e: e["target_profile"].update(
                strategy_hash="sha256:" + "0" * 64), "target row fixtures"),
            ("unsupported", lambda e: e.update(status="unsupported"),
             "no certified transferred policy"),
            ("foreign certificate", lambda e: e["transferred_profile"][
                "certificate"].update(strategy_hash="sha256:" + "0" * 64),
             "certificate does not match"),
            ("duplicate node", lambda e: e["nodes"].append(node15(e)),
             "duplicate or unknown"),
            ("unknown node", lambda e: e["nodes"].append(
                {**node15(e), "node": 999}), "duplicate or unknown"),
            ("repeated rule", lambda e: node15(e)["category_rules"].append(
                node15(e)["category_rules"][0]), "repeats a category rule"),
        )
        for label, mutate, message in cases:
            with self.subTest(label), self.assertRaisesRegex(ValueError, message):
                certification_with(mutate)

    def test_action_map_may_merge_or_skip_target_actions(self) -> None:
        candidate = {"rules": [{"action_scores": {"0": 1, "1": 0, "2": 0}}],
                     "legal_actions": [0, 1, 2]}
        mapped = _map_candidate_actions(candidate, {0: 2, 1: 2, 2: 0}, {0, 1, 2})
        self.assertEqual(mapped["legal_actions"], [0, 1, 2])
        self.assertEqual(mapped["rules"][0]["action_scores"],
                         {"0": 0, "1": 0, "2": 1})

    def test_committed_report_matches_the_generator(self) -> None:
        committed = json.loads(
            matched_fit_transfer.REPORT_PATH.read_text(encoding="utf-8")
        )
        assert_same_report(self, json.loads(json.dumps(evaluate())), committed)

    def test_incompatible_tree_sizing_is_rejected(self) -> None:
        source, target, _ = profiles()
        target["tree"]["raise_fractions"] = [0.5]
        with self.assertRaisesRegex(MappingResolutionError,
                                    "game_sizing_differs_from_tree"):
            resolve_node_mapping(source, target, strategy="identity-node-id")
        source, target, _ = profiles()
        target["game_context"]["stack"] = 0
        with self.assertRaisesRegex(MappingResolutionError, "target_stack_invalid"):
            resolve_node_mapping(source, target, strategy="identity-node-id")


if __name__ == "__main__":
    unittest.main()
