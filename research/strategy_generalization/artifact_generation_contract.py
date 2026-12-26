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
from collections.abc import Callable, Mapping, Sequence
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
    if any(not isinstance(candidate, str) or not candidate.strip() for candidate in candidate_ids):
        raise ArtifactContractError("candidate IDs must be nonempty strings")
    model_ids: set[str] | None = None
    normalized: dict[str, dict[str, float]] = {}
    for candidate in sorted(candidate_ids):
        row = matrix[candidate]
        if not isinstance(row, Mapping) or not row:
            raise ArtifactContractError(f"candidate {candidate!r} has no opponent-model EVs")
        keys = set(row)
        if any(not isinstance(model, str) or not model.strip() for model in keys):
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
            try:
                value = float(raw)
            except OverflowError as error:
                raise ArtifactContractError(f"EV for {candidate}/{model} must be finite") from error
            if not math.isfinite(value):
                raise ArtifactContractError(f"EV for {candidate}/{model} must be finite")
            if isinstance(raw, int) and value != raw:
                raise ArtifactContractError(
                    f"EV for {candidate}/{model} cannot be represented exactly as a float"
                )
            values[model] = 0.0 if value == 0 else value
        normalized[candidate] = values
    return normalized


def ev_matrix_sha256(matrix: Mapping[str, Mapping[str, int | float]]) -> str:
    """Fingerprint EV values independently of JSON formatting and map order."""
    normalized = normalize_ev_matrix(matrix)
    return _canonical_json_sha256({"schema": MATRIX_SCHEMA, "values": normalized})


def semantic_sha256(schema: str, projection: Any) -> str:
    """Fingerprint a named, versioned semantic projection."""
    if not isinstance(schema, str) or not schema.strip():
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
        if not isinstance(value, str) or not value.strip():
            raise ArtifactContractError(f"{label} is required")
    if not isinstance(payload, bytes):
        raise ArtifactContractError("artifact payload must be exact bytes")
    if not isinstance(semantic_projections, Mapping):
        raise ArtifactContractError("semantic projections must be an object")
    for name in semantic_projections:
        if not isinstance(name, str) or not name.strip():
            raise ArtifactContractError("semantic projection names must be nonempty strings")
    projections: dict[str, dict[str, str]] = {}
    for name in sorted(semantic_projections):
        entry = semantic_projections[name]
        if not isinstance(entry, tuple) or len(entry) != 2:
            raise ArtifactContractError("semantic projection must contain a schema and value")
        projection_schema, value = entry
        if not isinstance(projection_schema, str) or not projection_schema.strip():
            raise ArtifactContractError("semantic projection schema is required")
        if projection_schema == MATRIX_SCHEMA:
            try:
                projection_sha256 = ev_matrix_sha256(value)
            except (TypeError, AttributeError) as error:
                raise ArtifactContractError("EV matrix projection must be a mapping") from error
        else:
            projection_sha256 = semantic_sha256(projection_schema, value)
        projections[name] = {
            "schema": projection_schema,
            "sha256": projection_sha256,
        }
    references = []
    for dependency in dependencies:
        if not isinstance(dependency, Mapping):
            raise ArtifactContractError("dependency reference must be an object")
        _validate_reference_shape(dependency)
        references.append(dict(dependency))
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
        "dependencies": references,
    }


