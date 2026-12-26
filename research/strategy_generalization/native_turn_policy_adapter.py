"""Adapt the bounded native fixed-bet rows to the research validation contract.

The adapter checks range hashes and the declared combo ordering. It cannot
establish native provenance or independently verify the solver's tree.
"""

from __future__ import annotations

import hashlib
import math
import struct
from typing import Any

from turn_policy_export_contract import (
    SCHEMA,
    TurnPolicyExportError,
    canonical_policy_sha256,
    canonical_range_sha256,
    canonical_sha256,
    canonical_tree_declaration_sha256,
    validate_turn_policy_export,
)

_RANKS = "23456789TJQKA"
_SUITS = "cdhs"


def _number(value: Any) -> bool:
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _cards(mask: int) -> str:
    return "".join(
        _RANKS[i % 13] + _SUITS[i // 13] for i in range(52) if mask & (1 << i)
    )


def _native_range(rows: Any, seat: int, board: set[str]) -> dict[str, Any]:
    if (
        not isinstance(rows, dict)
        or type(rows.get("seat")) is not int
        or rows["seat"] != seat
    ):
        raise TurnPolicyExportError("native ranges must be seat ordered")
    combos = rows.get("combos")
    if not isinstance(combos, list) or not combos or len(combos) > 4096:
        raise TurnPolicyExportError("native range must contain combos")
    text = [f"pe-plo4-weighted-range/v1|{len(combos)}|"]
    converted = []
    previous = -1
    for combo in combos:
        if not isinstance(combo, dict):
            raise TurnPolicyExportError("invalid native combo")
        mask_text, weight = combo.get("cards_mask"), combo.get("weight")
        if (
            not isinstance(mask_text, str)
            or len(mask_text) != 18
            or not mask_text.startswith("0x")
            or any(c not in "0123456789abcdef" for c in mask_text[2:])
        ):
            raise TurnPolicyExportError("invalid native combo mask")
        mask = int(mask_text, 16)
        if (
            mask <= previous
            or mask >= (1 << 52)
            or mask.bit_count() != 4
            or not _number(weight)
            or weight < 0
        ):
            raise TurnPolicyExportError("invalid or unordered native combo")
        cards = _cards(mask)
        if any(cards[i : i + 2] in board for i in range(0, 8, 2)):
            raise TurnPolicyExportError("native combo collides with board")
        bits = struct.unpack(">Q", struct.pack(">d", float(weight)))[0]
        indices = ",".join(str(i) for i in range(52) if mask & (1 << i))
        text.append(f"[{indices}]:{bits:016x};")
        converted.append({"cards": cards, "weight": weight})
        previous = mask
    expected = "sha256:" + hashlib.sha256("".join(text).encode()).hexdigest()
    if rows.get("hash") != expected:
        raise TurnPolicyExportError("native range hash mismatch")
    return {"hash": canonical_range_sha256(converted), "combos": converted}


def adapt_native_turn_policy(native: Any) -> dict[str, Any]:
    """Validate and translate new canonical-index exports. Legacy v1 rows lack
    an ordering guarantee and are deliberately rejected without separate
    provenance. Missing solver rows are rejected rather than treated as learned.
    """
    if (
        not isinstance(native, dict)
        or native.get("schema") != "pe-plo4-turn-average-policy-rows/v1"
        or native.get("producer_status") != "native_solver_export"
        or native.get("scope") != "fixed_bet_turn_state_check_bet_fold_call"
        or native.get("combo_order_contract") != "canonical_numeric_mask_index/v1"
        or native.get("chance_semantics")
        != "uniform_legal_river_per_compatible_hand_pair"
    ):
        raise TurnPolicyExportError("unsupported native turn export or combo ordering")
    board = native.get("board")
    if (
        not isinstance(board, str)
        or len(board) != 8
        or any(
            board[i] not in _RANKS or board[i + 1] not in _SUITS for i in range(0, 8, 2)
        )
    ):
        raise TurnPolicyExportError("invalid native turn board")
    board_cards = [board[i : i + 2] for i in range(0, 8, 2)]
    if len(set(board_cards)) != 4:
        raise TurnPolicyExportError("duplicate native turn card")
    first = native.get("first_to_act")
    if type(first) is not int or first not in (0, 1):
        raise TurnPolicyExportError("invalid native first actor")
    if not _number(native.get("bet_size")) or native["bet_size"] <= 0:
        raise TurnPolicyExportError("invalid native bet size")
    raw_ranges = native.get("ranges")
    if not isinstance(raw_ranges, list) or len(raw_ranges) != 2:
        raise TurnPolicyExportError("two native ranges are required")
    ranges = [
        _native_range(row, seat, set(board_cards))
        for seat, row in enumerate(raw_ranges)
    ]
    if len(ranges[0]["combos"]) * len(ranges[1]["combos"]) > 4096:
        raise TurnPolicyExportError(
            "native export exceeds bounded composition pair limit"
        )
    second = 1 - first
    bet = "bet:" + str(float(native["bet_size"]))
    definitions = {
        first * 2: ("turn/root", first, ["check", bet]),
        second * 2: ("turn/check", second, ["check", bet]),
        first * 2 + 1: ("turn/check/bet", first, ["fold", "call"]),
        second * 2 + 1: ("turn/bet", second, ["fold", "call"]),
    }
    raw_nodes = native.get("rows")
    if not isinstance(raw_nodes, list) or len(raw_nodes) != 4:
        raise TurnPolicyExportError("native export must contain four decision rows")
    nodes = []
    seen = set()
    for row in raw_nodes:
        key = row.get("infoset_key") if isinstance(row, dict) else None
        if type(key) is not int or key not in definitions or key in seen:
            raise TurnPolicyExportError("invalid or duplicate native infoset")
        seen.add(key)
        node_id, actor, actions = definitions[key]
        if (
            type(row.get("actor")) is not int
            or row["actor"] != actor
            or type(row.get("facing_bet")) is not bool
            or row["facing_bet"] != bool(key & 1)
            or row.get("ordered_actions")
            != (["fold", "call"] if key & 1 else ["check", "bet"])
        ):
            raise TurnPolicyExportError(
                "native actor or actions differ from fixed-bet tree"
            )
        combos = ranges[actor]["combos"]
        policies = row.get("combo_policy_rows")
        if not isinstance(policies, list) or len(policies) != len(combos):
            raise TurnPolicyExportError(
                "native policy rows do not cover the actor range"
            )
        converted = []
        for index, policy in enumerate(policies):
            if (
                not isinstance(policy, dict)
                or type(policy.get("combo_index")) is not int
                or policy["combo_index"] != index
                or policy.get("present") is not True
            ):
                raise TurnPolicyExportError("missing or misindexed native strategy row")
            converted.append(
                {
                    "cards": combos[index]["cards"],
                    "action_probabilities": policy.get("action_probabilities"),
                }
            )
        nodes.append(
            {
                "node_id": node_id,
                "actor": actor,
                "ordered_actions": actions,
                "combo_policy_rows": converted,
            }
        )
    declarations = [
        {k: node[k] for k in ("node_id", "actor", "ordered_actions")} for node in nodes
    ]
    context = {
        k: native.get(k)
        for k in ("pot", "invested", "stacks", "big_blind", "first_to_act", "bet_size")
    }
    context.update(
        board=board_cards,
        ranges=ranges,
        range_hashes=[r["hash"] for r in ranges],
        tree_node_declarations=declarations,
        tree_hash=canonical_tree_declaration_sha256(declarations),
    )
    try:
        native_hash = canonical_sha256(native)
    except (TypeError, ValueError, OverflowError):
        raise TurnPolicyExportError("native export is not canonical JSON") from None
    document = {
        "schema": SCHEMA,
        "producer_status": "unverified_native_claim",
        "source_native_export_hash": native_hash,
        "chance_semantics": "conditional_uniform_legal_river_per_private_hand_pair",
        "context": context,
        "nodes": nodes,
        "policy_hash": canonical_policy_sha256(nodes),
    }
    document["export_hash"] = canonical_sha256(document)
    return validate_turn_policy_export(document)
