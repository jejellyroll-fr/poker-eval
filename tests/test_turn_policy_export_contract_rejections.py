"""Every rejection branch of the turn-policy export validator fails closed (#555)."""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))
sys.path.insert(0, str(ROOT / "tests"))

import turn_policy_export_contract as contract
from test_turn_policy_export_contract import fixture


def _rebind(document):
    """Recompute every hash that can still be computed, so that only the
    mutated field is wrong."""
    try:
        context = document["context"]
        for range_doc in context["ranges"]:
            range_doc["hash"] = contract.canonical_range_sha256(range_doc["combos"])
        context["range_hashes"] = [entry["hash"] for entry in context["ranges"]]
    except (contract.TurnPolicyExportError, KeyError, TypeError):
        pass
    try:
        document["context"]["tree_hash"] = contract.canonical_tree_declaration_sha256(
            document["context"]["tree_node_declarations"])
    except (contract.TurnPolicyExportError, KeyError, TypeError):
        pass
    try:
        document["policy_hash"] = contract.canonical_policy_sha256(document["nodes"])
    except (contract.TurnPolicyExportError, KeyError, TypeError, AttributeError):
        pass
    document["export_hash"] = contract.canonical_sha256(
        {key: value for key, value in document.items() if key != "export_hash"})


def _context(**values):
    return lambda d: d["context"].update(values)


def _node(**values):
    return lambda d: d["nodes"][0].update(values)


def _row(**values):
    return lambda d: d["nodes"][0]["combo_policy_rows"][0].update(values)


def _declaration(**values):
    return lambda d: d["context"]["tree_node_declarations"][0].update(values)


def _combo(**values):
    return lambda d: d["context"]["ranges"][0]["combos"][0].update(values)


def _second_node(d):
    d["context"]["tree_node_declarations"].append(
        {"node_id": "turn/other", "actor": 1, "ordered_actions": ["check", "bet"]})


BEFORE_REBIND = [
    ("unsupported turn policy export schema", lambda d: d.update(schema="x")),
    ("missing game context", lambda d: d.update(context=None)),
    ("turn board must contain four", _context(board="KdKsTd8h")),
    ("malformed card", _context(board=["Kd", "Ks", "Td", "1h"])),
    ("turn board must contain four", _context(board=["Kd", "Kd", "Td", "8h"])),
    ("tree node declarations are required", _context(tree_node_declarations=[])),
    ("tree node declaration is malformed", _declaration(actor=2)),
    ("tree node declaration is malformed", _declaration(ordered_actions=["check"])),
    ("tree node declaration is malformed", _declaration(ordered_actions=["check", "check"])),
    ("tree node declaration is malformed", _declaration(ordered_actions=["check", ""])),
    ("pot must be finite and positive", _context(pot=0)),
    ("big_blind must be finite and positive", _context(big_blind=True)),
    ("invested must have two", _context(invested=[1.0])),
    ("stacks must have two", _context(stacks=[-1.0, 1.0])),
    ("invalid first_to_act", _context(first_to_act=2)),
    ("chance semantics", lambda d: d.update(chance_semantics="sampled")),
    ("two ordered private ranges", lambda d: d["context"]["ranges"].pop()),
    ("seat 0 range combos are missing",
     lambda d: d["context"]["ranges"][0].update(combos=[])),
    ("must encode exactly 4 cards", _combo(cards="AsAhQs")),
    ("malformed or duplicate cards", _combo(cards="AsAsQsQh")),
    ("duplicate physical combo", lambda d: d["context"]["ranges"][0]["combos"].append(
        {"cards": "AhAsQhQs", "weight": 1.0})),
    ("must be a finite number", _combo(weight="1")),
    ("finite nonnegative number", _combo(weight=-1.0)),
    ("no compatible positive joint mass", lambda d: [
        combo.update(weight=0.0) for combo in d["context"]["ranges"][1]["combos"]]),
    ("turn export requires decision nodes", lambda d: d.update(nodes=[])),
    ("malformed node declaration", _node(node_id=7)),
    ("duplicate decision node", lambda d: d["nodes"].append(copy.deepcopy(d["nodes"][0]))),
    ("has invalid ordered actions", _node(ordered_actions=["check"])),
    ("has duplicate ordered actions", _node(ordered_actions=["check", "check"])),
    ("has invalid actor", _node(actor=2)),
    ("differs from its declared tree actions", _node(node_id="turn/unknown")),
    ("differs from its declared tree actions",
     _node(ordered_actions=["bet:half_pot", "check"])),
    ("does not cover every actor combo",
     lambda d: d["nodes"][0]["combo_policy_rows"].pop()),
    ("has an unknown combo row", _row(cards="2c2d3c3d")),
    ("has duplicate combo rows", _row(cards="KhKc9s9c")),
    ("action width differs", _row(action_probabilities=[1.0])),
    ("has invalid probabilities", _row(action_probabilities=[True, 0.0])),
    ("has invalid probabilities", _row(action_probabilities=[-0.5, 1.5])),
    ("probabilities do not sum to one", _row(action_probabilities=[0.5, 0.4])),
    ("do not cover the declared tree nodes", _second_node),
]

AFTER_REBIND = [
    ("tree hash does not bind", _context(tree_hash="sha256:" + "0" * 64)),
    ("missing tree_hash", _context(tree_hash="0" * 64)),
    ("missing frozen policy hash", lambda d: d.update(policy_hash="none")),
    ("policy hash does not bind", lambda d: d.update(policy_hash="sha256:" + "0" * 64)),
    ("seat 1 range hash is missing",
     lambda d: d["context"]["ranges"][1].update(hash="none")),
    ("seat 1 range hash does not bind",
     lambda d: d["context"]["ranges"][1].update(hash="sha256:" + "0" * 64)),
    ("ordered range hash list differs",
     lambda d: d["context"]["range_hashes"].reverse()),
    ("export hash does not match", lambda d: d.update(export_hash="sha256:" + "0" * 64)),
]


@pytest.mark.parametrize("message,mutate", BEFORE_REBIND)
def test_each_invalid_document_is_rejected_for_its_own_reason(message, mutate):
    document = fixture()
    mutate(document)
    _rebind(document)
    with pytest.raises(contract.TurnPolicyExportError, match=re.escape(message)):
        contract.validate_turn_policy_export(document)


@pytest.mark.parametrize("message,mutate", AFTER_REBIND)
def test_each_stale_hash_is_rejected(message, mutate):
    document = fixture()
    mutate(document)
    with pytest.raises(contract.TurnPolicyExportError, match=re.escape(message)):
        contract.validate_turn_policy_export(document)


def test_root_actor_matches_first_to_act():
    document = fixture()
    document["context"]["first_to_act"] = 1
    _rebind(document)
    with pytest.raises(contract.TurnPolicyExportError, match="root actor"):
        contract.validate_turn_policy_export(document)


def test_range_identity_preserves_all_integer_digits():
    first = [{"cards": "AsAhQsQh", "weight": 123456789012345678901234567890}]
    second = [{"cards": "AsAhQsQh", "weight": 123456789012345678901234567891}]
    assert contract.canonical_range_sha256(first) != contract.canonical_range_sha256(second)


def test_nonfinite_extra_metadata_is_rejected_explicitly():
    document = fixture()
    document["metadata"] = {"score": float("nan")}
    with pytest.raises(contract.TurnPolicyExportError):
        contract.validate_turn_policy_export(document)
