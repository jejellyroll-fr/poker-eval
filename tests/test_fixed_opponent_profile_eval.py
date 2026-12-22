from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    exhaustive_pair_policy_values,
)
from policy_artifacts import persist_policy_artifacts
from solver_profiles import SolverProfileError, canonical_profile_hash


def profile(prob0: list[list[float]], prob1: list[list[float]]) -> dict:
    result = {
        "schema": "pe-plo4-frozen-strategy/v1",
        "game": "plo4_river_tree",
        "tree_hash": "sha256:" + "a" * 64,
        "range_hashes": ["sha256:" + "b" * 64, "sha256:" + "c" * 64],
        "board": ["2c", "3d", "4h", "5s", "9c"],
        "combo_width": 2,
        "averaging": "declared",
        "quantization": "float64",
        "decisions": [
            {"node": 0, "path": "r", "player": 0,
             "action_ids": ["check", "bet"], "probabilities": prob0},
            {"node": 1, "path": "r/check", "player": 1,
             "action_ids": ["fold", "call"], "probabilities": prob1},
        ],
    }
    result["strategy_hash"] = canonical_profile_hash(result)
    return result


def test_composition_changes_only_target_seat_and_rehashes():
    target = profile([[0.75, 0.25], [0.25, 0.75]], [[0.6, 0.4], [0.4, 0.6]])
    candidate = profile([[0.1, 0.9], [0.9, 0.1]], [[0.2, 0.8], [0.8, 0.2]])
    composed = compose_one_seat_policy(target, candidate, 0)
    assert composed["decisions"][0]["probabilities"] == candidate["decisions"][0]["probabilities"]
    assert composed["decisions"][1]["probabilities"] == target["decisions"][1]["probabilities"]
    assert composed["strategy_hash"] == canonical_profile_hash(composed)
    assert composed["strategy_hash"] != target["strategy_hash"]


def test_composition_rejects_missing_nodes_and_action_mismatch():
    target = profile([[0.75, 0.25], [0.25, 0.75]], [[0.6, 0.4], [0.4, 0.6]])
    candidate = profile([[0.1, 0.9], [0.9, 0.1]], [[0.2, 0.8], [0.8, 0.2]])
    candidate["decisions"].pop()
    with pytest.raises(SolverProfileError, match="coverage"):
        compose_one_seat_policy(target, candidate, 0)
    candidate = profile([[0.1, 0.9], [0.9, 0.1]], [[0.2, 0.8], [0.8, 0.2]])
    candidate["decisions"][0]["action_ids"].reverse()
    with pytest.raises(SolverProfileError, match="semantics"):
        compose_one_seat_policy(target, candidate, 0)


def test_artifact_index_hashes_manifest_and_each_profile(tmp_path: Path):
    tree_hash = "sha256:" + "a" * 64
    ranges = ["sha256:" + "b" * 64, "sha256:" + "c" * 64]
    manifest = {"tree_hash": tree_hash, "ranges": [{"hash": value} for value in ranges]}
    source = profile([[0.75, 0.25], [0.25, 0.75]], [[0.6, 0.4], [0.4, 0.6]])
    index = persist_policy_artifacts(tmp_path, "tiny", manifest=manifest,
                                     profiles={"source": source})
    assert index["tree_hash"] == tree_hash
    for entry in index["files"]:
        payload = (tmp_path / entry["path"]).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == entry["sha256"]
    altered = dict(source, tree_hash="sha256:" + "d" * 64)
    with pytest.raises(ValueError, match="provenance"):
        persist_policy_artifacts(tmp_path, "bad", manifest=manifest,
                                 profiles={"source": altered})


def test_checked_in_fixed_opponent_values_match_pair_oracle():
    result_dir = ROOT / "research" / "strategy_generalization" / "results" / "fixed-opponent-plo4-v1"
    report = json.loads((result_dir / "fixed-opponent-root-ev-plo4-v1.json").read_text())
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    target = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    fitted = json.loads((result_dir / "plo4-solver-two-raise-1-fitted-profile.json").read_text())
    identity = json.loads((result_dir / "v4-profile0-to-v3-profile1-identity-identity_source_row_argmax-profile.json").read_text())
    certified = json.loads((result_dir / "v4-profile0-to-v3-profile1-certified_transfer-profile.json").read_text())
    ranges = tuple(report["ranges"])
    assert len(report["results"]) == 8
    assert report["tree_hash"] == manifest["tree_hash"]
    candidates = {
        "target_solver": target,
        "target_fit": fitted,
        "identity_source_row_argmax": identity,
        "certified_source_row_argmax": certified,
    }
    for result in report["results"]:
        label = result["label"].rsplit("-seat", 1)[0]
        composed = compose_one_seat_policy(target, candidates[label], result["target_seat"])
        oracle = exhaustive_pair_policy_values(manifest, composed, ranges)
        assert oracle == pytest.approx(result["policy_value_chips"], abs=1e-10)
        assert result["exhaustive_oracle_max_abs_delta_chips"] <= 1e-10
    for index_path in result_dir.glob("*artifact-index.json"):
        index = json.loads(index_path.read_text())
        assert index["tree_hash"] == manifest["tree_hash"]
        for entry in index["files"]:
            payload = (result_dir / entry["path"]).read_bytes()
            assert hashlib.sha256(payload).hexdigest() == entry["sha256"]
