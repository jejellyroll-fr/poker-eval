"""Additive provenance contracts for generated research artifacts.

The contract keeps the byte identity of each source document and adds a
semantic fingerprint for the data a consumer actually uses. A registry or
annotation-only update therefore remains auditable without invalidating a
numeric result when its declared semantic projection is unchanged.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

CONTRACT_SCHEMA = "pe-research-artifact-generation-contract/v1"
MATRIX_SCHEMA = "pe-candidate-opponent-ev-matrix/v1"


class ArtifactContractError(ValueError):
    """Raised when an artifact or dependency violates its provenance contract."""


def document_sha256(payload: bytes) -> str:
    """Return the SHA-256 of exact artifact bytes."""
    return hashlib.sha256(payload).hexdigest()


def _canonical_json_sha256(value: Any) -> str:
    try:
        canonical = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ArtifactContractError("semantic projection must be finite JSON data") from error
    return document_sha256(canonical)


def normalize_ev_matrix(matrix: Mapping[str, Mapping[str, int | float]]) -> dict[str, dict[str, float]]:
    """Validate and normalize a complete candidate × opponent EV matrix."""
    if not isinstance(matrix, Mapping) or not matrix:
        raise ArtifactContractError("EV matrix must contain candidate rows")
    candidate_ids = list(matrix)
    if any(not isinstance(candidate, str) or not candidate for candidate in candidate_ids):
        raise ArtifactContractError("candidate IDs must be nonempty strings")
    model_ids: set[str] | None = None
    normalized: dict[str, dict[str, float]] = {}
    for candidate in sorted(candidate_ids):
        row = matrix[candidate]
        if not isinstance(row, Mapping) or not row:
            raise ArtifactContractError(f"candidate {candidate!r} has no opponent-model EVs")
        keys = set(row)
        if any(not isinstance(model, str) or not model for model in keys):
            raise ArtifactContractError("opponent model IDs must be nonempty strings")
        if model_ids is None:
            model_ids = keys
        elif keys != model_ids:
            raise ArtifactContractError("every candidate must have exactly the same declared models")
        values: dict[str, float] = {}
        for model in sorted(keys):
            raw = row[model]
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise ArtifactContractError(f"EV for {candidate}/{model} must be numeric")
            value = float(raw)
            if not math.isfinite(value):
                raise ArtifactContractError(f"EV for {candidate}/{model} must be finite")
            values[model] = value
        normalized[candidate] = values
    return normalized


def ev_matrix_sha256(matrix: Mapping[str, Mapping[str, int | float]]) -> str:
    """Fingerprint EV values independently of JSON formatting and map order."""
    normalized = normalize_ev_matrix(matrix)
    return _canonical_json_sha256({"schema": MATRIX_SCHEMA, "values": normalized})


def semantic_sha256(schema: str, projection: Any) -> str:
    """Fingerprint a named, versioned semantic projection."""
    if not isinstance(schema, str) or not schema:
        raise ArtifactContractError("semantic projection schema is required")
    return _canonical_json_sha256({"schema": schema, "value": projection})


def build_contract(
    *,
    artifact_id: str,
    artifact_schema: str,
    artifact_path: str,
    payload: bytes,
    producer: str,
    producer_revision: str,
    semantic_projections: Mapping[str, tuple[str, Any]],
    dependencies: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Create a deterministic additive contract for one generated artifact."""
    for label, value in (
        ("artifact ID", artifact_id),
        ("artifact schema", artifact_schema),
        ("artifact path", artifact_path),
        ("producer", producer),
        ("producer revision", producer_revision),
    ):
        if not isinstance(value, str) or not value:
            raise ArtifactContractError(f"{label} is required")
    if not isinstance(payload, bytes):
        raise ArtifactContractError("artifact payload must be exact bytes")
    projections: dict[str, dict[str, str]] = {}
    for name in sorted(semantic_projections):
        if not isinstance(name, str) or not name:
            raise ArtifactContractError("semantic projection names must be nonempty strings")
        projection_schema, value = semantic_projections[name]
        projections[name] = {
            "schema": projection_schema,
            "sha256": semantic_sha256(projection_schema, value),
        }
    return {
        "schema": CONTRACT_SCHEMA,
        "artifact": {
            "id": artifact_id,
            "schema": artifact_schema,
            "path": artifact_path,
            "document_sha256": document_sha256(payload),
        },
        "producer": {"name": producer, "revision": producer_revision},
        "semantic_projections": projections,
        "dependencies": [dict(dependency) for dependency in dependencies],
    }


