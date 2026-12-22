"""Versioned identities and provenance for finite opponent policies.

This module deliberately keeps logical model IDs separate from policy and
behavior hashes. A registry entry is immutable: changing parameters or a
policy requires a new model revision.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

SCHEMA = "pe-555-opponent-model-registry/v1"


def _canonical_json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


@dataclass(frozen=True)
class OpponentModelRecord:
    model_id: str
    revision: str
    opponent_seat: int
    behavioral_policy_hash: str
    full_policy_artifact_hash: str
    parent_policy_hash: str | None
    generation_algorithm: str
    parameters: dict[str, Any]
    requested_perturbation: float | None
    effective_perturbation: float | None
    adjustment_reason: str | None
    range_hashes: tuple[str, ...]
    tree_hash: str
    board: str
    provenance: str

    def __post_init__(self) -> None:
        if not self.model_id or not self.revision or not self.generation_algorithm:
            raise ValueError("model ID, revision, and generation algorithm are required")
        if self.opponent_seat not in (0, 1):
            raise ValueError("opponent seat must be 0 or 1")
        if not self.behavioral_policy_hash or not self.full_policy_artifact_hash:
            raise ValueError("behavior and full-policy hashes are required")
        if not self.tree_hash or not self.board or not self.provenance:
            raise ValueError("tree, board, and provenance are required")
        if not self.range_hashes:
            raise ValueError("ordered range hashes are required")
        for label, amount in (("requested", self.requested_perturbation), ("effective", self.effective_perturbation)):
            if amount is not None and (not math.isfinite(amount) or amount < 0.0):
                raise ValueError(f"{label} perturbation must be finite and nonnegative")
        if self.requested_perturbation != self.effective_perturbation and not self.adjustment_reason:
            raise ValueError("a changed effective perturbation requires an adjustment reason")
        _canonical_json(self.parameters)

    def payload(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "model_id": self.model_id,
            "revision": self.revision,
            "opponent_seat": self.opponent_seat,
            "behavioral_policy_hash": self.behavioral_policy_hash,
            "full_policy_artifact_hash": self.full_policy_artifact_hash,
            "parent_policy_hash": self.parent_policy_hash,
            "generation_algorithm": self.generation_algorithm,
            "parameters": self.parameters,
            "requested_perturbation": self.requested_perturbation,
            "effective_perturbation": self.effective_perturbation,
            "adjustment_reason": self.adjustment_reason,
            "range_hashes": list(self.range_hashes),
            "tree_hash": self.tree_hash,
            "board": self.board,
            "provenance": self.provenance,
        }

    @property
    def record_hash(self) -> str:
        return "sha256:" + hashlib.sha256(_canonical_json(self.payload())).hexdigest()


def validate_registry(records: Iterable[OpponentModelRecord]) -> dict[str, Any]:
    """Reject conflicting definitions of one immutable (ID, revision)."""
    entries: dict[tuple[str, str], OpponentModelRecord] = {}
    for record in records:
        key = (record.model_id, record.revision)
        old = entries.get(key)
        if old is not None and old.record_hash != record.record_hash:
            raise ValueError(f"conflicting immutable opponent model revision: {key[0]}@{key[1]}")
        entries[key] = record
    ordered = [entries[key].payload() | {"record_hash": entries[key].record_hash} for key in sorted(entries)]
    return {"schema": SCHEMA, "records": ordered}


def from_payload(payload: dict[str, Any]) -> OpponentModelRecord:
    if payload.get("schema") != SCHEMA:
        raise ValueError("unsupported opponent model registry schema")
    try:
        return OpponentModelRecord(
            model_id=payload["model_id"], revision=payload["revision"],
            opponent_seat=payload["opponent_seat"],
            behavioral_policy_hash=payload["behavioral_policy_hash"],
            full_policy_artifact_hash=payload["full_policy_artifact_hash"],
            parent_policy_hash=payload.get("parent_policy_hash"),
            generation_algorithm=payload["generation_algorithm"],
            parameters=payload["parameters"],
            requested_perturbation=payload.get("requested_perturbation"),
            effective_perturbation=payload.get("effective_perturbation"),
            adjustment_reason=payload.get("adjustment_reason"),
            range_hashes=tuple(payload["range_hashes"]), tree_hash=payload["tree_hash"],
            board=payload["board"], provenance=payload["provenance"],
        )
    except (KeyError, TypeError) as exc:
        raise ValueError("malformed opponent model registry record") from exc


def resolve_registry_ref(registry: dict[str, Any], reference: dict[str, str]) -> dict[str, Any]:
    """Resolve an explicit downstream (model ID, immutable revision) reference."""
    if registry.get("schema") != SCHEMA:
        raise ValueError("unsupported opponent model registry schema")
    if set(reference) != {"model_id", "revision"} or not all(reference.values()):
        raise ValueError("registry reference requires model_id and revision")
    matches = [record for record in registry.get("records", [])
               if record.get("model_id") == reference["model_id"]
               and record.get("revision") == reference["revision"]]
    if len(matches) != 1:
        raise ValueError("opponent model registry reference must resolve exactly once")
    return matches[0]


def reference_for_policy_hash(registry: dict[str, Any], policy_hash: str) -> dict[str, str]:
    """Return the immutable registry revision for an exact policy artifact."""
    if registry.get("schema") != SCHEMA:
        raise ValueError("unsupported opponent model registry schema")
    matches = [record for record in registry.get("records", [])
               if record.get("full_policy_artifact_hash") == policy_hash]
    if len(matches) != 1:
        raise ValueError("policy hash must resolve to exactly one registry revision")
    return {"model_id": matches[0]["model_id"], "revision": matches[0]["revision"]}

