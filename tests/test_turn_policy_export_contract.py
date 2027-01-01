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
    canonical_policy_sha256,
    canonical_range_sha256,
    canonical_sha256,
    canonical_tree_declaration_sha256,
    validate_turn_policy_export,
)


def fixture() -> dict:
    document = {
        "schema": SCHEMA,
        "producer_status": "unverified_native_claim",
        "policy_hash": "",
        "chance_semantics": "conditional_uniform_legal_river_per_private_hand_pair",
        "context": {
            "board": ["Kd", "Ks", "Td", "8h"],
            "pot": 20.0,
            "invested": [10.0, 10.0],
            "stacks": [100.0, 100.0],
            "big_blind": 1.0,
            "first_to_act": 0,
            "tree_hash": "",
            "range_hashes": ["", ""],
            "ranges": [
                {"hash": "", "combos": [
                    {"cards": "AsAhQsQh", "weight": 1.0},
                    {"cards": "KhKc9s9c", "weight": 2.0},
                ]},
                {"hash": "", "combos": [
                    {"cards": "AcAhKcKh", "weight": 1.0},
                    {"cards": "QcQdJdJh", "weight": 1.0},
                ]},
            ],
            "tree_node_declarations": [{
                "node_id": "turn/root", "actor": 0,
                "ordered_actions": ["check", "bet:half_pot"],
            }],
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
    for range_doc in document["context"]["ranges"]:
        range_doc["hash"] = canonical_range_sha256(range_doc["combos"])
    document["context"]["range_hashes"] = [
        range_doc["hash"] for range_doc in document["context"]["ranges"]
    ]
    document["context"]["tree_hash"] = canonical_tree_declaration_sha256(
        document["context"]["tree_node_declarations"]
    )
    document["policy_hash"] = canonical_policy_sha256(document["nodes"])
    document["export_hash"] = canonical_sha256(document)
    return document


def test_minimal_turn_policy_contract_accepts_complete_bound_policy_rows():
    assert validate_turn_policy_export(fixture())["schema"] == SCHEMA


@pytest.mark.parametrize("mutation", [
    lambda d: d.update(producer_status="native_solver_export"),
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
    document["unbound_metadata"] = "changed after freeze"
    with pytest.raises(TurnPolicyExportError, match="export hash"):
        validate_turn_policy_export(document)


def test_range_identity_is_card_order_and_numeric_notation_invariant():
    first = [{"cards": "AsAhQsQh", "weight": 1}]
    reordered = [{"cards": "QhAsQsAh", "weight": 1.0}]
    assert canonical_range_sha256(first) == canonical_range_sha256(reordered)


def test_contract_rejects_changed_range_after_hash_is_recomputed():
    document = fixture()
    document["context"]["ranges"][0]["combos"][0]["weight"] = 1.5
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    with pytest.raises(TurnPolicyExportError, match="range hash"):
        validate_turn_policy_export(document)


def test_contract_rejects_stale_policy_identity_after_hash_is_recomputed():
    document = fixture()
    document["nodes"][0]["combo_policy_rows"][0]["action_probabilities"] = [0.5, 0.5]
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    with pytest.raises(TurnPolicyExportError, match="policy hash"):
        validate_turn_policy_export(document)


@pytest.mark.parametrize("board", [
    ["xx", "yy", "zz", "ww"],
    ["Kd", "Ks", "Td", []],
])
def test_contract_rejects_malformed_board_cards(board):
    document = fixture()
    document["context"]["board"] = board
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    with pytest.raises(TurnPolicyExportError):
        validate_turn_policy_export(document)


def test_contract_rejects_duplicate_action_descriptors():
    document = fixture()
    document["nodes"][0]["ordered_actions"] = ["check", "check"]
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    with pytest.raises(TurnPolicyExportError, match="duplicate"):
        validate_turn_policy_export(document)


def test_contract_rejects_actions_not_bound_to_tree_declaration():
    document = fixture()
    document["nodes"][0]["ordered_actions"] = ["check", "bet:all_in"]
    document["policy_hash"] = canonical_policy_sha256(document["nodes"])
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    with pytest.raises(TurnPolicyExportError, match="declared tree actions"):
        validate_turn_policy_export(document)


def test_contract_rejects_ranges_without_compatible_positive_joint_mass():
    document = fixture()
    document["context"]["ranges"] = [
        {"hash": "", "combos": [
            {"cards": "AsAhKsKh", "weight": 1.0},
        ]},
        {"hash": "", "combos": [
            {"cards": "AsAdKsKd", "weight": 1.0},
        ]},
    ]
    for range_doc in document["context"]["ranges"]:
        range_doc["hash"] = canonical_range_sha256(range_doc["combos"])
    document["context"]["range_hashes"] = [
        entry["hash"] for entry in document["context"]["ranges"]
    ]
    document["nodes"][0]["actor"] = 0
    document["nodes"][0]["combo_policy_rows"] = [
        {"cards": "AsAhKsKh", "action_probabilities": [0.5, 0.5]},
    ]
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    with pytest.raises(TurnPolicyExportError, match="compatible"):
        validate_turn_policy_export(document)


def test_contract_does_not_claim_unverified_native_provenance():
    document = fixture()
    document["producer_status"] = "unverified_native_claim"
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    validated = validate_turn_policy_export(document)
    assert validated["provenance_status"] == "UNVERIFIED"


def _rebound(document):
    """Recompute every hash so that only the mutated value can be rejected."""
    document["context"]["tree_hash"] = canonical_tree_declaration_sha256(
        document["context"]["tree_node_declarations"]
    )
    document["policy_hash"] = canonical_policy_sha256(document["nodes"])
    document["export_hash"] = canonical_sha256({
        key: value for key, value in document.items() if key != "export_hash"
    })
    return document


@pytest.mark.parametrize("actor", [0.0, False, "0"])
@pytest.mark.parametrize("location", ["node", "declaration", "both"])
def test_contract_requires_an_integer_actor(actor, location):
    document = fixture()
    if location in ("node", "both"):
        document["nodes"][0]["actor"] = actor
    if location in ("declaration", "both"):
        document["context"]["tree_node_declarations"][0]["actor"] = actor
    with pytest.raises(TurnPolicyExportError):
        validate_turn_policy_export(_rebound(document))


@pytest.mark.parametrize("seat", [0.0, True])
def test_contract_requires_an_integer_first_to_act(seat):
    document = fixture()
    document["context"]["first_to_act"] = seat
    with pytest.raises(TurnPolicyExportError, match="first_to_act"):
        validate_turn_policy_export(_rebound(document))


@pytest.mark.parametrize("mutation", [
    lambda d: d["context"].update(pot=10 ** 400),
    lambda d: d["context"].update(stacks=[10 ** 400, 100.0]),
    lambda d: d["nodes"][0]["combo_policy_rows"][0].update(action_probabilities=[10 ** 400, 0]),
])
def test_contract_rejects_integers_beyond_float_range(mutation):
    document = fixture()
    mutation(document)
    with pytest.raises(TurnPolicyExportError):
        validate_turn_policy_export(_rebound(document))
