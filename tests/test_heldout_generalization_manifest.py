from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from heldout_generalization_manifest import build_manifest, validate_no_leakage


def test_existing_context_split_is_frozen_and_has_no_exact_leakage():
    manifest = build_manifest()
    assert manifest["split_frozen_before_candidate_fit"] is False
    assert manifest["summary"]["profile_contexts"] == 7
    assert manifest["summary"]["verified_held_out_scores"] == 0
    assert manifest["summary"]["checkpoint_leakage_check"].startswith("inconclusive")
    validate_no_leakage(manifest["contexts"])


def test_split_validator_rejects_reused_board_range_tree_and_strategy():
    base = {
        "profile_id": "a", "split": "development", "board_key": "3d8hKsTdKd",
        "tree_hash": "tree-a", "range_hashes": ["range-a", "range-b"],
        "strategy_hash": "policy-a",
    }
    for changed in (
        {**base, "profile_id": "b", "split": "held_out"},
        {**base, "profile_id": "b", "split": "held_out", "board_key": "9d8hKsTdKd"},
        {**base, "profile_id": "b", "split": "held_out", "tree_hash": "tree-b"},
        {**base, "profile_id": "b", "split": "held_out", "range_hashes": ["range-c", "range-d"]},
        {**base, "profile_id": "b", "split": "held_out", "strategy_hash": "policy-b"},
    ):
        with pytest.raises(ValueError, match="leakage"):
            validate_no_leakage([base, changed])
