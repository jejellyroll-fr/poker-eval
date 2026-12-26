from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from heldout_generalization_manifest import (
    build_manifest,
    validate_no_leakage,
    validate_prospective_protocol,
)


def _prospective_protocol():
    return {
        "schema": "pe-plo4-prospective-heldout/v1",
        "protocol_id": "campaign-test-v1",
        "frozen_at_utc": "2026-03-01T00:00:00Z",
        "candidate_fit_started_at_utc": "2026-03-02T00:00:00Z",
        "freeze_commit": "a" * 40,
        "split_seed": "seed-1",
        "split_frozen_before_candidate_fit": True,
        "candidate_generation": {"algorithm_sha256": "b" * 64},
        "features": {"vocabulary_sha256": "c" * 64},
        "budgets": {"complexity": 3, "tuning_trials": 2},
        "acceptance": {"max_transfer_loss_chips": 5.0},
        "contexts": [
            {"context_id": "train-1", "split": "training", "board_key": "AcKdQh",
             "tree_hash": "tree-a", "range_hashes": ["range-a"], "family_key": "family-a",
             "checkpoint_ids": ["train-cp"], "candidate_policy_hashes": []},
            {"context_id": "held-1", "split": "held_out", "board_key": "AcKdJh",
             "tree_hash": "tree-b", "range_hashes": ["range-b"], "family_key": "family-b",
             "checkpoint_ids": ["held-cp"], "candidate_policy_hashes": []},
        ],
        "checkpoint_lineage": [
            {"checkpoint_id": "train-cp", "sha256": "d" * 64,
             "parent_checkpoint_ids": [], "split": "training"},
            {"checkpoint_id": "held-cp", "sha256": "e" * 64,
             "parent_checkpoint_ids": [], "split": "held_out"},
        ],
    }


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


def test_prospective_protocol_accepts_frozen_disjoint_contexts_and_lineage():
    validate_prospective_protocol(_prospective_protocol())


@pytest.mark.parametrize("mutation", ["unfrozen", "board", "family", "range", "ancestry", "cycle"])
def test_prospective_protocol_rejects_freeze_or_lineage_leakage(mutation):
    protocol = _prospective_protocol()
    if mutation == "unfrozen":
        protocol["split_frozen_before_candidate_fit"] = False
    elif mutation in ("board", "family", "range"):
        key = {"board": "board_key", "family": "family_key", "range": "range_hashes"}[mutation]
        if mutation == "range":
            protocol["contexts"][1][key] = ["range-a"]
        else:
            protocol["contexts"][1][key] = protocol["contexts"][0][key]
    elif mutation == "ancestry":
        protocol["checkpoint_lineage"][1]["parent_checkpoint_ids"] = ["train-cp"]
    elif mutation == "cycle":
        protocol["checkpoint_lineage"][0]["parent_checkpoint_ids"] = ["train-cp"]
    with pytest.raises(ValueError):
        validate_prospective_protocol(protocol)


def test_preregistration_rejects_present_but_unusable_values():
    for field in ("protocol_id", "candidate_generation", "features", "budgets", "acceptance"):
        protocol = _prospective_protocol()
        protocol[field] = None
        with pytest.raises(ValueError, match=field):
            validate_prospective_protocol(protocol)


def test_checkpoint_bytes_cannot_cross_split_partitions_under_new_ids():
    protocol = _prospective_protocol()
    protocol["checkpoint_lineage"][1]["sha256"] = protocol["checkpoint_lineage"][0]["sha256"]
    with pytest.raises(ValueError, match="SHA-256 crosses"):
        validate_prospective_protocol(protocol)


def test_each_heldout_context_requires_its_own_checkpoint_lineage():
    protocol = _prospective_protocol()
    protocol["contexts"][1]["checkpoint_ids"] = ["train-cp"]
    with pytest.raises(ValueError, match="context checkpoint assignment"):
        validate_prospective_protocol(protocol)


def test_context_ids_cannot_receive_conflicting_split_assignments():
    protocol = _prospective_protocol()
    protocol["contexts"].append({
        **protocol["contexts"][0], "split": "held_out", "board_key": "AcKdTh",
        "tree_hash": "tree-c", "range_hashes": ["range-c"],
        "family_key": "family-c", "checkpoint_ids": ["held-cp"],
    })
    with pytest.raises(ValueError, match="conflicting split assignments"):
        validate_prospective_protocol(protocol)


@pytest.mark.parametrize("field,value", [
    ("range_hashes", "range-a"),
    ("candidate_policy_hashes", "policy-a"),
])
def test_context_hash_collections_must_be_lists(field, value):
    protocol = _prospective_protocol()
    protocol["contexts"][0][field] = value
    with pytest.raises(ValueError, match="must be a non-empty list|must be a list of hashes"):
        validate_prospective_protocol(protocol)


