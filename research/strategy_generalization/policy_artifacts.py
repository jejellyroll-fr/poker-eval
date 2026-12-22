"""Persist hash-bound complete solver policy artifacts for offline research."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


def persist_policy_artifacts(
    output_dir: Path,
    artifact_id: str,
    *,
    manifest: dict[str, Any],
    profiles: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Write complete tree/policy documents and a deterministic hash index."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", artifact_id):
        raise ValueError("artifact_id must contain only letters, digits, dot, _ or -")
    if not profiles:
        raise ValueError("at least one complete profile is required")
    tree_hash = manifest.get("tree_hash")
    if not isinstance(tree_hash, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", tree_hash):
        raise ValueError("manifest tree_hash is missing or invalid")
    range_hashes = [entry.get("hash") for entry in manifest.get("ranges", [])]
    if len(range_hashes) != 2 or any(
        not isinstance(value, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", value)
        for value in range_hashes
    ):
        raise ValueError("manifest range hashes are missing or invalid")
    for label, profile in profiles.items():
        if profile.get("tree_hash") != tree_hash or profile.get("range_hashes") != range_hashes:
            raise ValueError(f"{label} profile provenance differs from manifest")
        if not isinstance(profile.get("strategy_hash"), str) or not re.fullmatch(
            r"sha256:[0-9a-f]{64}", profile["strategy_hash"]
        ):
            raise ValueError(f"{label} profile strategy_hash is missing or invalid")
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    documents = {"tree-manifest.json": manifest}
    for label, profile in profiles.items():
        if not re.fullmatch(r"[A-Za-z0-9._-]+", label):
            raise ValueError(f"invalid profile label: {label}")
        documents[f"{label}-profile.json"] = profile
    entries = []
    for name, document in sorted(documents.items()):
        encoded = (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()
        digest = hashlib.sha256(encoded).hexdigest()
        path = directory / f"{artifact_id}-{name}"
        path.write_bytes(encoded)
        entries.append({"path": path.name, "sha256": digest, "bytes": len(encoded)})
    index = {
        "schema": "pe-555-complete-policy-artifacts/v1",
        "artifact_id": artifact_id,
        "tree_hash": tree_hash,
        "profiles": sorted(profiles),
        "files": entries,
    }
    index_path = directory / f"{artifact_id}-artifact-index.json"
    index_path.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n",
                          encoding="utf-8")
    return index
