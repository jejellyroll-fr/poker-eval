"""Every rejection branch of the fixed-opponent evaluator fails closed (#555)."""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import fixed_opponent_ev as ev

TREE = {
    "schema": "pe-fixed-opponent-tree/v1",
    "root": "deal",
    "nodes": [
        {"id": "deal", "kind": "chance", "outcomes": [{"probability": 1.0, "child": "hero"}]},
        {"id": "hero", "kind": "decision", "player": 0, "actions": [
            {"id": "check", "child": "villain"},
            {"id": "bet", "child": "end"},
        ]},
        {"id": "villain", "kind": "decision", "player": 1, "actions": [
            {"id": "fold", "child": "end"},
            {"id": "call", "child": "end"},
        ]},
        {"id": "end", "kind": "terminal", "utility": [1, -1]},
    ],
}
HERO = {"hero": [0.5, 0.5]}
VILLAIN = {"villain": [0.25, 0.75]}


def _node(tree, node_id):
    return next(node for node in tree["nodes"] if node["id"] == node_id)


def _set(node_id, **values):
    return lambda tree: _node(tree, node_id).update(values)


TREE_CASES = [
    ("exactly schema, root, nodes", lambda t: t.update(extra=1)),
    ("root must be a non-empty string", lambda t: t.update(root="")),
    ("unsupported tree schema", lambda t: t.update(schema="pe-fixed-opponent-tree/v2")),
    ("non-empty list", lambda t: t.update(nodes={})),
    ("non-empty list", lambda t: t.update(nodes=[])),
    ("string id", lambda t: t["nodes"].append({"kind": "terminal", "utility": [0, 0]})),
    ("duplicate node id end", lambda t: t["nodes"].append(dict(_node(t, "end")))),
    ("terminal end has extra or missing", _set("end", note="x")),
    ("two finite utilities", _set("end", utility=[1])),
    ("(two finite utilities|utility contains a non-number)", _set("end", utility=[True, 0])),
    ("(two finite utilities|utility contains a non-finite number)",
     _set("end", utility=[float("inf"), 0])),
    ("chance node deal has extra or missing", _set("deal", note="x")),
    ("chance node deal has no outcomes", _set("deal", outcomes=[])),
    ("chance node deal has no outcomes", _set("deal", outcomes={"a": 1})),
    ("outcome is malformed", _set("deal", outcomes=[{"child": "hero"}])),
    ("invalid probability", _set("deal", outcomes=[{"probability": 1.5, "child": "hero"}])),
    ("non-number", _set("deal", outcomes=[{"probability": True, "child": "hero"}])),
    ("must sum to one", _set("deal", outcomes=[{"probability": 0.5, "child": "hero"}])),
    ("decision hero has extra or missing", _set("hero", note="x")),
    ("player must be 0 or 1", _set("hero", player=2)),
    ("player must be 0 or 1", _set("hero", player=True)),
    ("actions are malformed", _set("hero", actions=[])),
    ("actions are malformed", _set("hero", actions=[{"id": 1, "child": "end"}])),
    ("actions are malformed", _set("hero", actions=[{"id": "a", "child": "end", "x": 1}])),
    ("repeats an action id", _set("hero", actions=[{"id": "a", "child": "end"},
                                                  {"id": "a", "child": "villain"}])),
    ("unknown kind", _set("end", kind="leaf")),
    ("root does not name a node", lambda t: t.update(root="missing")),
    ("unknown child", _set("villain", actions=[{"id": "fold", "child": "nowhere"},
                                               {"id": "call", "child": "end"}])),
    ("contains a cycle", _set("villain", actions=[{"id": "fold", "child": "hero"},
                                                  {"id": "call", "child": "end"}])),
]


def test_reference_inputs_are_accepted():
    result = ev.evaluate_complete_profile(TREE, {0: HERO, 1: VILLAIN})
    assert result.root_values == (1.0, -1.0)


@pytest.mark.parametrize("message,mutate", TREE_CASES)
def test_each_malformed_tree_is_rejected_for_its_own_reason(message, mutate):
    tree = copy.deepcopy(TREE)
    mutate(tree)
    with pytest.raises(ev.FixedOpponentEVError, match=message if message.startswith("(") else re.escape(message)):
        ev.validate_tree(tree)


@pytest.mark.parametrize("message,policies", [
    ("policies must contain seats 0 and 1", {0: HERO}),
    ("policies must contain seats 0 and 1", {0: HERO, 1: VILLAIN, 2: {}}),
    ("policies must contain seats 0 and 1", {0: HERO, 1: None}),
    ("seat 0 policy must cover", {0: {}, 1: VILLAIN}),
    ("seat 1 policy must cover", {0: HERO, 1: {"villain": [0.5, 0.5], "hero": [1.0, 0.0]}}),
    ("must contain 2 probabilities", {0: {"hero": [1.0]}, 1: VILLAIN}),
    ("must contain 2 probabilities", {0: {"hero": {0: 0.5, 1: 0.5}}, 1: VILLAIN}),
    ("non-number", {0: {"hero": ["0.5", 0.5]}, 1: VILLAIN}),
    ("invalid probability", {0: {"hero": [-0.5, 1.5]}, 1: VILLAIN}),
    ("must sum to one", {0: {"hero": [0.5, 0.4999]}, 1: VILLAIN}),
])
def test_each_malformed_policy_is_rejected_for_its_own_reason(message, policies):
    with pytest.raises(ev.FixedOpponentEVError, match=re.escape(message)):
        ev.evaluate_complete_profile(TREE, policies)


@pytest.mark.parametrize("seat,opponent,candidates,message", [
    (2, VILLAIN, {"a": HERO}, "target seat and at least one candidate"),
    (True, HERO, {"a": VILLAIN}, "target seat and at least one candidate"),
    (0, VILLAIN, {}, "target seat and at least one candidate"),
    (0, None, {"a": HERO}, "target seat and at least one candidate"),
    (0, VILLAIN, {"": HERO}, "candidate names"),
    (0, VILLAIN, {"a": None}, "candidate names"),
])
def test_comparison_rejects_unusable_arguments(seat, opponent, candidates, message):
    with pytest.raises(ev.FixedOpponentEVError, match=re.escape(message)):
        ev.fixed_opponent_comparison(TREE, seat, opponent, candidates)
