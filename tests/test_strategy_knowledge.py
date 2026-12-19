"""Offline contract tests for the verified strategic knowledge bundle."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.strategy_knowledge.adapter import (
    load_inputs, load_native_inputs, read_bundle,
    validate_monker_artifact_provenance,
)
from research.strategy_knowledge.cli import main
from research.strategy_knowledge.domain import (
    Action, BundleError, Context, EvidenceArtifact, KnowledgeInputs, Observation,
    RuleArtifact, SourceProfile, build_bundle, canonical_sha256, verify_bundle,
)
from research.strategy_knowledge.render import render_pedagogical, render_template


def _digest(number: int) -> str:
    return f"sha256:{number:064x}"


def _inputs() -> KnowledgeInputs:
    context_hash = _digest(1)
    solution_hash = _digest(4)
    actions = (Action(0, "check"), Action(1, "bet:5bb"))
    context = Context(
        decision_context_hash=context_hash, game_id=1, variant_id=4, deck_card_count=52,
        street_id=1, acting_seat=1, seat_count=2, board_card_count=3, board_mask=0x7,
        legal_actions=actions,
        hashes={"frozen_policy": solution_hash, "game_tree": _digest(2), "payoff": _digest(3)},
    )
    observations = (
        Observation("row-a", 0, 0xF0, 2.0, (0.5, 0.5), (10.0, 0.0)),
        Observation("row-b", 1, 0xF00, 0.0, (0.0, 1.0), (None, None)),
        Observation("row-c", 2, 0xF000, 1.0, (1.0, 0.0), (4.0, 2.0)),
    )
    row_projection = {"observations": [
        {"evidence_id": row.evidence_id, "row_index": row.row_index,
         "hand_mask": f"0x{row.hand_mask:016x}", "reach_weight": row.reach_weight,
         "action_probabilities": list(row.action_probabilities),
         "conditional_action_ev": list(row.conditional_action_ev)} for row in observations
    ]}
    source_content = {"schema": "pe-solution-report/v1", "fixture": "frozen PLO4 profile"}
    rule_content = {"schema": "pe-strategy-rules/v1", "fixture": "validated PLO4 rules"}
    row_hash = canonical_sha256(row_projection)
    artifacts = (
        EvidenceArtifact("source_profile", "source_report", "pe-solution-report/v1",
                         canonical_sha256(source_content), source_content),
        EvidenceArtifact("validated_rule", "rule_report", "pe-strategy-rules/v1",
                         canonical_sha256(rule_content), rule_content),
        EvidenceArtifact("strategy_rows", "strategy_rows", "pe-strategy-rule-rows/v1",
                         row_hash, row_projection),
    )
    source = SourceProfile(
        schema="pe-solution-report/v1", artifact_sha256=artifacts[0].sha256,
        solution_sha256=solution_hash, decision_context_hash=context_hash,
        weight_kind="reach", weight_semantics_status="exact", ev_provenance_sha256=_digest(5),
        ev_units="bb", rows_expected=3, rows_read=3, rows_positive_reach=2, rows_zero_reach=1,
        rows_with_ev=2, reach_weight_sum=3.0, actions=actions,
        action_weighted_probability=(2 / 3, 1 / 3), reported_mean_regret=10 / 3,
        source_truth_claim="synthetic fixture; not a claim about a real solver run",
    )
    rules = RuleArtifact(
        schema="pe-strategy-rules/v1", artifact_sha256=artifacts[1].sha256,
        decision_context_hash=context_hash, status="complete", complete=True, action_count=2,
        feature_dimensions=3, rows_read=3, source_rows_sha256=row_hash,
        ev_provenance_sha256=_digest(5), ev_units="bb", rules=({"action_id": 0},),
        exceptions=({"row_index": 2, "reason": "unsupported feature combination"},),
        fallback={"action": "check", "status": "explicit"}, report_claims=(),
    )
    return KnowledgeInputs(context, source, rules, observations, artifacts, "plo4-v1",
                           "synthetic bounded turn fixture", {"status": "bounded_fixture_only"})


class StrategyKnowledgeTests(unittest.TestCase):
    def test_native_plo4_exports_build_a_bound_knowledge_bundle(self) -> None:
        data = _inputs()
        context = {
            "schema": "pe-strategy-context/v1",
            "decision_context_hash": data.context.decision_context_hash,
            "game_id": data.context.game_id, "variant_id": 4, "deck_card_count": 52,
            "street_id": data.context.street_id, "acting_seat": data.context.acting_seat,
            "seat_count": data.context.seat_count, "board_card_count": data.context.board_card_count,
            "board_mask": f"0x{data.context.board_mask:016x}", "legal_action_count": 2,
            "hashes": dict(data.context.hashes),
        }
        context["hashes"]["ordered_history"] = _digest(8)
        source_hash = data.context.hashes["frozen_policy"]
        ev_hash = _digest(5)
        rows = []
        for item in data.observations:
            vector = []
            for index, action in enumerate(data.context.legal_actions):
                cell = {"action": action.descriptor,
                        "probability": item.action_probabilities[index]}
                ev = item.conditional_action_ev[index]
                if ev is not None:
                    cell["conditional_action_ev"] = ev
                    cell["standard_error"] = 0.1
                vector.append(cell)
            rows.append({
                "schema": "pe-strategy-analysis-row/v1", "decision_context": context,
                "context_identity_status": "component_artifacts_verified",
                "source_sha256": source_hash, "hand_mapping_sha256": _digest(6),
                "weight_provenance_sha256": _digest(7), "ordinal": item.row_index,
                "hand_mapping": "concrete_mask", "hand_card_count": 4,
                "hand_id": f"0x{item.hand_mask:016x}", "weight_kind": "realization_reach",
                "weight_semantics_status": "exact_traversal_for_supplied_game_and_context_artifacts_verified",
                "reach_weight": item.reach_weight,
                "conditional_action_ev_available": all(x is not None for x in item.conditional_action_ev),
                "conditional_action_ev_status": ("bound_to_source_context_and_actions"
                                                  if all(x is not None for x in item.conditional_action_ev)
                                                  else "not_provided_for_row"),
                "action_probabilities": vector,
            })
            if all(x is not None for x in item.conditional_action_ev):
                rows[-1]["conditional_action_ev_provenance_sha256"] = ev_hash
                rows[-1]["conditional_action_ev_units"] = "bb"
                rows[-1]["ev_source_digest_verified"] = True
        summary = {
            "schema": "pe-strategy-analysis-summary/v1", "decision_context_hash": context["decision_context_hash"],
            "source_sha256": source_hash, "weight_kind": "realization_reach",
            "weight_semantics_status": "exact_traversal_for_supplied_game_and_context_artifacts_verified",
            "coverage": {"rows_expected": 3, "rows_read": 3, "rows_positive_reach": 2,
                         "rows_zero_reach": 1, "reach_weight_sum": 3.0,
                         "conditional_ev": {"rows_with_ev": 2}},
            "actions": [{"action": "check", "weighted_probability": 2 / 3},
                        {"action": "bet:5bb", "weighted_probability": 1 / 3}],
            "complete_ev": {"mean_regret": 10 / 3},
            "conditional_ev_provenance_sha256": ev_hash, "conditional_ev_units": "bb",
        }
        source_report = {"schema": "pe-solution-report/v9", "strategy_analysis": summary}
        rule_rows = (
            "schema,pe-strategy-rule-rows/v1\n"
            "hand_mask,reach_weight,action_probabilities,conditional_action_ev\n"
            "0x00000000000000f0,2.0,0.5|0.5,10.0|0.0\n"
            "0x0000000000000f00,0.0,0.0|1.0,\n"
            "0x000000000000f000,1.0,1.0|0.0,4.0|2.0\n"
        )
        rule_report = {
            "schema": "pe-strategy-rules/v1", "status": "complete", "complete": True,
            "source_rows_sha256": "sha256:" + hashlib.sha256(rule_rows.encode()).hexdigest(),
            "rows_read": 3, "context": {"decision_context_hash": context["decision_context_hash"],
                "acting_seat": context["acting_seat"], "board_mask": context["board_mask"],
                "ordered_history_hash": context["hashes"]["ordered_history"],
                "legal_action_count": 2, "feature_dimensions": 3},
            "conditional_ev": {"kind": "conditional_action", "provenance_hash": ev_hash},
            "application": {"source_policy_fallback_profile": {"scope": "frozen_source_rows", "complete": True}},
            "candidates": [{"qualifies": True, "predicate": "feature", "dominant_action": 1}],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "source.json"
            analysis_path = root / "analysis.jsonl"
            rule_path = root / "rules.json"
            rows_path = root / "rule_rows.csv"
            source_path.write_text(json.dumps(source_report), encoding="utf-8")
            analysis_path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            rule_path.write_text(json.dumps(rule_report), encoding="utf-8")
            # The report digest binds exact source bytes. Path.write_text uses
            # platform newline translation on Windows, so write the declared
            # LF fixture bytes directly on every host.
            rows_path.write_bytes(rule_rows.encode("utf-8"))
            inputs = load_native_inputs(source_path, analysis_path, rule_path, rows_path,
                                        feature_schema_revision="plo4-v1")
            monker_report = json.loads(json.dumps(source_report))
            monker_report["source_artifacts"] = {
                "monker_tree_sha256": _digest(9),
                "monker_mkr_sha256": _digest(10),
            }
            monker_report["groups"] = [{
                "row_encoding_provenance": {
                    "source_encoding": "byte_quantized",
                    "decoder_version": 2,
                }
            }]
            monker_report["strategy_analysis"]["decoder_version"] = 2
            monker_rows = [dict(row, source_row_encoding="byte_quantized",
                                decoder_version=2) for row in rows]
            monker_source_path = root / "monker-source.json"
            monker_analysis_path = root / "monker-analysis.jsonl"
            monker_source_path.write_text(json.dumps(monker_report), encoding="utf-8")
            monker_analysis_path.write_text(
                "".join(json.dumps(row) + "\n" for row in monker_rows),
                encoding="utf-8")
            load_native_inputs(monker_source_path, monker_analysis_path, rule_path, rows_path,
                               feature_schema_revision="plo4-v1")
            stale_report = json.loads(json.dumps(monker_report))
            stale_report["strategy_analysis"].pop("decoder_version")
            monker_source_path.write_text(json.dumps(stale_report), encoding="utf-8")
            with self.assertRaisesRegex(BundleError, "decoder_version: 2"):
                load_native_inputs(monker_source_path, monker_analysis_path, rule_path,
                                   rows_path, feature_schema_revision="plo4-v1")
            monker_source_path.write_text(json.dumps(monker_report), encoding="utf-8")
            stale_rows = [dict(row) for row in monker_rows]
            stale_rows[0].pop("decoder_version")
            monker_analysis_path.write_text(
                "".join(json.dumps(row) + "\n" for row in stale_rows),
                encoding="utf-8")
            with self.assertRaisesRegex(BundleError, "decoder_version: 2"):
                load_native_inputs(monker_source_path, monker_analysis_path, rule_path,
                                   rows_path, feature_schema_revision="plo4-v1")
            bundle = build_bundle(inputs)
            verify_bundle(bundle)
            native_bundle_path = root / "native-bundle.json"
            self.assertEqual(main([
                "build-native", "--source-report", str(source_path),
                "--analysis-rows", str(analysis_path), "--rule-report", str(rule_path),
                "--rule-rows", str(rows_path), "--feature-schema-revision", "plo4-v1",
                "--output", str(native_bundle_path),
            ]), 0)
            verify_bundle(read_bundle(native_bundle_path))
            retained = next(item for item in bundle["evidence"]["artifacts"]
                            if item["artifact_id"] == "strategy_analysis_rows")
            self.assertEqual(retained["content"]["rows"][0]["action_probabilities"][0]["standard_error"], 0.1)
            abstraction_rows = [dict(row) for row in rows]
            abstraction_rows[0]["hand_mapping"] = "abstraction_key"
            analysis_path.write_text("".join(json.dumps(row) + "\n" for row in abstraction_rows),
                                     encoding="utf-8")
            with self.assertRaisesRegex(BundleError, "not concrete PLO4"):
                load_native_inputs(source_path, analysis_path, rule_path, rows_path,
                                   feature_schema_revision="plo4-v1")
            analysis_path.write_text("".join(json.dumps(row) + "\n" for row in rows),
                                     encoding="utf-8")
            rows_path.write_bytes((rule_rows + "# changed after certification\n").encode("utf-8"))
            with self.assertRaisesRegex(BundleError, "digest"):
                load_native_inputs(source_path, analysis_path, rule_path, rows_path,
                                   feature_schema_revision="plo4-v1")

    def test_monker_derived_artifacts_require_decoder_version_two(self) -> None:
        good_report = {
            "schema": "pe-solution-report/v7",
            "source_artifacts": {
                "monker_tree_sha256": _digest(9),
                "monker_mkr_sha256": _digest(10),
            },
            "groups": [{
                "row_encoding_provenance": {
                    "source_encoding": "byte_quantized",
                    "decoder_version": 2,
                }
            }],
        }
        rows = [{
            "source_row_encoding": "byte_quantized",
            "decoder_version": 2,
        }]
        validate_monker_artifact_provenance(good_report)
        validate_monker_artifact_provenance(good_report, rows)

        cases = []
        missing_provenance = json.loads(json.dumps(good_report))
        missing_provenance["groups"][0].pop("row_encoding_provenance")
        cases.append((missing_provenance, None, "decoder_version: 2"))
        missing_version = json.loads(json.dumps(good_report))
        missing_version["groups"][0]["row_encoding_provenance"].pop(
            "decoder_version"
        )
        cases.append((missing_version, None, "decoder_version: 2"))
        for stale in (1, 3, "2", True, None):
            wrong_version = json.loads(json.dumps(good_report))
            wrong_version["groups"][0]["row_encoding_provenance"][
                "decoder_version"
            ] = stale
            cases.append((wrong_version, None, "decoder_version: 2"))
        cases.append((good_report, [{"source_row_encoding": "byte_quantized"}],
                      "decoder_version: 2"))
        cases.append((good_report, [{"decoder_version": 1}],
                      "decoder_version: 2"))
        cases.append(({"schema": "pe-solution-report/v9"}, rows,
                      "decoder_version: 2"))
        summary_report = json.loads(json.dumps(good_report))
        summary_report["schema"] = "pe-solution-report/v9"
        summary_report["strategy_analysis"] = {
            "schema": "pe-strategy-analysis-summary/v1"
        }
        cases.append((summary_report, rows, "decoder_version: 2"))
        for report, row_values, message in cases:
            with self.assertRaisesRegex(BundleError, message):
                validate_monker_artifact_provenance(report, row_values)

        # Native reports and rows without Monker markers stay accepted.
        validate_monker_artifact_provenance(
            {"schema": "pe-solution-report/v9", "strategy_analysis": {}},
            [{"schema": "pe-strategy-analysis-row/v1"}],
        )

    def test_bounded_plo4_bundle_preserves_caveats_and_recomputes(self) -> None:
        bundle = build_bundle(_inputs())
        verify_bundle(bundle)
        self.assertEqual(bundle["context"]["variant_id"], 4)
        self.assertEqual(bundle["validated_rule"]["exceptions"][0]["reason"],
                         "unsupported feature combination")
        self.assertEqual(bundle["validated_rule"]["unsupported_global_certificate"]["status"],
                         "unsupported")
        self.assertEqual(bundle["metrics"][0]["context_hash"], _digest(1))
        self.assertEqual(bundle["metrics"][10]["value"], 10 / 3)
        self.assertEqual(len(bundle["evidence"]["rows"]), 3)
        self.assertTrue(bundle["examples"]["high_reach"][0]["included_in_weighted_aggregates"])

    def test_context_mismatch_and_invalid_action_fail_closed(self) -> None:
        data = _inputs()
        with self.assertRaises(BundleError):
            build_bundle(replace(data, source=replace(data.source, decision_context_hash=_digest(9))))
        with self.assertRaises(BundleError):
            build_bundle(replace(data, context=replace(data.context,
                legal_actions=(Action(0, "muck"), Action(1, "bet:5bb")))))

    def test_claim_value_and_units_mutations_fail_even_with_resealed_bundle(self) -> None:
        bundle = build_bundle(_inputs())
        bundle["metrics"][0]["value"] += 1
        bundle["evidence"]["claim_ledger"][0]["value"] += 1
        bundle["bundle_sha256"] = None
        bundle["bundle_sha256"] = canonical_sha256(bundle)
        with self.assertRaisesRegex(BundleError, "recomputed row evidence"):
            verify_bundle(bundle)

        bundle = build_bundle(_inputs())
        bundle["metrics"][0]["denominator"] = "all historically enumerated rows"
        bundle["evidence"]["claim_ledger"][0]["denominator"] = "all historically enumerated rows"
        bundle["bundle_sha256"] = None
        bundle["bundle_sha256"] = canonical_sha256(bundle)
        with self.assertRaisesRegex(BundleError, "recomputed row evidence"):
            verify_bundle(bundle)

        bundle = build_bundle(_inputs())
        bundle["metrics"][0]["units"] = "bb"
        bundle["evidence"]["claim_ledger"][0]["units"] = "bb"
        bundle["bundle_sha256"] = None
        bundle["bundle_sha256"] = canonical_sha256(bundle)
        with self.assertRaisesRegex(BundleError, "recomputed row evidence"):
            verify_bundle(bundle)

    def test_digest_tampering_and_unsupported_guarantee_fail(self) -> None:
        bundle = build_bundle(_inputs())
        bundle["validated_rule"]["unsupported_global_certificate"]["status"] = "certified"
        bundle["bundle_sha256"] = None
        bundle["bundle_sha256"] = canonical_sha256(bundle)
        with self.assertRaises(BundleError):
            verify_bundle(bundle)
        bundle = build_bundle(_inputs())
        bundle["context"]["game_id"] = 2
        with self.assertRaisesRegex(BundleError, "digest"):
            verify_bundle(bundle)

    def test_pedagogical_replay_rejects_claims_and_uses_stable_fallback(self) -> None:
        bundle = build_bundle(_inputs())

        class BadReplay:
            def explain(self, **_kwargs: object) -> str:
                return "This proves global exploitability with a 99% guarantee."

        fallback = render_template(bundle)
        self.assertEqual(render_pedagogical(bundle, "one_page_summary", BadReplay()), fallback)
        self.assertEqual(render_pedagogical(bundle, "one_page_summary", None), fallback)

    def test_examples_are_recomputed_and_guarantee_scope_is_bounded(self) -> None:
        bundle = build_bundle(_inputs())
        bundle["examples"]["high_reach"][0]["reach_weight"] = 999
        bundle["bundle_sha256"] = None
        bundle["bundle_sha256"] = canonical_sha256(bundle)
        with self.assertRaisesRegex(BundleError, "example values"):
            verify_bundle(bundle)
        with self.assertRaisesRegex(BundleError, "unverified claims"):
            build_bundle(replace(_inputs(), guarantee_scope={
                "status": "bounded_fixture_only", "global_exploitability": "certified",
            }))

    def test_row_evidence_remains_bound_to_source_artifact(self) -> None:
        bundle = build_bundle(_inputs())
        bundle["evidence"]["rows"][0]["reach_weight"] = 10
        bundle["bundle_sha256"] = None
        bundle["bundle_sha256"] = canonical_sha256(bundle)
        with self.assertRaisesRegex(BundleError, "hashed source artifact"):
            verify_bundle(bundle)

    def test_offline_manifest_build_verify_and_render_cli(self) -> None:
        data = _inputs()
        manifest = {
            "schema": "pe-strategy-knowledge-input/v1",
            "context": {
                "decision_context_hash": data.context.decision_context_hash,
                "game_id": data.context.game_id, "variant_id": data.context.variant_id,
                "deck_card_count": data.context.deck_card_count,
                "street_id": data.context.street_id, "acting_seat": data.context.acting_seat,
                "seat_count": data.context.seat_count, "board_card_count": data.context.board_card_count,
                "board_mask": f"0x{data.context.board_mask:x}",
                "legal_actions": [{"action_id": a.action_id, "descriptor": a.descriptor}
                                  for a in data.context.legal_actions],
                "hashes": dict(data.context.hashes),
            },
            "source_profile": {
                "schema": data.source.schema, "artifact_sha256": data.source.artifact_sha256,
                "solution_sha256": data.source.solution_sha256,
                "decision_context_hash": data.source.decision_context_hash,
                "weight_kind": data.source.weight_kind,
                "weight_semantics_status": data.source.weight_semantics_status,
                "ev_provenance_sha256": data.source.ev_provenance_sha256,
                "ev_units": data.source.ev_units, "rows_expected": data.source.rows_expected,
                "rows_read": data.source.rows_read, "rows_positive_reach": data.source.rows_positive_reach,
                "rows_zero_reach": data.source.rows_zero_reach, "rows_with_ev": data.source.rows_with_ev,
                "reach_weight_sum": data.source.reach_weight_sum,
                "actions": [{"action_id": a.action_id, "descriptor": a.descriptor}
                            for a in data.source.actions],
                "action_weighted_probability": list(data.source.action_weighted_probability),
                "reported_mean_regret": data.source.reported_mean_regret,
                "source_truth_claim": data.source.source_truth_claim,
            },
            "validated_rule": {
                "schema": data.rules.schema, "artifact_sha256": data.rules.artifact_sha256,
                "decision_context_hash": data.rules.decision_context_hash,
                "status": data.rules.status, "complete": data.rules.complete,
                "action_count": data.rules.action_count, "feature_dimensions": data.rules.feature_dimensions,
                "rows_read": data.rules.rows_read, "source_rows_sha256": data.rules.source_rows_sha256,
                "ev_provenance_sha256": data.rules.ev_provenance_sha256, "ev_units": data.rules.ev_units,
                "rules": list(data.rules.rules), "exceptions": list(data.rules.exceptions),
                "fallback": dict(data.rules.fallback), "report_claims": list(data.rules.report_claims),
            },
            "observations": [{
                "evidence_id": row.evidence_id, "row_index": row.row_index,
                "hand_mask": f"0x{row.hand_mask:016x}", "reach_weight": row.reach_weight,
                "action_probabilities": list(row.action_probabilities),
                "conditional_action_ev": list(row.conditional_action_ev),
            } for row in data.observations],
            "artifacts": [{"artifact_id": a.artifact_id, "kind": a.kind, "schema": a.schema,
                           "sha256": a.sha256, "content": dict(a.content)} for a in data.artifacts],
            "feature_schema_revision": data.feature_schema_revision,
            "holdout_description": data.holdout_description,
            "guarantee_scope": dict(data.guarantee_scope),
        }
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "input.json"
            bundle_path = Path(directory) / "bundle.json"
            input_path.write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(load_inputs(input_path).context.variant_id, 4)
            self.assertEqual(main(["build", "--input", str(input_path), "--output", str(bundle_path)]), 0)
            self.assertEqual(main(["verify", "--bundle", str(bundle_path)]), 0)
            self.assertEqual(main(["render", "--bundle", str(bundle_path),
                                   "--profile", "detailed_study_guide"]), 0)


if __name__ == "__main__":
    unittest.main()
