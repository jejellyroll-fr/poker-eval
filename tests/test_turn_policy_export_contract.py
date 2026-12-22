from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from turn_policy_export_contract import (
    SCHEMA,
    TurnPolicyExportError,
    canonical_sha256,
    validate_turn_policy_export,
)


def fixture() -> dict:
    document = {
        "schema": SCHEMA,
        "producer_status": "native_solver_export",
        "policy_hash": "sha256:" + "a" * 64,
        "chance_semantics": "conditional_uniform_legal_river_per_private_hand_pair",
        "context": {
            "board": ["Kd", "Ks", "Td", "8h"],
            "pot": 20.0,
            "invested": [10.0, 10.0],
            "stacks": [100.0, 100.0],
            "big_blind": 1.0,
            "first_to_act": 0,
            "tree_hash": "sha256:" + "b" * 64,
            "range_hashes": ["sha256:" + "c" * 64, "sha256:" + "d" * 64],
            "ranges": [
                {"hash": "sha256:" + "c" * 64, "combos": [
                    {"cards": "AsAhQsQh", "weight": 1.0},
                    {"cards": "KhKc9s9c", "weight": 2.0},
                ]},
                {"hash": "sha256:" + "d" * 64, "combos": [
                    {"cards": "AcAhKcKh", "weight": 1.0},
                    {"cards": "QcQdJdJh", "weight": 1.0},
                ]},
            ],
        },
        "nodes": [{
            "node_id": "turn/root",
            "actor": 0,
            "ordered_actions": ["check", "bet:half_pot"],
            "combo_policy_rows": [
                {"cards": "AsAhQsQh", "action_probabilities": [0.25, 0.75]},
                {"cards": "KhKc9s9c", "action_probabilities": [0.8, 0.2]},
            ],
        }],
    }
    document["export_hash"] = canonical_sha256(document)
    return document


def test_minimal_turn_policy_contract_accepts_complete_bound_policy_rows():
    assert validate_turn_policy_export(fixture())["schema"] == SCHEMA


@pytest.mark.parametrize("mutation", [
    lambda d: d.update(producer_status="heuristic"),
    lambda d: d["context"].update(board=["Kd", "Ks", "Td"]),
    lambda d: d["context"].update(range_hashes=["sha256:" + "d" * 64, "sha256:" + "c" * 64]),
    lambda d: d["nodes"][0]["combo_policy_rows"].pop(),
    lambda d: d["nodes"][0]["combo_policy_rows"][0].update(action_probabilities=[0.1, 0.1]),
])
def test_contract_rejects_unproven_or_incomplete_rows(mutation):
    document = copy.deepcopy(fixture())
    mutation(document)
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    with pytest.raises(TurnPolicyExportError):
        validate_turn_policy_export(document)


def test_contract_rejects_stale_export_hash():
    document = fixture()
    document["policy_hash"] = "sha256:" + "e" * 64
    with pytest.raises(TurnPolicyExportError, match="export hash"):
        validate_turn_policy_export(document)