def dependency_reference(
    contract: Mapping[str, Any],
    *,
    role: str,
    projection: str | None = None,
    compatibility: str = "semantic_projection",
) -> dict[str, Any]:
    """Bind a consumer to exact document bytes or a named semantic projection."""
    _validate_contract_shape(contract)
    if compatibility not in ("document_exact", "semantic_projection"):
        raise ArtifactContractError("unsupported dependency compatibility policy")
    artifact = contract.get("artifact")
    projections = contract.get("semantic_projections")
    producer = contract.get("producer")
    if not isinstance(artifact, Mapping) or not isinstance(projections, Mapping):
        raise ArtifactContractError("malformed upstream artifact contract")
    if not isinstance(role, str) or not role.strip():
        raise ArtifactContractError("dependency role is required")
    reference = {
        "artifact_id": artifact.get("id"),
        "artifact_schema": artifact.get("schema"),
        "role": role,
        "compatibility": compatibility,
        "document_sha256": artifact.get("document_sha256"),
        "producer_revision": producer.get("revision") if isinstance(producer, Mapping) else None,
    }
    _require_nonempty_string(reference["artifact_id"], "artifact ID")
    _require_nonempty_string(reference["artifact_schema"], "artifact schema")
    _require_sha256(reference["document_sha256"], "document SHA-256")
    _require_nonempty_string(reference["producer_revision"], "producer revision")
    if compatibility == "document_exact":
        if projection is not None:
            semantic = projections.get(projection)
            if not isinstance(semantic, Mapping):
                raise ArtifactContractError(f"upstream contract lacks projection {projection!r}")
            reference["semantic_projection"] = {
                "name": projection,
                "schema": semantic.get("schema"),
                "sha256": semantic.get("sha256"),
            }
        _validate_reference_shape(reference)
        return reference
    _require_nonempty_string(projection, "semantic projection name")
    semantic = projections.get(projection)
    if not isinstance(semantic, Mapping):
        raise ArtifactContractError(f"upstream contract lacks projection {projection!r}")
    reference["semantic_projection"] = {
        "name": projection,
        "schema": semantic.get("schema"),
        "sha256": semantic.get("sha256"),
    }
    _validate_reference_shape(reference)
    return reference


def _require_nonempty_string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ArtifactContractError(f"{label} is required")
    return value


def _require_sha256(value: Any, label: str) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise ArtifactContractError(f"{label} must be a 64-character lowercase SHA-256")
    if any(character not in "0123456789abcdef" for character in value):
        raise ArtifactContractError(f"{label} must be a 64-character lowercase SHA-256")
    return value


def _validate_reference_shape(reference: Mapping[str, Any]) -> None:
    required = {
        "artifact_id", "artifact_schema", "role", "compatibility",
        "document_sha256", "producer_revision",
    }
    if not required <= reference.keys() or reference.keys() - required - {"semantic_projection"}:
        raise ArtifactContractError("dependency fields are malformed")
    _require_nonempty_string(reference["artifact_id"], "dependency artifact ID")
    _require_nonempty_string(reference["artifact_schema"], "dependency artifact schema")
    _require_nonempty_string(reference["role"], "dependency role")
    _require_sha256(reference["document_sha256"], "dependency document SHA-256")
    _require_nonempty_string(reference["producer_revision"], "dependency producer revision")
    policy = reference["compatibility"]
    if policy not in ("document_exact", "semantic_projection"):
        raise ArtifactContractError("unsupported dependency compatibility policy")
    if "semantic_projection" in reference or policy == "semantic_projection":
        projection = reference.get("semantic_projection")
        if not isinstance(projection, Mapping) or set(projection) != {"name", "schema", "sha256"}:
            raise ArtifactContractError("dependency semantic projection is malformed")
        _require_nonempty_string(projection["name"], "dependency projection name")
        _require_nonempty_string(projection["schema"], "dependency projection schema")
        _require_sha256(projection["sha256"], "dependency projection SHA-256")


