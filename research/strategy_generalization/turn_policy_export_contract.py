"""Validator prototype for the broader solver-derived PLO4 turn export.

The native lane emits a smaller fixed-bet row format; this validator describes
the additional history, node, and chance fields needed for multi-street
composition. It never creates policy probabilities from hand features.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

SCHEMA = "pe-plo4-turn-policy-export/v1"
_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")
_CARD = re.compile(r"^[2-9TJQKA][cdhs]$")


class TurnPolicyExportError(ValueError):
    """The proposed turn-policy export is invalid or incomplete."""


def canonical_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def validate_turn_policy_export(document: Any) -> dict[str, Any]:
    """Validate complete per-combo action rows for one explicit turn context."""
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        raise TurnPolicyExportError("unsupported turn policy export schema")
    if document.get("producer_status") != "native_solver_export":
        raise TurnPolicyExportError("document is not a native solver policy export")
    context = document.get("context")
    if not isinstance(context, dict):
        raise TurnPolicyExportError("missing game context")
    board = context.get("board")
    if not isinstance(board, list) or len(board) != 4 or len(set(board)) != 4:
        raise TurnPolicyExportError("turn board must contain four distinct cards")
    for key in ("tree_hash",):
        if not isinstance(context.get(key), str) or not _SHA256.fullmatch(context[key]):
            raise TurnPolicyExportError(f"missing {key}")
    for key in ("pot", "big_blind"):
        value = context.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise TurnPolicyExportError(f"{key} must be finite and positive")
    for key in ("invested", "stacks"):
        values = context.get(key)
        if (not isinstance(values, list) or len(values) != 2 or
                any(isinstance(v, bool) or not isinstance(v, (int, float)) or
                    not math.isfinite(v) or v < 0 for v in values)):
            raise TurnPolicyExportError(f"{key} must have two finite nonnegative values")
    if context.get("first_to_act") not in (0, 1):
        raise TurnPolicyExportError("invalid first_to_act")
    if document.get("chance_semantics") != "conditional_uniform_legal_river_per_private_hand_pair":
        raise TurnPolicyExportError("unsupported turn-to-river chance semantics")
    if not isinstance(document.get("policy_hash"), str) or not _SHA256.fullmatch(
        document["policy_hash"]
    ):
        raise TurnPolicyExportError("missing frozen policy hash")
    ranges = context.get("ranges")
    if not isinstance(ranges, list) or len(ranges) != 2:
        raise TurnPolicyExportError("two ordered private ranges are required")
    for seat, range_doc in enumerate(ranges):
        if (not isinstance(range_doc, dict) or not isinstance(range_doc.get("hash"), str)
                or not _SHA256.fullmatch(range_doc["hash"])):
            raise TurnPolicyExportError(f"seat {seat} range hash is missing")
        combos = range_doc.get("combos")
        if not isinstance(combos, list) or not combos:
            raise TurnPolicyExportError(f"seat {seat} range combos are missing")
        seen: set[str] = set()
        for combo in combos:
            if (not isinstance(combo, dict) or not isinstance(combo.get("cards"), str)
                    or len(combo["cards"]) != 8
                    or any(not _CARD.fullmatch(combo["cards"][i:i + 2]) for i in range(0, 8, 2))
                    or len({combo["cards"][i:i + 2] for i in range(0, 8, 2)}) != 4
                    or combo["cards"] in seen or not isinstance(combo.get("weight"), (int, float))
                    or isinstance(combo.get("weight"), bool) or not math.isfinite(combo["weight"])
                    or combo["weight"] < 0):
                raise TurnPolicyExportError(f"seat {seat} has malformed ordered combos")
            seen.add(combo["cards"])
    if context.get("range_hashes") != [entry["hash"] for entry in ranges]:
        raise TurnPolicyExportError("ordered range hash list differs from range declarations")

    nodes = document.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise TurnPolicyExportError("turn export requires decision nodes")
    node_ids: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("node_id"), str):
            raise TurnPolicyExportError("malformed node declaration")
        node_id = node["node_id"]
        if node_id in node_ids:
            raise TurnPolicyExportError("duplicate decision node")
        node_ids.add(node_id)
        actions = node.get("ordered_actions")
        if not isinstance(actions, list) or len(actions) < 2 or not all(
            isinstance(action, str) and action for action in actions
        ):
            raise TurnPolicyExportError(f"{node_id} has invalid ordered actions")
        actor = node.get("actor")
        if actor not in (0, 1):
            raise TurnPolicyExportError(f"{node_id} has invalid actor")
        expected_cards = {combo["cards"] for combo in ranges[actor]["combos"]}
        rows = node.get("combo_policy_rows")
        if not isinstance(rows, list) or len(rows) != len(expected_cards):
            raise TurnPolicyExportError(f"{node_id} does not cover every actor combo")
        row_cards: set[str] = set()
        for row in rows:
            if not isinstance(row, dict) or row.get("cards") not in expected_cards:
                raise TurnPolicyExportError(f"{node_id} has an unknown combo row")
            cards = row["cards"]
            if cards in row_cards:
                raise TurnPolicyExportError(f"{node_id} has duplicate combo rows")
            row_cards.add(cards)
            probabilities = row.get("action_probabilities")
            if not isinstance(probabilities, list) or len(probabilities) != len(actions):
                raise TurnPolicyExportError(f"{node_id}/{cards} action width differs")
            if any(isinstance(p, bool) or not isinstance(p, (int, float)) or
                   not math.isfinite(p) or p < 0 for p in probabilities):
                raise TurnPolicyExportError(f"{node_id}/{cards} has invalid probabilities")
            if not math.isclose(sum(probabilities), 1.0, rel_tol=0.0, abs_tol=1e-10):
                raise TurnPolicyExportError(f"{node_id}/{cards} probabilities do not sum to one")
    expected_hash = canonical_sha256({key: value for key, value in document.items()
                                      if key != "export_hash"})
    if document.get("export_hash") != expected_hash:
        raise TurnPolicyExportError("export hash does not match canonical content")
    return document
