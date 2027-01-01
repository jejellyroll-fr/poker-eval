"""Bind exact source policy vectors to concrete PLO4 combo identities.

This adapter accepts producer-supplied combo order and root action vectors. It
never infers a column order from a range hash, file order, or strategy label.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

import native_action_preflight_v21 as preflight

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
NATIVE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-native-action-preflight-1.json"
CARD_RE = re.compile(r"^[2-9TJQKA][cdhs]$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
RANKS = "23456789TJQKA"
SUITS = "cdhs"


class ComboProfileError(ValueError):
    """The source profile lacks an exact combo or action binding."""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_bytes())
    except (OSError, json.JSONDecodeError) as exc:
        raise ComboProfileError(f"cannot read JSON input {path.name}: {exc}") from exc
    if not isinstance(value, dict):
        raise ComboProfileError(f"JSON input {path.name} must be an object")
    return value


def _mask(cards: str) -> int:
    if not isinstance(cards, str) or len(cards) != 8:
        raise ComboProfileError("each combo must contain exactly four cards")
    parts = [cards[index:index + 2] for index in range(0, 8, 2)]
    if len(set(parts)) != 4 or any(not CARD_RE.fullmatch(card) for card in parts):
        raise ComboProfileError("combo contains malformed or duplicate cards")
    result = 0
    for card in parts:
        result |= 1 << (RANKS.index(card[0]) + 13 * SUITS.index(card[1]))
    return result


def _parse_mask(value: Any) -> int:
    if (not isinstance(value, str) or not re.fullmatch(r"0x[0-9a-fA-F]{16}", value)):
        raise ComboProfileError("combo cards_mask must be a 16-digit hexadecimal mask")
    mask = int(value, 16)
    if mask <= 0 or mask.bit_count() != 4:
        raise ComboProfileError("combo cards_mask must identify exactly four cards")
    return mask


def _canonical_sha(value: Any) -> str:
    payload = (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False,
                          allow_nan=False) + "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def bind_profile_rows(
    profile: dict[str, Any], fixture: dict[str, Any], native: dict[str, Any],
    source_artifact_sha256: str,
) -> dict[str, Any]:
    """Bind one producer-declared profile to its exact development context."""
    if profile.get("schema") != "pe-v21-combo-policy-source/v1":
        raise ComboProfileError("unsupported source profile schema")
    if not SHA_RE.fullmatch(source_artifact_sha256):
        raise ComboProfileError("source artifact SHA-256 is malformed")
    context_id = profile.get("context_id")
    fixture_rows = {row.get("context_id"): row for row in fixture.get("contexts", [])}
    native_rows = {row.get("context_id"): row for row in native.get("contexts", [])}
    source_context = fixture_rows.get(context_id)
    native_context = native_rows.get(context_id)
    if source_context is None or native_context is None:
        raise ComboProfileError("profile context is not present in frozen fixture and preflight")
    if source_context.get("split") != "development":
        raise ComboProfileError("combo profile binding is restricted to development contexts")
    if native_context.get("status") != "SUPPORTED_STRUCTURAL_PREFLIGHT":
        raise ComboProfileError("profile context lacks exact native structural support")
    expected_tree = preflight.build_native_tree(source_context)
    expected_native = preflight.build_action_map(source_context, expected_tree)
    expected_first_to_act = expected_tree["nodes"][0]["snapshot"]["first_to_act"]
    if (native_context.get("tree") != expected_tree or
            native_context.get("tree_sha256") != preflight.sha256(expected_tree) or
            native_context.get("action_map") != expected_native["action_map"] or
            native_context.get("action_map_sha256") !=
            preflight.sha256(expected_native["action_map"])):
        raise ComboProfileError("native tree or action map differs from its reconstructed context")
    expected_parent_hash = preflight.sha256(fixture)
    if native.get("parent_fixture_sha256") != expected_parent_hash:
        raise ComboProfileError("native preflight is not bound to the supplied fixture")
    if (native_context.get("split") != source_context.get("split") or
            native_context.get("stratum") != source_context.get("stratum") or
            native_context.get("board_family_id") !=
            source_context.get("board_family_id")):
        raise ComboProfileError("native context metadata differs from frozen fixture")
    if (source_context.get("first_to_act") != expected_first_to_act or
            profile.get("first_to_act") != expected_first_to_act):
        raise ComboProfileError("source first-to-act seat differs from reconstructed native root")
    hero_seat = source_context.get("hero_seat")
    actor_seat = profile.get("actor_seat")
    if (isinstance(actor_seat, bool) or not isinstance(actor_seat, int) or
            actor_seat != hero_seat):
        raise ComboProfileError("profile actor must match the frozen hero seat")
    if profile.get("root_node_id") != native_context.get("tree", {}).get("root"):
        raise ComboProfileError("profile root node does not match the native tree root")
    if not isinstance(profile.get("source_profile_id"), str) or not profile["source_profile_id"]:
        raise ComboProfileError("source profile identity is required")
    context_identity = {
        "hero_seat": hero_seat,
        "hero_range": source_context[f"range{hero_seat}_rows"],
        "opponent_range": source_context[f"range{1 - hero_seat}_rows"],
    }
    expected_range_sha = _canonical_sha(context_identity)
    if (profile.get("board") != source_context.get("board") or
            profile.get("action_history_identity") !=
            source_context.get("action_history_identity")):
        raise ComboProfileError("source board or action history differs from frozen context")
    if (profile.get("tree_sha256") != native_context.get("tree_sha256") or
            profile.get("action_map_sha256") != native_context.get("action_map_sha256") or
            profile.get("range_identity_sha256") != expected_range_sha):
        raise ComboProfileError("source tree, action map, or range identity differs from frozen context")

    expected_actions = native_context.get("action_map", [])
    supplied_actions = profile.get("ordered_actions")
    expected_ids = [action.get("native_action_id") for action in expected_actions]
    if (not isinstance(supplied_actions, list) or supplied_actions != expected_ids or
            any(action.get("exact") is not True for action in expected_actions)):
        raise ComboProfileError("source action order must exactly match native preflight")

    hero_rows = source_context.get(f"range{hero_seat}_rows", [])
    if not hero_rows:
        raise ComboProfileError("frozen hero range is empty")
    expected_masks = {_mask(row.get("hand", "")) for row in hero_rows}
    if len(expected_masks) != len(hero_rows):
        raise ComboProfileError("frozen hero range contains duplicate physical combos")
    board_cards = source_context.get("board", "")
    if not isinstance(board_cards, str) or len(board_cards) != 10:
        raise ComboProfileError("frozen context board must contain five cards")
    parsed_board = [board_cards[offset:offset + 2] for offset in range(0, 10, 2)]
    if len(set(parsed_board)) != 5:
        raise ComboProfileError("frozen context board contains duplicate cards")
    board_mask = 0
    for offset in range(0, 10, 2):
        board_mask |= _mask_board_card(board_cards[offset:offset + 2])
    if any(mask & board_mask for mask in expected_masks):
        raise ComboProfileError("frozen hero range contains a board collision")

    combo_columns = profile.get("combo_columns")
    vectors = profile.get("action_probability_vectors")
    if not isinstance(combo_columns, list) or not isinstance(vectors, list):
        raise ComboProfileError("explicit combo columns and probability vectors are required")
    if len(combo_columns) != len(expected_masks) or len(vectors) != len(expected_masks):
        raise ComboProfileError("source rows must cover every frozen hero combo exactly")
    by_mask: dict[int, tuple[int, list[float]]] = {}
    seen_columns: set[int] = set()
    for item in combo_columns:
        if not isinstance(item, dict):
            raise ComboProfileError("combo column identity must be an object")
        mask = _parse_mask(item.get("cards_mask"))
        column = item.get("source_column")
        if isinstance(column, bool) or not isinstance(column, int) or column < 0:
            raise ComboProfileError("source column must be a nonnegative integer")
        if mask in by_mask or column in seen_columns:
            raise ComboProfileError("combo masks and source columns must be unique")
        if mask & board_mask:
            raise ComboProfileError("source hero combo collides with the board")
        by_mask[mask] = (column, [])
        seen_columns.add(column)
    if set(by_mask) != expected_masks or seen_columns != set(range(len(expected_masks))):
        raise ComboProfileError("source combo order must be a complete permutation of the frozen range")
    if len(vectors) != len(seen_columns):
        raise ComboProfileError("source vector count differs from combo column count")
    for column, vector in enumerate(vectors):
        if not isinstance(vector, list) or len(vector) != len(expected_ids):
            raise ComboProfileError("each source combo vector must cover every ordered action")
        probabilities = []
        for value in vector:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ComboProfileError("action probability must be numeric")
            try:
                probability = float(value)
            except (OverflowError, TypeError, ValueError):
                raise ComboProfileError("action probability must be finite and representable") from None
            if not math.isfinite(probability) or probability < 0 or probability > 1:
                raise ComboProfileError("action probability must be finite and in [0, 1]")
            probabilities.append(probability)
        if not math.isclose(sum(probabilities), 1.0, rel_tol=0.0, abs_tol=1e-12):
            raise ComboProfileError("each source combo action vector must sum to one")
        mask = next(mask for mask, (source_column, _) in by_mask.items()
                    if source_column == column)
        by_mask[mask] = (column, probabilities)

    rows = [
        {
            "cards_mask": f"0x{mask:016x}",
            "source_column": by_mask[mask][0],
            "action_probabilities": by_mask[mask][1],
        }
        for mask in sorted(by_mask)
    ]
    return {
        "schema": "pe-v21-bound-combo-policy/v1",
        "status": "BOUND_DEVELOPMENT_SOURCE_POLICY",
        "context_id": context_id,
        "source_profile_id": profile["source_profile_id"],
        "source_artifact_sha256": source_artifact_sha256,
        "actor_seat": hero_seat,
        "board": source_context["board"],
        "action_history_identity": source_context["action_history_identity"],
        "first_to_act": expected_first_to_act,
        "root_node_id": profile["root_node_id"],
        "ordered_actions": expected_ids,
        "context_sha256": _canonical_sha(source_context),
        "range_identity_sha256": _canonical_sha(context_identity),
        "tree_sha256": native_context["tree_sha256"],
        "action_map_sha256": native_context["action_map_sha256"],
        "combo_order_contract": "explicit source_column to cards_mask permutation; output sorted by cards_mask",
        "per_combo_root_policy": rows,
    }


def _mask_board_card(card: str) -> int:
    if not CARD_RE.fullmatch(card):
        raise ComboProfileError("board contains malformed card")
    return 1 << (RANKS.index(card[0]) + 13 * SUITS.index(card[1]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-profile", required=True, type=Path)
    parser.add_argument("--context-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    source_bytes = args.source_profile.read_bytes()
    profile = json.loads(source_bytes)
    if profile.get("context_id") != args.context_id:
        raise ComboProfileError("requested context ID differs from source profile")
    fixture = _read_json(FIXTURE_PATH)
    native = _read_json(NATIVE_PATH)
    bound = bind_profile_rows(profile, fixture, native, hashlib.sha256(source_bytes).hexdigest())
    payload = (json.dumps(bound, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    args.output.write_bytes(payload)


if __name__ == "__main__":
    main()