def dependency_reference(
    contract: Mapping[str, Any],
    *,
    role: str,
    projection: str,
    compatibility: str = "semantic_projection",
) -> dict[str, Any]:
    """Bind a consumer to one upstream artifact and semantic projection."""
    if compatibility not in {"document_exact", "semantic_projection"}:
        raise ArtifactContractError("unsupported dependency compatibility policy")
    artifact = contract.get("artifact")
    projections = contract.get("semantic_projections")
    producer = contract.get("producer")
    if not isinstance(artifact, Mapping) or not isinstance(projections, Mapping):
        raise ArtifactContractError("malformed upstream artifact contract")
    semantic = projections.get(projection)
    if not isinstance(semantic, Mapping):
        raise ArtifactContractError(f"upstream contract lacks projection {projection!r}")
    return {
        "artifact_id": artifact.get("id"),
        "artifact_schema": artifact.get("schema"),
        "role": role,
        "compatibility": compatibility,
        "document_sha256": artifact.get("document_sha256"),
        "semantic_projection": {
            "name": projection,
            "schema": semantic.get("schema"),
            "sha256": semantic.get("sha256"),
        },
        "producer_revision": producer.get("revision") if isinstance(producer, Mapping) else None,
    }


def validate_dependency(reference: Mapping[str, Any], current: Mapping[str, Any]) -> None:
    """Validate a recorded dependency against the current artifact contract."""
    artifact = current.get("artifact")
    projections = current.get("semantic_projections")
    if current.get("schema") != CONTRACT_SCHEMA or not isinstance(artifact, Mapping):
        raise ArtifactContractError("current dependency has an unsupported contract")
    if reference.get("artifact_id") != artifact.get("id"):
        raise ArtifactContractError("dependency artifact ID differs")
    if reference.get("artifact_schema") != artifact.get("schema"):
        raise ArtifactContractError("dependency artifact schema differs")
    policy = reference.get("compatibility")
    if policy == "document_exact":
        if reference.get("document_sha256") != artifact.get("document_sha256"):
            raise ArtifactContractError("dependency document SHA-256 differs")
        producer = current.get("producer")
        current_revision = producer.get("revision") if isinstance(producer, Mapping) else None
        if reference.get("producer_revision") != current_revision:
            raise ArtifactContractError("dependency producer revision differs")
        return
    if policy != "semantic_projection":
        raise ArtifactContractError("unsupported dependency compatibility policy")
    expected = reference.get("semantic_projection")
    if not isinstance(expected, Mapping) or not isinstance(projections, Mapping):
        raise ArtifactContractError("dependency semantic projection is malformed")
    current_projection = projections.get(expected.get("name"))
    if not isinstance(current_projection, Mapping):
        raise ArtifactContractError("current dependency lacks the required semantic projection")
    if (expected.get("schema") != current_projection.get("schema")
            or expected.get("sha256") != current_projection.get("sha256")):
        raise ArtifactContractError("dependency semantic projection differs")


def validate_dependency_closure(
    contract: Mapping[str, Any],
    current_contracts: Mapping[str, Mapping[str, Any]],
    *,
    _active: frozenset[str] = frozenset(),
) -> None:
    """Validate all direct and transitive dependencies against current contracts."""
    if contract.get("schema") != CONTRACT_SCHEMA:
        raise ArtifactContractError("unsupported artifact generation contract")
    artifact = contract.get("artifact")
    if not isinstance(artifact, Mapping) or not isinstance(artifact.get("id"), str):
        raise ArtifactContractError("artifact identity is malformed")
    artifact_id = artifact["id"]
    if artifact_id in _active:
        raise ArtifactContractError(f"dependency cycle detected at {artifact_id}")
    active = _active | {artifact_id}
    dependencies = contract.get("dependencies")
    if not isinstance(dependencies, list):
        raise ArtifactContractError("dependency closure must be a list")
    seen_roles: set[tuple[str, str]] = set()
    for reference in dependencies:
        if not isinstance(reference, Mapping):
            raise ArtifactContractError("dependency reference must be an object")
        artifact_id, role = reference.get("artifact_id"), reference.get("role")
        if not isinstance(artifact_id, str) or not isinstance(role, str):
            raise ArtifactContractError("dependency ID and role are required")
        key = (artifact_id, role)
        if key in seen_roles:
            raise ArtifactContractError("duplicate artifact dependency role")
        seen_roles.add(key)
        current = current_contracts.get(artifact_id)
        if current is None:
            raise ArtifactContractError(f"missing current dependency contract: {artifact_id}")
        validate_dependency(reference, current)
        validate_dependency_closure(current, current_contracts, _active=active)
