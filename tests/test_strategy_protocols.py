"""Offline contract and oracle tests for composed multi-street protocols (#610)."""

from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.strategy_protocols.adapter import load_protocol, write_json
from research.strategy_protocols.cli import main as cli_main
from research.strategy_protocols.domain import (
    EVALUATION_SCHEMA,
    ORACLE_DEALS,
    PARETO_SCHEMA,
    PROTOCOL_SCHEMA,
    ProtocolError,
    analyze_reach,
    build_oracle_protocol,
    build_pareto_report,
    default_oracle_policy,
    encode_oracle_policy,
    evaluate_policy_root,
    evaluate_protocol,
    iter_oracle_nodes,
    plo4_bounded_status,
    resolve_action,
    seal_protocol,
    verify_pareto_report,
    verify_protocol,
)


def _hero_all_rules() -> dict:
    rules = {}
    for node in iter_oracle_nodes():
        if node.kind != "decision" or node.actor != 0:
            continue
        if node.legal[0] == "check":
            rules[(node.actor, node.street, node.history)] = [{
                "feature": "private.rank_bucket", "operator": "ge",
                "threshold": 2, "action": "bet",
            }]
        else:
            rules[(node.actor, node.street, node.history)] = [{
                "feature": "private.rank_bucket", "operator": "ge",
                "threshold": 1, "action": "call",
            }]
    return rules


def _constant_policy(decision) -> dict:
    policy = {}
    for node in iter_oracle_nodes():
        if node.kind != "decision":
            continue
        for card in range(3):
            key = (node.actor, card, node.street, node.history)
            chosen = decision(node, card)
            policy[key] = {action: float(action == chosen) for action in node.legal}
    return policy


