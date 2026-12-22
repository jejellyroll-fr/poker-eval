from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
import sys

sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))
from policy_artifacts import persist_policy_artifacts


def _inputs():
    tree_hash = "sha256:" + "a" * 64
    range_hashes = ["sha256:" + "b" * 64, "sha256:" + "c" * 64]
    manifest = {"tree_hash": tree_hash,
                "ranges": [{"hash": value} for value in range_hashes]}
    profile = {"tree_hash": tree_hash, "range_hashes": range_hashes,
               "strategy_hash": "sha256:" + "d" * 64, "decisions": []}
    return manifest, profile


def test_persistence_accepts_logical_ids_without_path_components(tmp_path: Path):
    manifest, profile = _inputs()
    index = persist_policy_artifacts(tmp_path, "profile/one", manifest=manifest,
                                     profiles={"source/fit": profile})
    assert index["artifact_id"] == "profile/one"
    assert index["logical_names"]["source/fit"].startswith("artifact-")
    assert all("/" not in entry["path"] and ".." not in entry["path"]
               for entry in index["files"])
    assert (tmp_path / index["logical_names"]["tree_manifest"]).is_file()


def test_persistence_is_idempotent_and_refuses_overwrite(tmp_path: Path):
    manifest, profile = _inputs()
    first = persist_policy_artifacts(tmp_path, "experiment", manifest=manifest,
                                     profiles={"source": profile})
    second = persist_policy_artifacts(tmp_path, "experiment", manifest=manifest,
                                      profiles={"source": profile})
    assert first == second
    changed = dict(profile, strategy_hash="sha256:" + "e" * 64)
    with pytest.raises(FileExistsError, match="different or incomplete"):
        persist_policy_artifacts(tmp_path, "experiment", manifest=manifest,
                                 profiles={"source": changed})
    index_path = next(tmp_path.glob("*-artifact-index.json"))
    assert json.loads(index_path.read_text()) == first


def test_invalid_generation_publishes_no_files(tmp_path: Path):
    manifest, profile = _inputs()
    invalid = dict(profile, tree_hash="sha256:" + "f" * 64)
    with pytest.raises(ValueError, match="provenance"):
        persist_policy_artifacts(tmp_path, "bad", manifest=manifest,
                                 profiles={"source": invalid})
    assert list(tmp_path.iterdir()) == []