def _validate_contract_shape(contract: Mapping[str, Any]) -> None:
    """Enforce the published contract shape at every provenance boundary."""
    required = {"schema", "artifact", "producer", "semantic_projections", "dependencies"}
    if not isinstance(contract, Mapping) or set(contract) != required:
        raise ArtifactContractError("artifact generation contract fields are malformed")
    if contract["schema"] != CONTRACT_SCHEMA:
        raise ArtifactContractError("unsupported artifact generation contract")
    artifact = contract["artifact"]
    if not isinstance(artifact, Mapping) or set(artifact) != {
        "id", "schema", "path", "document_sha256"
    }:
        raise ArtifactContractError("artifact identity is malformed")
    for field in ("id", "schema", "path"):
        _require_nonempty_string(artifact[field], f"current artifact {field}")
    _require_sha256(artifact["document_sha256"], "current document SHA-256")
    producer = contract["producer"]
    if not isinstance(producer, Mapping) or set(producer) != {"name", "revision"}:
        raise ArtifactContractError("current producer identity is malformed")
    _require_nonempty_string(producer["name"], "current producer name")
    _require_nonempty_string(producer["revision"], "current producer revision")
    projections = contract["semantic_projections"]
    if not isinstance(projections, Mapping):
        raise ArtifactContractError("current semantic projections are malformed")
    for name, projection in projections.items():
        _require_nonempty_string(name, "current projection name")
        if not isinstance(projection, Mapping) or set(projection) != {"schema", "sha256"}:
            raise ArtifactContractError("current projection is malformed")
        _require_nonempty_string(projection["schema"], "current projection schema")
        _require_sha256(projection["sha256"], "current projection SHA-256")
    dependencies = contract["dependencies"]
    if not isinstance(dependencies, list):
        raise ArtifactContractError("dependency closure must be a list")
    for reference in dependencies:
        if not isinstance(reference, Mapping):
            raise ArtifactContractError("dependency reference must be an object")
        _validate_reference_shape(reference)


