"""Persist hash-bound complete solver policy artifacts for offline research."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any


def _token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]


def persist_policy_artifacts(
    output_dir: Path,
    artifact_id: str,
    *,
    manifest: dict[str, Any],
    profiles: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Write complete tree/policy documents and a deterministic hash index."""
    if not isinstance(artifact_id, str) or not artifact_id:
        raise ValueError("artifact_id must be a nonempty string")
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
    namespace = f"artifact-{_token(artifact_id)}"
    documents = {f"{namespace}-tree-manifest.json": manifest}
    logical_names: dict[str, str] = {"tree_manifest": f"{namespace}-tree-manifest.json"}
    for label, profile in profiles.items():
        if not isinstance(label, str) or not label:
            raise ValueError("profile labels must be nonempty strings")
        filename = f"{namespace}-profile-{_token(label)}.json"
        documents[filename] = profile
        logical_names[label] = filename
    entries = []
    for name, document in sorted(documents.items()):
        encoded = (json.dumps(document, indent=2, sort_keys=True,
                              allow_nan=False) + "\n").encode()
        digest = hashlib.sha256(encoded).hexdigest()
        entries.append({"path": name, "sha256": digest, "bytes": len(encoded)})
    index = {
        "schema": "pe-555-complete-policy-artifacts/v1",
        "artifact_id": artifact_id,
        "tree_hash": tree_hash,
        "profiles": sorted(profiles),
        "logical_names": logical_names,
        "files": entries,
    }
    index_name = f"{namespace}-artifact-index.json"
    encoded_index = (json.dumps(index, indent=2, sort_keys=True) + "\n").encode()
    publication = {entry["path"]: payload for entry, payload in zip(entries, [
        (json.dumps(documents[name], indent=2, sort_keys=True) + "\n").encode()
        for name in sorted(documents)
    ])}
    publication[index_name] = encoded_index
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    existing = {name: (directory / name).read_bytes() for name in publication
                if (directory / name).exists()}
    if existing:
        if len(existing) == len(publication) and all(
            existing[name] == payload for name, payload in publication.items()
        ):
            return index
        raise FileExistsError("artifact namespace already contains a different or incomplete generation")

    lock = directory / f".{namespace}.lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise FileExistsError("artifact generation is already being published") from error
    try:
        with tempfile.TemporaryDirectory(prefix=f".{namespace}.stage-", dir=directory) as staged:
            staged_dir = Path(staged)
            for name, payload in publication.items():
                staged_path = staged_dir / name
                staged_path.write_bytes(payload)
                with staged_path.open("rb") as stream:
                    os.fsync(stream.fileno())
            for name in documents:
                os.replace(staged_dir / name, directory / name)
            os.replace(staged_dir / index_name, directory / index_name)
    finally:
        lock.rmdir()
    return index