def test_fitted_policy_hashes_are_part_of_cross_split_leakage_audit():
    protocol = _prospective_protocol()
    protocol["contexts"][0]["candidate_policy_hashes"] = ["policy-shared"]
    protocol["contexts"][1]["candidate_policy_hashes"] = ["policy-shared"]
    with pytest.raises(ValueError, match="policy crosses"):
        validate_prospective_protocol(protocol)


def test_freeze_time_is_derived_from_timestamps_not_a_claimed_boolean():
    protocol = _prospective_protocol()
    protocol["candidate_fit_started_at_utc"] = "2026-02-28T00:00:00Z"
    protocol["split_frozen_before_candidate_fit"] = True
    with pytest.raises(ValueError, match="frozen before"):
        validate_prospective_protocol(protocol)


@pytest.mark.parametrize("fit_started_at", [
    "2026-02-28T00:00:00Z",
    "2026-03-01T00:00:00Z",
    "2026-03-01T01:00:00+01:00",
])
@pytest.mark.parametrize("claim", ["omitted", False, True])
def test_freeze_after_fit_start_is_rejected_whatever_the_claim_says(fit_started_at, claim):
    protocol = _prospective_protocol()
    protocol["candidate_fit_started_at_utc"] = fit_started_at
    if claim == "omitted":
        del protocol["split_frozen_before_candidate_fit"]
    else:
        protocol["split_frozen_before_candidate_fit"] = claim
    with pytest.raises(ValueError, match="frozen before"):
        validate_prospective_protocol(protocol)


def test_freeze_claim_is_optional_for_a_prospective_timeline():
    protocol = _prospective_protocol()
    del protocol["split_frozen_before_candidate_fit"]
    validate_prospective_protocol(protocol)


@pytest.mark.parametrize("claim", [False, None, 1, "true"])
def test_present_freeze_claim_must_be_literally_true(claim):
    protocol = _prospective_protocol()
    protocol["split_frozen_before_candidate_fit"] = claim
    with pytest.raises(ValueError, match="frozen before"):
        validate_prospective_protocol(protocol)


def test_checkpoint_parent_and_hash_types_are_strict():
    protocol = _prospective_protocol()
    protocol["checkpoint_lineage"][0]["parent_checkpoint_ids"] = "held-cp"
    with pytest.raises(ValueError, match="parent_checkpoint_ids"):
        validate_prospective_protocol(protocol)


@pytest.mark.parametrize("board", ["AsKhQd", "QdAsKh"])
def test_suit_isomorphic_boards_cannot_cross_splits(board):
    protocol = _prospective_protocol()
    protocol["contexts"][1]["board_key"] = board
    with pytest.raises(ValueError, match="board crosses"):
        validate_prospective_protocol(protocol)
    with pytest.raises(ValueError, match="leakage: board_key"):
        validate_no_leakage([
            {"board_key": "AcKdQh", "split": "training"},
            {"board_key": board, "split": "held_out"},
        ])


@pytest.mark.parametrize("board", ["AcAcQh", "AcKdQx", "board-a", "AcKd", None])
def test_invalid_physical_boards_are_rejected(board):
    protocol = _prospective_protocol()
    protocol["contexts"][0]["board_key"] = board
    with pytest.raises(ValueError, match="board_key"):
        validate_prospective_protocol(protocol)


@pytest.mark.parametrize("digest", ["+" + "a" * 63, "_" + "a" * 63, " " + "a" * 63])
def test_checkpoint_digest_must_be_exactly_hexadecimal(digest):
    protocol = _prospective_protocol()
    protocol["checkpoint_lineage"][0]["sha256"] = digest
    with pytest.raises(ValueError, match="SHA-256"):
        validate_prospective_protocol(protocol)


def test_historical_manifest_is_not_relabelled_as_prospective():
    manifest = build_manifest()
    assert manifest["split_frozen_before_candidate_fit"] is False
    assert manifest["summary"]["verified_held_out_scores"] == 0


@pytest.mark.parametrize("held_out_field", ["fitted_strategy_hash", "strategy_hash"])
def test_split_validator_rejects_a_reused_fitted_policy(held_out_field):
    base = {
        "profile_id": "a", "split": "development", "board_key": "AcKdQh",
        "tree_hash": "tree-a", "range_hashes": ["range-a"],
        "strategy_hash": "policy-a", "fitted_strategy_hash": "fitted-a",
    }
    other = {
        "profile_id": "b", "split": "held_out", "board_key": "AcKdJh",
        "tree_hash": "tree-b", "range_hashes": ["range-b"],
        "strategy_hash": "policy-b", "fitted_strategy_hash": "fitted-b",
        held_out_field: "fitted-a",
    }
    with pytest.raises(ValueError, match="leakage"):
        validate_no_leakage([base, other])


def test_historical_manifest_records_fitted_policy_identity():
    path = ROOT / "research/strategy_generalization/results/heldout-generalization-manifest-v1.json"
    manifest = build_manifest()
    assert all(row["fitted_strategy_hash"] for row in manifest["contexts"])
    assert json.loads(path.read_text(encoding="utf-8")) == manifest
