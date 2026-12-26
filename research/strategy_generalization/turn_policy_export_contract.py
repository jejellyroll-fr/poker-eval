"""Validator prototype for the broader solver-derived PLO4 turn export.

The native lane emits a smaller fixed-bet row format. This validator describes
the additional history, node, and chance fields needed for multi-street
composition. No native producer emits this document; accepted provenance is
reported as unverified. It never creates policy probabilities from hand
features.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

SCHEMA = "pe-plo4-turn-policy-export/v1"
_SHA256 = re.compile(r"^sha256:[0-9a-f]{64}$")
_CARD = re.compile(r"^[2-9TJQKA][cdhs]$")


class TurnPolicyExportError(ValueError):
    """The proposed turn-policy export is invalid or incomplete."""


def _is_seat(value: Any) -> bool:
    """Seats index the ranges: ``0.0`` and ``False`` compare equal but are not seats."""
    return type(value) is int and value in (0, 1)


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _card_tuple(value: Any, label: str, expected: int) -> tuple[str, ...]:
    if not isinstance(value, str) or len(value) != expected * 2:
        raise TurnPolicyExportError(f"{label} must encode exactly {expected} cards")
    cards = tuple(value[offset:offset + 2] for offset in range(0, len(value), 2))
    if any(not _CARD.fullmatch(card) for card in cards) or len(set(cards)) != expected:
        raise TurnPolicyExportError(f"{label} contains malformed or duplicate cards")
    return cards


def _decimal_token(value: Any, label: str, *, nonnegative: bool = True) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TurnPolicyExportError(f"{label} must be a finite number")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise TurnPolicyExportError(f"{label} must be a finite number") from None
    if not number.is_finite() or (nonnegative and number < 0):
        raise TurnPolicyExportError(f"{label} must be a finite nonnegative number")
    # Decimal.normalize() rounds using the active context precision. Preserve
    # every input digit so distinct range weights cannot share an identity.
    if number.is_zero():
        return "0"
    token = format(number, "f")
    return token.rstrip("0").rstrip(".") if "." in token else token


def canonical_sha256(value: Any) -> str:
    try:
        payload = json.dumps(value, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise TurnPolicyExportError("canonical content must be finite JSON") from None
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def canonical_range_sha256(combos: Any) -> str:
    if not isinstance(combos, list):
        raise TurnPolicyExportError("range combos must be a list")
    canonical = []
    seen: set[tuple[str, ...]] = set()
    for index, combo in enumerate(combos):
        if not isinstance(combo, dict):
            raise TurnPolicyExportError("range combo must be an object")
        cards = _card_tuple(combo.get("cards"), f"range combo {index}", 4)
        identity = tuple(sorted(cards))
        if identity in seen:
            raise TurnPolicyExportError("range contains a duplicate physical combo")
        seen.add(identity)
        canonical.append({
            "cards": "".join(identity),
            "weight": _decimal_token(combo.get("weight"), f"range combo {index} weight"),
        })
    return canonical_sha256({"schema": "pe-plo4-weighted-range/v1", "combos": sorted(
        canonical, key=lambda row: row["cards"]
    )})


def canonical_policy_sha256(nodes: Any) -> str:
    if not isinstance(nodes, list):
        raise TurnPolicyExportError("policy nodes must be a list")
    canonical_nodes = []
    for node in nodes:
        if not isinstance(node, dict):
            raise TurnPolicyExportError("policy node must be an object")
        rows = []
        for row in node.get("combo_policy_rows", []):
            cards = _card_tuple(row.get("cards") if isinstance(row, dict) else None,
                                "policy combo", 4)
            probabilities = row.get("action_probabilities")
            if not isinstance(probabilities, list):
                raise TurnPolicyExportError("policy probabilities must be a list")
            rows.append({
                "cards": "".join(sorted(cards)),
                "action_probabilities": [
                    _decimal_token(p, "policy probability") for p in probabilities
                ],
            })
        canonical_nodes.append({
            "node_id": node.get("node_id"),
            "actor": node.get("actor"),
            "ordered_actions": node.get("ordered_actions"),
            "combo_policy_rows": sorted(rows, key=lambda row: row["cards"]),
        })
    return canonical_sha256({"schema": "pe-plo4-turn-policy/v1", "nodes": sorted(
        canonical_nodes, key=lambda node: str(node["node_id"])
    )})


def canonical_tree_declaration_sha256(nodes: Any) -> str:
    if not isinstance(nodes, list):
        raise TurnPolicyExportError("tree node declarations must be a list")
    declarations = []
    for node in nodes:
        if not isinstance(node, dict):
            raise TurnPolicyExportError("tree node declaration must be an object")
        declarations.append({
            "node_id": node.get("node_id"),
            "actor": node.get("actor"),
            "ordered_actions": node.get("ordered_actions"),
        })
    return canonical_sha256({"schema": "pe-plo4-tree-declarations/v1", "nodes": sorted(
        declarations, key=lambda node: str(node["node_id"])
    )})


def validate_turn_policy_export(document: Any) -> dict[str, Any]:
    """Validate complete per-combo action rows for one explicit turn context."""
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        raise TurnPolicyExportError("unsupported turn policy export schema")
    if document.get("producer_status") != "unverified_native_claim":
        raise TurnPolicyExportError("native provenance is not independently verified")
    context = document.get("context")
    if not isinstance(context, dict):
        raise TurnPolicyExportError("missing game context")
    board = context.get("board")
    if not isinstance(board, list) or len(board) != 4:
        raise TurnPolicyExportError("turn board must contain four distinct cards")
    board_cards = tuple(board)
    if any(not isinstance(card, str) or not _CARD.fullmatch(card) for card in board_cards):
        raise TurnPolicyExportError("turn board contains a malformed card")
    if len(set(board_cards)) != 4:
        raise TurnPolicyExportError("turn board must contain four distinct cards")
    for key in ("tree_hash",):
        if not isinstance(context.get(key), str) or not _SHA256.fullmatch(context[key]):
            raise TurnPolicyExportError(f"missing {key}")
    tree_declarations = context.get("tree_node_declarations")
    if not isinstance(tree_declarations, list) or not tree_declarations:
        raise TurnPolicyExportError("tree node declarations are required")
    if context["tree_hash"] != canonical_tree_declaration_sha256(tree_declarations):
        raise TurnPolicyExportError("tree hash does not bind declared nodes")
    declared_nodes: dict[str, dict[str, Any]] = {}
    for declaration in tree_declarations:
        if (not isinstance(declaration, dict) or not isinstance(declaration.get("node_id"), str)
                or not declaration["node_id"] or declaration["node_id"] in declared_nodes
                or not _is_seat(declaration.get("actor"))
                or not isinstance(declaration.get("ordered_actions"), list)
                or len(declaration["ordered_actions"]) < 2
                or not all(isinstance(action, str) and action
                           for action in declaration["ordered_actions"])
                or len(set(declaration["ordered_actions"])) != len(declaration["ordered_actions"])):
            raise TurnPolicyExportError("tree node declaration is malformed")
        declared_nodes[declaration["node_id"]] = declaration
    for key in ("pot", "big_blind"):
        value = context.get(key)
        if not _is_finite_number(value) or value <= 0:
            raise TurnPolicyExportError(f"{key} must be finite and positive")
    for key in ("invested", "stacks"):
        values = context.get(key)
        if (not isinstance(values, list) or len(values) != 2 or
                any(not _is_finite_number(v) or v < 0 for v in values)):
            raise TurnPolicyExportError(f"{key} must have two finite nonnegative values")
    if not _is_seat(context.get("first_to_act")):
        raise TurnPolicyExportError("invalid first_to_act")
    root = declared_nodes.get("turn/root")
    if root is None or root["actor"] != context.get("first_to_act"):
        raise TurnPolicyExportError("turn/root actor must match first_to_act")
    if document.get("chance_semantics") != "conditional_uniform_legal_river_per_private_hand_pair":
        raise TurnPolicyExportError("unsupported turn-to-river chance semantics")
    if not isinstance(document.get("policy_hash"), str) or not _SHA256.fullmatch(
        document["policy_hash"]
    ):
        raise TurnPolicyExportError("missing frozen policy hash")
    ranges = context.get("ranges")
    if not isinstance(ranges, list) or len(ranges) != 2:
        raise TurnPolicyExportError("two ordered private ranges are required")
    parsed_ranges: list[list[tuple[tuple[str, ...], Decimal]]] = []
    for seat, range_doc in enumerate(ranges):
        if (not isinstance(range_doc, dict) or not isinstance(range_doc.get("hash"), str)
                or not _SHA256.fullmatch(range_doc["hash"])):
            raise TurnPolicyExportError(f"seat {seat} range hash is missing")
        combos = range_doc.get("combos")
        if not isinstance(combos, list) or not combos:
            raise TurnPolicyExportError(f"seat {seat} range combos are missing")
        seen: set[tuple[str, ...]] = set()
        parsed_rows: list[tuple[tuple[str, ...], Decimal]] = []
        for combo in combos:
            if not isinstance(combo, dict):
                raise TurnPolicyExportError(f"seat {seat} has malformed ordered combos")
            cards = _card_tuple(combo.get("cards"), f"seat {seat} combo", 4)
            identity = tuple(sorted(cards))
            if identity in seen:
                raise TurnPolicyExportError(f"seat {seat} has a duplicate physical combo")
            seen.add(identity)
            weight = Decimal(_decimal_token(combo.get("weight"), f"seat {seat} combo weight"))
            if any(card in board_cards for card in cards):
                parsed_rows.append((cards, Decimal(0)))
            else:
                parsed_rows.append((cards, weight))
        if range_doc["hash"] != canonical_range_sha256(combos):
            raise TurnPolicyExportError(f"seat {seat} range hash does not bind its canonical combos")
        parsed_ranges.append(parsed_rows)
    if context.get("range_hashes") != [entry["hash"] for entry in ranges]:
        raise TurnPolicyExportError("ordered range hash list differs from range declarations")

    compatible_positive_mass = False
    for hand0, weight0 in parsed_ranges[0]:
        if weight0 <= 0:
            continue
        for hand1, weight1 in parsed_ranges[1]:
            if weight1 > 0 and not set(hand0).intersection(hand1):
                compatible_positive_mass = True
                break
        if compatible_positive_mass:
            break
    if not compatible_positive_mass:
        raise TurnPolicyExportError("ranges have no compatible positive joint mass")

    nodes = document.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise TurnPolicyExportError("turn export requires decision nodes")
    node_ids: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("node_id"), str):
            raise TurnPolicyExportError("malformed node declaration")
        node_id = node["node_id"]
        if not node_id or node_id in node_ids:
            raise TurnPolicyExportError("duplicate decision node")
        node_ids.add(node_id)
        actions = node.get("ordered_actions")
        if not isinstance(actions, list) or len(actions) < 2 or not all(
            isinstance(action, str) and action for action in actions
        ):
            raise TurnPolicyExportError(f"{node_id} has invalid ordered actions")
        if len(set(actions)) != len(actions):
            raise TurnPolicyExportError(f"{node_id} has duplicate ordered actions")
        actor = node.get("actor")
        if not _is_seat(actor):
            raise TurnPolicyExportError(f"{node_id} has invalid actor")
        declaration = declared_nodes.get(node_id)
        if declaration is None or declaration["actor"] != actor or declaration["ordered_actions"] != actions:
            raise TurnPolicyExportError(f"{node_id} differs from its declared tree actions")
        expected_cards = {tuple(sorted(_card_tuple(combo["cards"], "range combo", 4)))
                          for combo in ranges[actor]["combos"]}
        rows = node.get("combo_policy_rows")
        if not isinstance(rows, list) or len(rows) != len(expected_cards):
            raise TurnPolicyExportError(f"{node_id} does not cover every actor combo")
        row_cards: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                raise TurnPolicyExportError(f"{node_id} has an unknown combo row")
            cards = _card_tuple(row.get("cards"), f"{node_id} policy combo", 4)
            identity = tuple(sorted(cards))
            if identity not in expected_cards:
                raise TurnPolicyExportError(f"{node_id} has an unknown combo row")
            if identity in row_cards:
                raise TurnPolicyExportError(f"{node_id} has duplicate combo rows")
            row_cards.add(identity)
            probabilities = row.get("action_probabilities")
            if not isinstance(probabilities, list) or len(probabilities) != len(actions):
                raise TurnPolicyExportError(f"{node_id}/{cards} action width differs")
            if any(not _is_finite_number(p) or p < 0 for p in probabilities):
                raise TurnPolicyExportError(f"{node_id}/{cards} has invalid probabilities")
            if not math.isclose(sum(probabilities), 1.0, rel_tol=0.0, abs_tol=1e-10):
                raise TurnPolicyExportError(f"{node_id}/{cards} probabilities do not sum to one")
    if document.get("policy_hash") != canonical_policy_sha256(nodes):
        raise TurnPolicyExportError("policy hash does not bind canonical action rows")
    if node_ids != set(declared_nodes):
        raise TurnPolicyExportError("policy nodes do not cover the declared tree nodes")
    expected_hash = canonical_sha256({key: value for key, value in document.items()
                                      if key != "export_hash"})
    if document.get("export_hash") != expected_hash:
        raise TurnPolicyExportError("export hash does not match canonical content")
    validated = dict(document)
    validated["provenance_status"] = "UNVERIFIED"
    return validated
