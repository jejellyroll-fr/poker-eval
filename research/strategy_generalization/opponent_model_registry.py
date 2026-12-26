"""Versioned identities and provenance for finite opponent policies.

This module deliberately keeps logical model IDs separate from policy and
behavior hashes. A registry entry is immutable: changing parameters or a
policy requires a new model revision.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from behavioral_policy_identity import seat_policy_identity

SCHEMA = "pe-555-opponent-model-registry/v1"


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


@dataclass(frozen=True)
class OpponentModelRecord:
    model_id: str
    revision: str
    opponent_seat: int
    behavioral_policy_hash: str
    full_policy_artifact_hash: str
    parent_policy_hash: str | None
    generation_algorithm: str
    parameters: Mapping[str, Any]
    requested_perturbation: float | None
    effective_perturbation: float | None
    adjustment_reason: str | None
    range_hashes: tuple[str, ...]
    tree_hash: str
    board: str
    provenance: str

    def __post_init__(self) -> None:
        if not self.model_id or not self.revision or not self.generation_algorithm:
            raise ValueError(
                "model ID, revision, and generation algorithm are required"
            )
        if self.opponent_seat not in (0, 1):
            raise ValueError("opponent seat must be 0 or 1")
        if not self.behavioral_policy_hash or not self.full_policy_artifact_hash:
            raise ValueError("behavior and full-policy hashes are required")
        if not self.tree_hash or not self.board or not self.provenance:
            raise ValueError("tree, board, and provenance are required")
        if not isinstance(self.range_hashes, (tuple, list)) or not self.range_hashes:
            raise ValueError("ordered range hashes are required")
        if not all(isinstance(item, str) and item for item in self.range_hashes):
            raise ValueError("ordered range hashes must be nonempty strings")
        # A caller may supply a list despite the tuple annotation. Freeze it
        # before computing any identity so later caller mutations cannot alter it.
        object.__setattr__(self, "range_hashes", tuple(self.range_hashes))
        for label, amount in (
            ("requested", self.requested_perturbation),
            ("effective", self.effective_perturbation),
        ):
            if amount is not None and (not math.isfinite(amount) or amount < 0.0):
                raise ValueError(f"{label} perturbation must be finite and nonnegative")
        if (
            self.requested_perturbation != self.effective_perturbation
            and not self.adjustment_reason
        ):
            raise ValueError(
                "a changed effective perturbation requires an adjustment reason"
            )
        if not isinstance(self.parameters, Mapping):
            raise TypeError("registry parameters must be an object")
        object.__setattr__(self, "parameters", _freeze(self.parameters))
        _canonical_json(_thaw(self.parameters))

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
            "parameters": _thaw(self.parameters),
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
            raise ValueError(
                f"conflicting immutable opponent model revision: {key[0]}@{key[1]}"
            )
        entries[key] = record
    ordered = [
        entries[key].payload() | {"record_hash": entries[key].record_hash}
        for key in sorted(entries)
    ]
    return {"schema": SCHEMA, "records": ordered}


def from_payload(payload: dict[str, Any]) -> OpponentModelRecord:
    if payload.get("schema") != SCHEMA:
        raise ValueError("unsupported opponent model registry schema")
    try:
        record = OpponentModelRecord(
            model_id=payload["model_id"],
            revision=payload["revision"],
            opponent_seat=payload["opponent_seat"],
            behavioral_policy_hash=payload["behavioral_policy_hash"],
            full_policy_artifact_hash=payload["full_policy_artifact_hash"],
            parent_policy_hash=payload.get("parent_policy_hash"),
            generation_algorithm=payload["generation_algorithm"],
            parameters=payload["parameters"],
            requested_perturbation=payload.get("requested_perturbation"),
            effective_perturbation=payload.get("effective_perturbation"),
            adjustment_reason=payload.get("adjustment_reason"),
            range_hashes=tuple(payload["range_hashes"]),
            tree_hash=payload["tree_hash"],
            board=payload["board"],
            provenance=payload["provenance"],
        )
    except (KeyError, TypeError) as exc:
        raise ValueError("malformed opponent model registry record") from exc
    advertised_hash = payload.get("record_hash")
    if advertised_hash is not None and advertised_hash != record.record_hash:
        raise ValueError("opponent model registry record hash mismatch")
    return record


def _verified_records(
    registry: dict[str, Any],
) -> list[tuple[OpponentModelRecord, dict[str, Any]]]:
    if registry.get("schema") != SCHEMA:
        raise ValueError("unsupported opponent model registry schema")
    records = registry.get("records")
    if not isinstance(records, list):
        raise TypeError("opponent model registry records must be a list")
    # ``from_payload`` also accepts unsealed payloads (round-trips of
    # ``payload()``); a registry entry must carry its seal, or dropping the
    # field would let an edited record resolve.
    if any(
        not isinstance(raw, Mapping) or not raw.get("record_hash") for raw in records
    ):
        raise ValueError("opponent model registry record hash is missing")
    return [(from_payload(raw), raw) for raw in records]


def resolve_registry_ref(
    registry: dict[str, Any], reference: dict[str, str]
) -> dict[str, Any]:
    """Resolve an explicit downstream (model ID, immutable revision) reference."""
    if set(reference) != {"model_id", "revision"} or not all(reference.values()):
        raise ValueError("registry reference requires model_id and revision")
    matches = [
        raw
        for _record, raw in _verified_records(registry)
        if raw.get("model_id") == reference["model_id"]
        and raw.get("revision") == reference["revision"]
    ]
    if len(matches) != 1:
        raise ValueError("opponent model registry reference must resolve exactly once")
    return matches[0]


def reference_for_policy_hash(
    registry: dict[str, Any], policy_hash: str
) -> dict[str, str]:
    """Return the immutable registry revision for an exact policy artifact."""
    matches = [
        raw
        for _record, raw in _verified_records(registry)
        if raw.get("full_policy_artifact_hash") == policy_hash
    ]
    if len(matches) != 1:
        raise ValueError("policy hash must resolve to exactly one registry revision")
    return {"model_id": matches[0]["model_id"], "revision": matches[0]["revision"]}


def build_registry_from_robustness_report(report: dict[str, Any]) -> dict[str, Any]:
    """Build the declared eight-model registry from persisted profile documents."""
    documents = report.get("opponent_model_policy_documents")
    if not isinstance(documents, dict) or len(documents) != 8:
        raise ValueError(
            "robustness report must contain exactly eight declared model documents"
        )
    target_hash = documents.get("target_solver_seat0", {}).get("strategy_hash")
    if not target_hash:
        raise ValueError("robustness report lacks the target solver parent policy")
    from solver_profiles import canonical_profile_hash

    for model_id, profile in documents.items():
        if not isinstance(profile, dict) or profile.get(
            "strategy_hash"
        ) != canonical_profile_hash(profile):
            raise ValueError(f"opponent model policy hash is stale: {model_id}")
    model_specs = {
        "target_solver_seat0": ("persisted-policy-v1", None, {}),
        "target_mixed_fit_seat0": ("persisted-policy-v1", target_hash, {}),
        "target_category_argmax_seat0": ("persisted-policy-v1", target_hash, {}),
        "certified_transfer_seat0": (
            "persisted-canonical-transfer-v2",
            target_hash,
            {},
        ),
        "overfold_stress_seat0": (
            "fold-scaled-v1",
            target_hash,
            {"fold_multiplier": 1.5},
        ),
        "underfold_stress_seat0": (
            "fold-scaled-v1",
            target_hash,
            {"fold_multiplier": 0.5},
        ),
        "same_aggregate_different_combo_seat0": (
            "aggregate-preserving-fixed-node-v1",
            target_hash,
            {"node_id": 30, "combo_indices": [0, 1]},
        ),
        "check_call_passive_seat0": ("check-call-passive-v1", target_hash, {}),
    }
    records = []
    for model_id, profile in documents.items():
        if model_id not in model_specs:
            raise ValueError(f"unregistered opponent model ID: {model_id}")
        algorithm, parent_hash, parameters = model_specs[model_id]
        requested = effective = reason = None
        if model_id == "same_aggregate_different_combo_seat0":
            requested = effective = 0.05
        records.append(
            OpponentModelRecord(
                model_id=model_id,
                revision="v1",
                opponent_seat=0,
                behavioral_policy_hash="sha256:" + seat_policy_identity(profile, 0),
                full_policy_artifact_hash=profile["strategy_hash"],
                parent_policy_hash=parent_hash,
                generation_algorithm=algorithm,
                parameters=parameters,
                requested_perturbation=requested,
                effective_perturbation=effective,
                adjustment_reason=reason,
                range_hashes=tuple(profile["range_hashes"]),
                tree_hash=profile["tree_hash"],
                board=" ".join(profile["board"]),
                provenance=f"opponent-robustness-v1.json/opponent_model_policy_documents.{model_id}",
            )
        )
    return validate_registry(records)