def validate_ev_matrix_artifact(
    contract: Mapping[str, Any], payload: bytes, *, projection: str = "ev_matrix"
) -> None:
    """Verify a matrix sidecar against independently obtained document bytes.

    A dependency comparison alone compares two declarations. Consumers of
    persisted EV matrices must also verify the bytes and recompute the named
    projection from the document before accepting a semantic dependency.
    """
    _validate_contract_shape(contract)
    if not isinstance(payload, bytes):
        raise ArtifactContractError("artifact payload must be exact bytes")
    if document_sha256(payload) != contract["artifact"]["document_sha256"]:
        raise ArtifactContractError("artifact document SHA-256 differs")
    _require_nonempty_string(projection, "semantic projection name")
    declared = contract["semantic_projections"].get(projection)
    if not isinstance(declared, Mapping) or declared.get("schema") != MATRIX_SCHEMA:
        raise ArtifactContractError("artifact lacks the required EV matrix projection")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ArtifactContractError("duplicate key in artifact document")
            result[key] = value
        return result

    try:
        document = json.loads(payload, object_pairs_hook=unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ArtifactContractError("artifact document must be valid JSON") from error
    if not isinstance(document, Mapping) or "candidate_ev_by_model_chips" not in document:
        raise ArtifactContractError("artifact document lacks the EV matrix")
    if document.get("schema") != contract["artifact"]["schema"]:
        raise ArtifactContractError("artifact document schema differs")
    if ev_matrix_sha256(document["candidate_ev_by_model_chips"]) != declared["sha256"]:
        raise ArtifactContractError("artifact EV matrix projection differs")


def validate_dependency(reference: Mapping[str, Any], current: Mapping[str, Any]) -> None:
    """Compare two declarations; use closure validation to verify document bytes."""
    if not isinstance(reference, Mapping) or not isinstance(current, Mapping):
        raise ArtifactContractError("dependency and current contract must be objects")
    _validate_reference_shape(reference)
    _validate_contract_shape(current)
    artifact = current.get("artifact")
    projections = current.get("semantic_projections")
    if current.get("schema") != CONTRACT_SCHEMA or not isinstance(artifact, Mapping):
        raise ArtifactContractError("current dependency has an unsupported contract")
    artifact_id = _require_nonempty_string(artifact.get("id"), "current artifact ID")
    artifact_schema = _require_nonempty_string(artifact.get("schema"), "current artifact schema")
    current_sha256 = _require_sha256(
        artifact.get("document_sha256"), "current document SHA-256"
    )
    producer = current.get("producer")
    if not isinstance(producer, Mapping):
        raise ArtifactContractError("current producer identity is malformed")
    current_revision = _require_nonempty_string(
        producer.get("revision"), "current producer revision"
    )
    if reference.get("artifact_id") != artifact_id:
        raise ArtifactContractError("dependency artifact ID differs")
    if reference.get("artifact_schema") != artifact_schema:
        raise ArtifactContractError("dependency artifact schema differs")
    _require_nonempty_string(reference.get("role"), "dependency role")
    _require_sha256(reference.get("document_sha256"), "dependency document SHA-256")
    reference_revision = _require_nonempty_string(
        reference.get("producer_revision"), "dependency producer revision"
    )
    policy = reference.get("compatibility")
    if policy == "document_exact":
        if reference["document_sha256"] != current_sha256:
            raise ArtifactContractError("dependency document SHA-256 differs")
        if reference_revision != current_revision:
            raise ArtifactContractError("dependency producer revision differs")
        if "semantic_projection" not in reference:
            return
    elif policy != "semantic_projection":
        raise ArtifactContractError("unsupported dependency compatibility policy")
    expected = reference.get("semantic_projection")
    if not isinstance(expected, Mapping) or not isinstance(projections, Mapping):
        raise ArtifactContractError("dependency semantic projection is malformed")
    name = _require_nonempty_string(expected.get("name"), "dependency projection name")
    expected_schema = _require_nonempty_string(
        expected.get("schema"), "dependency projection schema"
    )
    expected_sha256 = _require_sha256(
        expected.get("sha256"), "dependency projection SHA-256"
    )
    current_projection = projections.get(name)
    if not isinstance(current_projection, Mapping):
        raise ArtifactContractError("current dependency lacks the required semantic projection")
    current_schema = _require_nonempty_string(
        current_projection.get("schema"), "current projection schema"
    )
    current_projection_sha256 = _require_sha256(
        current_projection.get("sha256"), "current projection SHA-256"
    )
    if expected_schema != current_schema or expected_sha256 != current_projection_sha256:
        raise ArtifactContractError("dependency semantic projection differs")


def validate_dependency_closure(
    contract: Mapping[str, Any],
    current_contracts: Mapping[str, Mapping[str, Any]],
    *,
    current_payloads: Mapping[str, bytes] | None = None,
    projection_verifiers: Mapping[str, Callable[[bytes], Any]] | None = None,
    _active: frozenset[str] = frozenset(),
) -> None:
    """Validate dependencies against their independently read document bytes.

    EV matrix projections are recomputed from their documents.
    Other projection schemas require a trusted verifier that derives the
    projection value from document bytes. Unknown schemas are rejected.
    """
    _validate_contract_shape(contract)
    if not isinstance(current_contracts, Mapping):
        raise ArtifactContractError("current dependency contracts must be an object")
    if current_payloads is not None and not isinstance(current_payloads, Mapping):
        raise ArtifactContractError("current dependency payloads must be an object")
    if projection_verifiers is not None and not isinstance(projection_verifiers, Mapping):
        raise ArtifactContractError("projection verifiers must be an object")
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
        payload = current_payloads.get(artifact_id) if current_payloads is not None else None
        if not isinstance(payload, bytes):
            raise ArtifactContractError(f"missing current dependency payload: {artifact_id}")
        _validate_contract_shape(current)
        if document_sha256(payload) != current["artifact"]["document_sha256"]:
            raise ArtifactContractError("artifact document SHA-256 differs")
        validate_dependency(reference, current)
        expected = reference.get("semantic_projection")
        if expected is not None:
            name, schema = expected["name"], expected["schema"]
            if schema == MATRIX_SCHEMA:
                validate_ev_matrix_artifact(current, payload, projection=name)
            else:
                verifier = (projection_verifiers or {}).get(schema)
                if not callable(verifier):
                    raise ArtifactContractError(f"missing independent projection verifier: {schema}")
                if semantic_sha256(schema, verifier(payload)) != expected["sha256"]:
                    raise ArtifactContractError("artifact semantic projection differs")
        validate_dependency_closure(
            current, current_contracts, current_payloads=current_payloads,
            projection_verifiers=projection_verifiers, _active=active
        )