class ProtocolTests(unittest.TestCase):
    def test_protocol_is_deterministic_precedence_and_fallback(self) -> None:
        root_stage = "seat0_s0_root"
        rules = {((0, 0, ())): [
            {"feature": "private.rank_bucket", "operator": "ge", "threshold": 1, "action": "check"},
            {"feature": "private.rank_bucket", "operator": "eq", "threshold": 2, "action": "bet"},
        ]}
        raw = build_oracle_protocol("precedence", rules)
        protocol = verify_protocol(raw)
        features = {"private.rank_bucket": 2.0, "public.street": 0.0}
        first = resolve_action(protocol, root_stage, features)
        second = resolve_action(protocol, root_stage, features)
        self.assertEqual(first, second)
        self.assertEqual(first.decision, "rule")
        self.assertEqual(first.action, "check")
        self.assertEqual(first.rule_precedence, 0)
        low = resolve_action(protocol, root_stage, {"private.rank_bucket": 0.0})
        self.assertEqual(low.decision, "fallback_source")
        self.assertIsNone(low.action)
        # Missing feature used by a rule must fail closed.
        with self.assertRaises(ProtocolError):
            resolve_action(protocol, root_stage, {"public.street": 0.0})

        action_fallback = build_oracle_protocol(
            "action-fallback",
            fallbacks_by_stage={((0, 0, ())): {"kind": "action", "action": "check"}},
        )
        protocol_fb = verify_protocol(action_fallback)
        resolved = resolve_action(protocol_fb, root_stage,
                                  {"private.rank_bucket": 0.0})
        self.assertEqual(resolved.decision, "fallback_action")
        self.assertEqual(resolved.action, "check")

    def test_validation_rejects_hidden_future_stale_tree_and_unsupported(self) -> None:
        rules = {((0, 0, ())): [{
            "feature": "opponent.card", "operator": "eq", "threshold": 1,
            "action": "bet",
        }]}
        with self.assertRaisesRegex(ProtocolError, "hidden/future"):
            verify_protocol(build_oracle_protocol("hidden", rules))
        rules = {((0, 0, ())): [{
            "feature": "future.board_card", "operator": "eq", "threshold": 1,
            "action": "bet",
        }]}
        with self.assertRaisesRegex(ProtocolError, "hidden/future"):
            verify_protocol(build_oracle_protocol("future", rules))

        valid = build_oracle_protocol("valid")
        stale = copy.deepcopy(valid)
        bundle_id = next(iter(stale["rule_bundles"]))
        stale["rule_bundles"][bundle_id]["content"]["rules"].append({
            "precedence": 0, "feature": "private.rank_bucket",
            "operator": "ge", "threshold": 2, "action": "bet",
        })
        stale = seal_protocol(stale)
        with self.assertRaisesRegex(ProtocolError, "digest mismatch"):
            verify_protocol(stale)

        tree = copy.deepcopy(valid)
        target = next(stage for stage in tree["stages"]
                      if stage["stage_id"] != tree["initial_stage"])
        target["context"]["game_tree_hash"] = "sha256:" + "a" * 64
        tree = seal_protocol(tree)
        with self.assertRaisesRegex(ProtocolError, "mismatched game tree"):
            verify_protocol(tree)

        unsupported = copy.deepcopy(valid)
        unsupported["stages"][0]["context"]["variant_id"] = 5
        unsupported = seal_protocol(unsupported)
        with self.assertRaisesRegex(ProtocolError, "unsupported"):
            verify_protocol(unsupported)

        multiway = copy.deepcopy(valid)
        multiway["stages"][0]["context"]["seat_count"] = 3
        multiway = seal_protocol(multiway)
        with self.assertRaisesRegex(ProtocolError, "heads-up"):
            verify_protocol(multiway)

        illegal_map = copy.deepcopy(valid)
        illegal_map["stages"][0]["action_map"]["bet"] = "bet:99bb"
        illegal_map = seal_protocol(illegal_map)
        with self.assertRaisesRegex(ProtocolError, "illegal action"):
            verify_protocol(illegal_map)

        tampered = copy.deepcopy(valid)
        tampered["protocol_id"] = "changed"
        with self.assertRaisesRegex(ProtocolError, "digest mismatch"):
            verify_protocol(tampered)

    def test_exact_oracle_root_values_and_zero_reach(self) -> None:
        root = evaluate_policy_root(_constant_policy(
            lambda node, card: "check" if node.legal[0] == "check" else "fold"))
        self.assertAlmostEqual(root, 0.0, places=12)
        all_bet_fold = default_oracle_policy()
        for card in range(3):
            all_bet_fold[(0, card, 0, ())] = {"check": 0.0, "bet:1bb": 1.0}
            all_bet_fold[(1, card, 0, ("bet:1bb",))] = {"fold": 1.0, "call": 0.0}
        self.assertAlmostEqual(evaluate_policy_root(all_bet_fold), 1.0, places=12)
        check_bet_fold = default_oracle_policy()
        for card in range(3):
            check_bet_fold[(0, card, 0, ())] = {"check": 1.0, "bet:1bb": 0.0}
            check_bet_fold[(1, card, 0, ("check",))] = {
                "check": 0.0, "bet:1bb": 1.0}
            check_bet_fold[(0, card, 0, ("check", "bet:1bb"))] = {
                "fold": 1.0, "call": 0.0}
        self.assertAlmostEqual(evaluate_policy_root(check_bet_fold), -1.0, places=12)

        source = default_oracle_policy()
        first = evaluate_policy_root(source)
        second = evaluate_policy_root(default_oracle_policy())
        self.assertEqual(first, second)
        self.assertAlmostEqual(first, 0.3017529166666666, places=12)

        no_opponent_bet = copy.deepcopy(source)
        for node in iter_oracle_nodes():
            if node.kind == "decision" and node.actor == 1 and node.legal[0] == "check":
                for card in range(3):
                    no_opponent_bet[(1, card, node.street, node.history)] = {
                        node.legal[0]: 1.0, node.legal[1]: 0.0}
        reach = analyze_reach(no_opponent_bet)
        self.assertGreater(reach.zero_reach_nodes, 0)
        self.assertEqual(len(reach.info_reach), 48)
        self.assertTrue(any(value == 0.0 for value in reach.info_reach.values()))

    def test_composed_root_range_and_frozen_local_counterexample(self) -> None:
        source = default_oracle_policy()
        protocol = verify_protocol(build_oracle_protocol(
            "all-streets", _hero_all_rules()))
        report = evaluate_protocol(protocol, source)
        self.assertEqual(report["schema"], EVALUATION_SCHEMA)
        self.assertEqual(report["protocol_sha256"], protocol.protocol_sha256)
        composed = report["composed"]
        self.assertTrue(composed["complete"])
        self.assertEqual(composed["coverage_of_positive_reach_hero_infosets"], 1.0)
        self.assertAlmostEqual(composed["root_ev"], 0.43110833333333326, places=12)
        self.assertLess(composed["root_loss_vs_source"], 0.0)
        local = composed["naive_frozen_local_loss"]
        self.assertTrue(local["counterexample_detected"])
        self.assertGreater(abs(local["root_loss_minus_naive_sum"]), 1e-6)
        reach = composed["reach"]
        self.assertEqual(reach["opponent_policy"], "fixed_source_policy")
        self.assertGreater(reach["max_range_total_variation"], 0.1)
        self.assertEqual(reach["source_positive_candidate_zero_nodes"], 0)
        ablations = {item["name"]: item for item in report["ablations"]}
        self.assertEqual(set(ablations), {
            "reference", "first_street_only", "second_street_only",
            "all_supported_streets"})
        self.assertAlmostEqual(ablations["reference"]["root_ev"],
                               report["source_root_ev"], places=12)
        self.assertEqual(ablations["reference"]["root_loss_vs_source"], 0.0)
        self.assertEqual(ablations["reference"]["decision_counts"]["rule"], 0)
        expected = {
            "reference": (0.3017529166666666, 0.0, 0, 48, 48, 0.0, 0),
            "first_street_only": (0.3555479166666666, -0.05379499999999998,
                                  3, 45, 43, 0.5387205387205387, 4),
            "second_street_only": (0.3594416666666665, -0.0576887499999999,
                                   9, 39, 45, 0.31291691934505755, 12),
            "all_supported_streets": (0.43110833333333326, -0.12935541666666667,
                                      12, 36, 42, 0.5387205387205387, 16),
        }
        for name, (root_ev, loss, rules, fallback, positive_infosets,
                   max_range_drift, complexity) in expected.items():
            arm = ablations[name]
            self.assertAlmostEqual(arm["root_ev"], root_ev, places=12)
            self.assertAlmostEqual(arm["root_loss_vs_source"], loss, places=12)
            self.assertEqual(arm["decision_counts"]["rule"], rules)
            self.assertEqual(arm["decision_counts"]["fallback_source"], fallback)
            self.assertEqual(arm["reach"]["positive_infosets"], positive_infosets)
            self.assertAlmostEqual(arm["reach"]["max_range_total_variation"],
                                   max_range_drift, places=12)
            self.assertEqual(arm["complexity"]["total_rule_units"], complexity)
        self.assertNotAlmostEqual(
            ablations["second_street_only"]["root_loss_vs_source"], 0.0)
        self.assertNotAlmostEqual(
            ablations["second_street_only"]["root_loss_vs_source"],
            ablations["first_street_only"]["root_loss_vs_source"])
        self.assertEqual(ablations["second_street_only"]["complexity"]["stages"], 16)
        self.assertEqual(ablations["second_street_only"]["complexity"]["fallback_source_stages"], 16)

        # Pin the original ablation digest schema: min_street is omitted when
        # it is not active, so existing first/all-street digests stay stable.
        legacy_digests = {
            "first_street_only": "sha256:5d71ee23c83eebb8df8ce9aa166d128b4ceee035b1f1b41c3f083f33f2b3d983",
            "all_supported_streets": "sha256:f72a00d3c58925e6549135e3c2a9ce653e58acacac59d7f19e33deb6e1c196a5",
        }
        for name, digest in legacy_digests.items():
            self.assertEqual(ablations[name]["variant_sha256"], digest)

    def test_partial_abstention_and_fallback_policies(self) -> None:
        source = default_oracle_policy()
        rules = {((0, 0, ())): [{
            "feature": "private.rank_bucket", "operator": "ge",
            "threshold": 2, "action": "bet",
        }]}
        fallback = build_oracle_protocol(
            "abstain-root", rules,
            fallbacks_by_stage={((0, 0, ())): {"kind": "abstain"}},
        )
        report = evaluate_protocol(verify_protocol(fallback), source)
        composed = report["composed"]
        self.assertFalse(composed["complete"])
        self.assertIsNone(composed["root_ev"])
        self.assertIsNone(composed["root_loss_vs_source"])
        self.assertGreater(composed["coverage_of_positive_reach_hero_infosets"], 0.0)
        self.assertLess(composed["coverage_of_positive_reach_hero_infosets"], 1.0)
        self.assertGreater(composed["decision_counts"]["abstain"], 0)
        self.assertTrue(composed["abstain_infosets"])

        partial = verify_protocol(build_oracle_protocol(
            "partial-rules", rules))
        partial_report = evaluate_protocol(partial, source)
        self.assertTrue(partial_report["composed"]["complete"])
        self.assertEqual(
            partial_report["composed"]["coverage_of_positive_reach_hero_infosets"],
            1.0)
        self.assertGreater(
            partial_report["composed"]["decision_counts"]["fallback_source"], 0)

        action_fallback = verify_protocol(build_oracle_protocol(
            "fallback-action",
            fallbacks_by_stage={((0, 0, ())): {"kind": "action", "action": "check"}},
        ))
        fb_report = evaluate_protocol(action_fallback, source)
        self.assertTrue(fb_report["composed"]["complete"])
        self.assertIsNotNone(fb_report["composed"]["root_ev"])

    def test_plo4_status_pareto_manifest_and_digest(self) -> None:
        status = plo4_bounded_status()
        self.assertEqual(status["status"], "unsupported")
        self.assertEqual(status["context"]["variant_id"], 4)
        self.assertEqual(status["context"]["board_card_count"], 4)
        self.assertEqual(status["numeric_claims"], [])
        self.assertEqual(len(status["missing_inputs"]), 5)
        self.assertIn("legal river-card chance manifest conditioned on board and both private hands",
                      status["missing_inputs"])
        self.assertNotIn("root_ev", status)
        self.assertEqual(status["independent_evaluation"]["status"], "unsupported")
        self.assertEqual(status["reach_diagnostics"]["status"], "unsupported")

        report = build_pareto_report()
        self.assertEqual(report["schema"], PARETO_SCHEMA)
        verify_pareto_report(report)
        self.assertEqual(report["plo4_bounded"]["status"], "unsupported")
        split = report["split"]
        train = {tuple(deal) for deal in split["train_deals"]}
        heldout = {tuple(deal) for deal in split["heldout_deals"]}
        self.assertEqual(train & heldout, set())
        self.assertEqual(train | heldout, set(ORACLE_DEALS))
        candidates = report["candidates"]
        self.assertGreaterEqual(len(candidates), 4)
        for candidate in candidates:
            self.assertIn("total_rule_units", candidate["complexity"])
            self.assertIsNotNone(candidate["full_root_loss_vs_source"])
            self.assertIsNotNone(candidate["train_root_loss_vs_source"])
            self.assertIsNotNone(candidate["heldout_root_loss_vs_source"])
        self.assertTrue(report["pareto_frontier_candidate_ids"])
        tampered = copy.deepcopy(report)
        tampered["candidates"][0]["full_root_loss_vs_source"] = -99.0
        with self.assertRaisesRegex(ProtocolError, "digest mismatch"):
            verify_pareto_report(tampered)

        schema_root = Path(__file__).resolve().parents[1] / "research" / "strategy_protocols"
        for name in ("protocol.schema.json", "evaluation.schema.json"):
            parsed = json.loads((schema_root / name).read_text(encoding="utf-8"))
            self.assertEqual(parsed["type"], "object")
        protocol_schema = json.loads(
            (schema_root / "protocol.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(protocol_schema["properties"]["schema"]["const"], PROTOCOL_SCHEMA)

    def test_cli_verify_resolve_evaluate_pareto_and_errors(self) -> None:
        protocol = build_oracle_protocol("cli-protocol", _hero_all_rules())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            protocol_path = root / "protocol.json"
            write_json(protocol, protocol_path)
            source_path = root / "policy.json"
            write_json(encode_oracle_policy(default_oracle_policy()), source_path)
            loaded = load_protocol(protocol_path)
            self.assertEqual(loaded.protocol_sha256, protocol["protocol_sha256"])

            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli_main(["verify", "--protocol", str(protocol_path)]), 0)
            self.assertIn(protocol["protocol_sha256"], out.getvalue())

            out = io.StringIO()
            with redirect_stdout(out):
                code = cli_main([
                    "resolve", "--protocol", str(protocol_path),
                    "--stage", "seat0_s0_root",
                    "--features-json",
                    json.dumps({"private.rank_bucket": 2.0}),
                ])
            self.assertEqual(code, 0)
            resolution = json.loads(out.getvalue())
            self.assertEqual(resolution["action"], "bet:1bb")
            self.assertEqual(resolution["decision"], "rule")

            evaluation_path = root / "evaluation.json"
            self.assertEqual(cli_main([
                "evaluate", "--protocol", str(protocol_path),
                "--source-policy", str(source_path),
                "--output", str(evaluation_path),
            ]), 0)
            evaluation = json.loads(evaluation_path.read_text(encoding="utf-8"))
            self.assertEqual(evaluation["schema"], EVALUATION_SCHEMA)
            self.assertTrue(evaluation["composed"]["complete"])

            pareto_path = root / "pareto.json"
            self.assertEqual(cli_main(["pareto", "--output", str(pareto_path)]), 0)
            pareto = json.loads(pareto_path.read_text(encoding="utf-8"))
            verify_pareto_report(pareto)

            bad_path = root / "bad.json"
            bad = copy.deepcopy(protocol)
            bad["protocol_id"] = "bad"
            write_json(bad, bad_path)
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(cli_main(["verify", "--protocol", str(bad_path)]), 2)
            self.assertIn("digest mismatch", err.getvalue())


if __name__ == "__main__":
    unittest.main()
