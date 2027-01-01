"""Offline JSON/file adapters for the strategy knowledge domain."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Mapping

from .domain import (
    Action, BundleError, Context, EvidenceArtifact, KnowledgeInputs, Observation,
    RuleArtifact, SourceProfile, _validate_rule_row_binding, canonical_sha256,
)


INPUT_SCHEMA = "pe-strategy-knowledge-input/v1"
MONKER_DECODER_VERSION = 2


def _require_monker_decoder_version(value: Any, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value != MONKER_DECODER_VERSION:
        raise BundleError(f"{label} is missing decoder_version: 2")


def validate_monker_artifact_provenance(
    report: Mapping[str, Any],
    rows: Sequence[Mapping[str, Any]] | None = None,
) -> None:
    """Reject Monker-derived reports and analysis rows without decoder_version: 2.

    A report is Monker-derived when it is a v7 report, names a Monker source
    artifact, or carries row_encoding_provenance. Its groups and strategy
    analysis summary must then record decoder_version 2. Analysis rows must
    carry decoder_version 2 and cannot appear without a Monker report.
    """
    artifacts = report.get("source_artifacts")
    artifacts = artifacts if isinstance(artifacts, Mapping) else {}
    groups = report.get("groups")
    groups = groups if isinstance(groups, list) else []
    has_group_provenance = any(
        isinstance(group, Mapping) and "row_encoding_provenance" in group
        for group in groups
    )
    monker_report = (
        report.get("schema") == "pe-solution-report/v7"
        or bool(artifacts.get("monker_mkr_sha256"))
        or bool(artifacts.get("monker_tree_sha256"))
        or has_group_provenance
    )
    monker_rows = rows is not None and any(
        isinstance(row, Mapping)
        and ("source_row_encoding" in row or "decoder_version" in row)
        for row in rows
    )
    if not monker_report:
        if monker_rows:
            raise BundleError(
                "Monker-derived analysis rows require a Monker-derived source "
                "report and decoder_version: 2"
            )
        return
    if not groups:
        raise BundleError(
            "Monker-derived report has no groups carrying decoder_version: 2"
        )
    for index, group in enumerate(groups):
        if not isinstance(group, Mapping):
            raise BundleError(
                f"Monker-derived report group {index} is missing decoder_version: 2"
            )
        provenance = group.get("row_encoding_provenance")
        if not isinstance(provenance, Mapping):
            raise BundleError(
                f"Monker-derived report group {index} is missing "
                "row_encoding_provenance with decoder_version: 2"
            )
        _require_monker_decoder_version(
            provenance.get("decoder_version"),
            f"Monker-derived report group {index}",
        )
    summary = report.get("strategy_analysis")
    if isinstance(summary, Mapping):
        _require_monker_decoder_version(
            summary.get("decoder_version"),
            "Monker-derived strategy analysis summary",
        )
    if rows is not None:
        for index, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise BundleError(
                    f"Monker-derived analysis row {index} is missing decoder_version: 2"
                )
            _require_monker_decoder_version(
                row.get("decoder_version"),
                f"Monker-derived analysis row {index}",
            )


def load_inputs(path: str | Path) -> KnowledgeInputs:
    """Read and validate a normalized, self-contained offline input manifest.

    Artifact hashes identify the canonical JSON projection embedded alongside
    each artifact. This makes provenance replayable without network services.
    """
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise BundleError(f"cannot read knowledge input manifest: {error}") from error
    if not isinstance(value, Mapping) or value.get("schema") != INPUT_SCHEMA:
        raise BundleError(f"input manifest must use {INPUT_SCHEMA}")
    try:
        raw_context = value["context"]
        context = Context(
            decision_context_hash=raw_context["decision_context_hash"],
            game_id=int(raw_context["game_id"]), variant_id=int(raw_context["variant_id"]),
            deck_card_count=int(raw_context["deck_card_count"]), street_id=int(raw_context["street_id"]),
            acting_seat=int(raw_context["acting_seat"]), seat_count=int(raw_context["seat_count"]),
            board_card_count=int(raw_context["board_card_count"]), board_mask=int(raw_context["board_mask"], 0)
            if isinstance(raw_context["board_mask"], str) else int(raw_context["board_mask"]),
            legal_actions=tuple(Action(int(a["action_id"]), str(a["descriptor"]))
                                for a in raw_context["legal_actions"]),
            hashes=dict(raw_context["hashes"]),
        )
        raw_source = value["source_profile"]
        source = SourceProfile(
            schema=str(raw_source["schema"]), artifact_sha256=str(raw_source["artifact_sha256"]),
            solution_sha256=str(raw_source["solution_sha256"]),
            decision_context_hash=str(raw_source["decision_context_hash"]),
            weight_kind=str(raw_source["weight_kind"]),
            weight_semantics_status=str(raw_source["weight_semantics_status"]),
            ev_provenance_sha256=raw_source.get("ev_provenance_sha256"),
            ev_units=raw_source.get("ev_units"), rows_expected=int(raw_source["rows_expected"]),
            rows_read=int(raw_source["rows_read"]), rows_positive_reach=int(raw_source["rows_positive_reach"]),
            rows_zero_reach=int(raw_source["rows_zero_reach"]), rows_with_ev=int(raw_source["rows_with_ev"]),
            reach_weight_sum=float(raw_source["reach_weight_sum"]),
            actions=tuple(Action(int(a["action_id"]), str(a["descriptor"])) for a in raw_source["actions"]),
            action_weighted_probability=tuple(raw_source["action_weighted_probability"]),
            reported_mean_regret=raw_source.get("reported_mean_regret"),
            source_truth_claim=str(raw_source["source_truth_claim"]),
        )
        raw_rules = value["validated_rule"]
        if not isinstance(raw_rules.get("complete"), bool):
            raise BundleError("validated rule completeness must be a JSON boolean")
        rules = RuleArtifact(
            schema=str(raw_rules["schema"]), artifact_sha256=str(raw_rules["artifact_sha256"]),
            decision_context_hash=str(raw_rules["decision_context_hash"]), status=str(raw_rules["status"]),
            complete=raw_rules["complete"], action_count=int(raw_rules["action_count"]),
            feature_dimensions=int(raw_rules["feature_dimensions"]), rows_read=int(raw_rules["rows_read"]),
            source_rows_sha256=raw_rules.get("source_rows_sha256"),
            ev_provenance_sha256=raw_rules.get("ev_provenance_sha256"), ev_units=raw_rules.get("ev_units"),
            rules=tuple(raw_rules.get("rules", [])), exceptions=tuple(raw_rules.get("exceptions", [])),
            fallback=dict(raw_rules["fallback"]), report_claims=tuple(raw_rules.get("report_claims", [])),
        )
        observations = tuple(Observation(
            evidence_id=str(row["evidence_id"]), row_index=int(row["row_index"]),
            hand_mask=int(row["hand_mask"], 0) if isinstance(row["hand_mask"], str) else int(row["hand_mask"]),
            reach_weight=float(row["reach_weight"]),
            action_probabilities=tuple(float(x) for x in row["action_probabilities"]),
            conditional_action_ev=tuple(None if x is None else float(x) for x in row["conditional_action_ev"]),
        ) for row in value["observations"])
        artifacts = tuple(EvidenceArtifact(
            artifact_id=str(item["artifact_id"]), kind=str(item["kind"]), schema=str(item["schema"]),
            sha256=str(item["sha256"]), content=dict(item["content"]),
        ) for item in value["artifacts"])
        for artifact in artifacts:
            if canonical_sha256(artifact.content) != artifact.sha256:
                raise BundleError(f"artifact {artifact.artifact_id} content digest mismatch")
        by_id = {artifact.artifact_id: artifact for artifact in artifacts}
        if by_id.get("source_profile", None) is None or by_id["source_profile"].sha256 != source.artifact_sha256:
            raise BundleError("source report digest does not match its provenance artifact")
        if by_id.get("validated_rule", None) is None or by_id["validated_rule"].sha256 != rules.artifact_sha256:
            raise BundleError("rule report digest does not match its provenance artifact")
        normalized_rows = [{"evidence_id": o.evidence_id, "row_index": o.row_index,
             "hand_mask": f"0x{o.hand_mask:016x}", "reach_weight": o.reach_weight,
             "action_probabilities": list(o.action_probabilities),
             "conditional_action_ev": list(o.conditional_action_ev)} for o in observations
        ]
        _validate_rule_row_binding(
            [{"artifact_id": artifact.artifact_id, "sha256": artifact.sha256,
              "content": artifact.content} for artifact in artifacts],
            normalized_rows, rules.source_rows_sha256,
        )
        return KnowledgeInputs(
            context=context, source=source, rules=rules, observations=observations,
            artifacts=artifacts, feature_schema_revision=str(value["feature_schema_revision"]),
            holdout_description=str(value["holdout_description"]),
            guarantee_scope=dict(value["guarantee_scope"]),
        )
    except BundleError:
        raise
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise BundleError(f"input manifest fields are malformed: {error}") from error


def load_native_inputs(
    source_report_path: str | Path, analysis_rows_path: str | Path,
    rule_report_path: str | Path, rule_rows_path: str | Path, *,
    feature_schema_revision: str, holdout_description: str = "not_declared",
) -> KnowledgeInputs:
    try:
        return _load_native_inputs(
            source_report_path, analysis_rows_path, rule_report_path, rule_rows_path,
            feature_schema_revision=feature_schema_revision,
            holdout_description=holdout_description,
        )
    except BundleError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError,
            ValueError, OverflowError, AttributeError, IndexError) as error:
        raise BundleError(f"native solver inputs are malformed: {error}") from error


def _load_native_inputs(
    source_report_path: str | Path, analysis_rows_path: str | Path,
    rule_report_path: str | Path, rule_rows_path: str | Path, *,
    feature_schema_revision: str, holdout_description: str,
) -> KnowledgeInputs:
    """Project native versioned solver and rule outputs into domain values.

    This adapter accepts only concrete PLO4 rows. It retains the full JSONL
    records (including uncertainty fields) and the exact rule CSV bytes, while
    the pure domain layer verifies all normalized metrics and bindings.
    """
    def read_json(path: str | Path, label: str) -> tuple[dict[str, Any], bytes]:
        try:
            raw = Path(path).read_bytes()
            value = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise BundleError(f"cannot read {label}: {error}") from error
        if not isinstance(value, dict):
            raise BundleError(f"{label} must be a JSON object")
        return value, raw

    source_report, _source_bytes = read_json(source_report_path, "native solution report")
    rule_report, _rule_bytes = read_json(rule_report_path, "native rule report")
    try:
        raw_rows = Path(analysis_rows_path).read_bytes()
        rows_text = raw_rows.decode("utf-8")
        row_values = [json.loads(line) for line in rows_text.splitlines() if line.strip()]
        raw_rule_rows = Path(rule_rows_path).read_bytes()
        rule_rows_text = raw_rule_rows.decode("utf-8")
        validate_monker_artifact_provenance(source_report, row_values)
        if source_report.get("schema") not in {
                "pe-solution-report/v9", "pe-solution-report/v10"}:
            raise BundleError("native solution report must use pe-solution-report/v9 or v10")
        summary = source_report["strategy_analysis"]
        if summary.get("schema") != "pe-strategy-analysis-summary/v1":
            raise BundleError("native report has no supported strategy analysis summary")
        if rule_report.get("schema") != "pe-strategy-rules/v1":
            raise BundleError("native rule report must use pe-strategy-rules/v1")
    except BundleError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise BundleError(f"cannot read native analysis rows: {error}") from error
    if not row_values or any(not isinstance(row, dict) for row in row_values):
        raise BundleError("native analysis JSONL contains no valid rows")
    first = row_values[0]
    decision_context = first.get("decision_context")
    if not isinstance(decision_context, dict) or decision_context.get("schema") != "pe-strategy-context/v1":
        raise BundleError("native analysis rows do not carry a supported decision context")
    context_hash = decision_context.get("decision_context_hash")
    hashes = decision_context.get("hashes")
    if not isinstance(hashes, dict) or hashes.get("frozen_policy") != summary.get("source_sha256"):
        raise BundleError("native source digest does not match the frozen context policy")
    action_rows = first.get("action_probabilities")
    if not isinstance(action_rows, list) or not action_rows:
        raise BundleError("native analysis row has no semantic action descriptors")
    action_descriptors = [item.get("action") for item in action_rows if isinstance(item, dict)]
    if len(action_descriptors) != len(action_rows) or len(set(action_descriptors)) != len(action_descriptors):
        raise BundleError("native action descriptors are missing or duplicated")
    actions = tuple(Action(index, descriptor) for index, descriptor in enumerate(action_descriptors))
    if len(actions) != decision_context.get("legal_action_count"):
        raise BundleError("native action descriptors do not match the context action count")
    context = Context(
        decision_context_hash=str(context_hash), game_id=int(decision_context["game_id"]),
        variant_id=int(decision_context["variant_id"]),
        deck_card_count=int(decision_context["deck_card_count"]),
        street_id=int(decision_context["street_id"]),
        acting_seat=int(decision_context["acting_seat"]),
        seat_count=int(decision_context["seat_count"]),
        board_card_count=int(decision_context["board_card_count"]),
        board_mask=int(decision_context["board_mask"], 0), legal_actions=actions,
        hashes={str(key): str(value) for key, value in hashes.items()},
    )
    observations: list[Observation] = []
    hand_mapping_hash = first.get("hand_mapping_sha256")
    weight_provenance_hash = first.get("weight_provenance_sha256")
    for row_index, row in enumerate(row_values):
        if (row.get("schema") != "pe-strategy-analysis-row/v1" or
                row.get("decision_context") != decision_context or
                row.get("ordinal") != row_index or
                row.get("source_sha256") != summary.get("source_sha256")):
            raise BundleError("native analysis rows mix contexts or have missing ordinals")
        if row.get("hand_mapping") != "concrete_mask" or row.get("hand_card_count") != 4:
            raise BundleError("native analysis rows are not concrete PLO4 combos")
        if row.get("weight_kind") == "unit_fallback_unverified" or row.get("weight_semantics_status") == "synthetic_unverified_fallback":
            raise BundleError("native analysis rows use synthetic unit weights")
        if (row.get("weight_kind") != summary.get("weight_kind") or
                row.get("weight_semantics_status") != summary.get("weight_semantics_status")):
            raise BundleError("native report and JSONL weight provenance differ")
        if (row.get("hand_mapping_sha256") != hand_mapping_hash or
                row.get("weight_provenance_sha256") != weight_provenance_hash):
            raise BundleError("native analysis rows disagree on mapping or weight provenance")
        vector = row.get("action_probabilities")
        if (not isinstance(vector, list) or
                any(not isinstance(item, dict) for item in vector) or
                [item.get("action") for item in vector] != action_descriptors):
            raise BundleError("native analysis rows do not preserve ordered action semantics")
        has_ev = row.get("conditional_action_ev_available") is True
        if row.get("conditional_action_ev_available") not in (True, False):
            raise BundleError("native analysis row has an invalid conditional EV status")
        probabilities = tuple(float(item["probability"]) for item in vector)
        evs = tuple(float(item["conditional_action_ev"]) for item in vector) if has_ev else tuple(None for _ in vector)
        if has_ev and any("conditional_action_ev" not in item for item in vector):
            raise BundleError("native analysis row contains a partial conditional EV vector")
        if has_ev and (
                row.get("conditional_action_ev_provenance_sha256") !=
                summary.get("conditional_ev_provenance_sha256") or
                row.get("conditional_action_ev_units") != summary.get("conditional_ev_units")):
            raise BundleError("native row conditional EV provenance differs from the report")
        if not has_ev and any("conditional_action_ev" in item for item in vector):
            raise BundleError("native row marks conditional EV missing but includes EV values")
        for item in vector:
            if "standard_error" in item:
                error = item["standard_error"]
                if (isinstance(error, bool) or not isinstance(error, (int, float)) or
                        not math.isfinite(float(error)) or float(error) < 0.0):
                    raise BundleError("native action uncertainty must be finite and nonnegative")
        observations.append(Observation(
            evidence_id=f"{context_hash}:{row_index}", row_index=row_index,
            hand_mask=int(row["hand_id"], 0), reach_weight=float(row["reach_weight"]),
            action_probabilities=probabilities, conditional_action_ev=evs,
        ))
    coverage = summary["coverage"]
    ev_summary = coverage["conditional_ev"]
    summary_actions = summary["actions"]
    if [item.get("action") for item in summary_actions] != action_descriptors:
        raise BundleError("native report and JSONL action vocabularies differ")
    source_content = source_report
    rule_content = rule_report
    rule_context = rule_report["context"]
    source_rows_hash = rule_report.get("source_rows_sha256")
    actual_rule_rows_hash = "sha256:" + hashlib.sha256(raw_rule_rows).hexdigest()
    if not source_rows_hash or source_rows_hash != actual_rule_rows_hash:
        raise BundleError("native rule report does not match the supplied rule CSV digest")
    if (rule_context.get("decision_context_hash") != context_hash or
            rule_context.get("acting_seat") != context.acting_seat or
            rule_context.get("legal_action_count") != len(actions) or
            int(rule_context.get("board_mask"), 0) != context.board_mask or
            rule_context.get("ordered_history_hash") != hashes.get("ordered_history")):
        raise BundleError("native rule report context does not match the solver rows")
    rule_actions_count = int(rule_context["legal_action_count"])
    application = rule_report.get("application", {})
    candidates = rule_report.get("candidates", [])
    rules = tuple(item for item in candidates if isinstance(item, dict) and item.get("qualifies") is True)
    rule_ev = rule_report.get("conditional_ev", {})
    report_claims = tuple({key: application.get(key) for key in (
        "rows_total", "rows_covered", "rows_uncovered", "reach_weight_total",
        "reach_weight_covered", "conditional_ev_rule_loss_weighted",
        "conditional_ev_source_delta_weighted", "conditional_ev_rule_metrics_defined",
    )})
    source_artifact = EvidenceArtifact(
        "source_profile", "source_report", str(source_report["schema"]),
        canonical_sha256(source_content), source_content,
    )
    rule_artifact = EvidenceArtifact(
        "validated_rule", "rule_report", str(rule_report["schema"]),
        canonical_sha256(rule_content), rule_content,
    )
    normalized_rows = [{
        "evidence_id": item.evidence_id, "row_index": item.row_index,
        "hand_mask": f"0x{item.hand_mask:016x}", "reach_weight": item.reach_weight,
        "action_probabilities": list(item.action_probabilities),
        "conditional_action_ev": list(item.conditional_action_ev),
    } for item in observations]
    row_projection = {"observations": normalized_rows}
    strategy_rows = EvidenceArtifact(
        "strategy_rows", "strategy_rows", "pe-strategy-rule-rows/v1",
        canonical_sha256(row_projection), row_projection,
    )
    csv_content = {
        "schema": "pe-strategy-rule-source/v1", "raw_utf8": rule_rows_text,
        "source_bytes_sha256": actual_rule_rows_hash,
        "normalized_strategy_rows_sha256": strategy_rows.sha256,
    }
    raw_rule_artifact = EvidenceArtifact(
        "rule_rows_csv", "rule_rows_source", "pe-strategy-rule-rows/v1",
        canonical_sha256(csv_content), csv_content,
    )
    raw_analysis_content = {
        "schema": "pe-strategy-analysis-row/v1", "source_bytes_sha256": "sha256:" + hashlib.sha256(raw_rows).hexdigest(),
        "rows": row_values,
    }
    analysis_artifact = EvidenceArtifact(
        "strategy_analysis_rows", "strategy_analysis_rows", "pe-strategy-analysis-row/v1",
        canonical_sha256(raw_analysis_content), raw_analysis_content,
    )
    source = SourceProfile(
        schema=str(source_report["schema"]), artifact_sha256=source_artifact.sha256,
        solution_sha256=str(summary["source_sha256"]), decision_context_hash=str(context_hash),
        weight_kind=str(summary["weight_kind"]),
        weight_semantics_status=str(summary["weight_semantics_status"]),
        ev_provenance_sha256=summary.get("conditional_ev_provenance_sha256"),
        ev_units=summary.get("conditional_ev_units"),
        rows_expected=int(coverage["rows_expected"]), rows_read=int(coverage["rows_read"]),
        rows_positive_reach=int(coverage["rows_positive_reach"]),
        rows_zero_reach=int(coverage["rows_zero_reach"]),
        rows_with_ev=int(ev_summary["rows_with_ev"]),
        reach_weight_sum=float(coverage["reach_weight_sum"]), actions=actions,
        action_weighted_probability=tuple(item.get("weighted_probability") for item in summary_actions),
        reported_mean_regret=summary.get("complete_ev", {}).get("mean_regret"),
        source_truth_claim=("native solver export; weight semantics and context identity are "
                            "preserved with their reported verification status"),
    )
    rule_values = RuleArtifact(
        schema=str(rule_report["schema"]), artifact_sha256=rule_artifact.sha256,
        decision_context_hash=str(rule_context["decision_context_hash"]),
        status=str(rule_report["status"]), complete=rule_report.get("complete") is True,
        action_count=rule_actions_count,
        feature_dimensions=int(rule_context["feature_dimensions"]),
        rows_read=int(rule_report["rows_read"]), source_rows_sha256=str(source_rows_hash),
        ev_provenance_sha256=rule_ev.get("provenance_hash"),
        ev_units=summary.get("conditional_ev_units"), rules=rules,
        exceptions=(), fallback=dict(application.get("source_policy_fallback_profile", {})),
        report_claims=report_claims,
    )
    artifacts = (source_artifact, rule_artifact, strategy_rows, raw_rule_artifact, analysis_artifact)
    return KnowledgeInputs(
        context=context, source=source, rules=rule_values,
        observations=tuple(observations), artifacts=artifacts,
        feature_schema_revision=feature_schema_revision,
        holdout_description=holdout_description,
        guarantee_scope={"status": "unsupported", "scope": "native source export; independent best-response evidence absent"},
    )


def read_bundle(path: str | Path) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise BundleError(f"cannot read knowledge bundle: {error}") from error
    if not isinstance(value, dict):
        raise BundleError("knowledge bundle root must be a JSON object")
    return value


def write_json(value: Mapping[str, Any], path: str | Path) -> None:
    target = Path(path)
    payload = json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False,
                         allow_nan=False) + "\n"
    target.write_text(payload, encoding="utf-8")
