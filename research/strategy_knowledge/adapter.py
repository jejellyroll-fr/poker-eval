"""Offline JSON/file adapters for the strategy knowledge domain."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from .domain import (
    Action, BundleError, Context, EvidenceArtifact, KnowledgeInputs, Observation,
    RuleArtifact, SourceProfile, canonical_sha256,
)


INPUT_SCHEMA = "pe-strategy-knowledge-input/v1"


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
        row_artifact = by_id.get("strategy_rows")
        if row_artifact is None or row_artifact.sha256 != rules.source_rows_sha256:
            raise BundleError("rule rows digest does not match its provenance artifact")
        if row_artifact.content.get("observations") != [
            {"evidence_id": o.evidence_id, "row_index": o.row_index,
             "hand_mask": f"0x{o.hand_mask:016x}", "reach_weight": o.reach_weight,
             "action_probabilities": list(o.action_probabilities),
             "conditional_action_ev": list(o.conditional_action_ev)} for o in observations
        ]:
            raise BundleError("normalized observations differ from the hashed source rows")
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
