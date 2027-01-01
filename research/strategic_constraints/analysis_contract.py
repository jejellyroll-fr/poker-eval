"""Bridge from constrained equilibrium policies to the #455 analysis contract.

The bridge emits ``pe-strategy-analysis-row/v1`` rows, one per concrete
decision-node occurrence in the declared campaign tree. Each row carries its
own complete ``pe-strategy-context/v1`` identity and its own
``pe-strategy-analysis-eligibility/v1`` classification. It never claims a
production artifact manifest, concrete card mapping, conditional action EV or
full-tree navigation.

This module is offline and uses only the campaign tree and report already
validated by ``constrained_equilibrium.py``.
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any

try:  # package import
    from .constrained_equilibrium import (
        CARD_RANKS,
        CARD_SUITS,
        SCHEMA,
        TOLERANCE,
        ZERO,
        canonical_digest,
        fail,
        fraction_text,
    )
except ImportError:  # direct script execution
    from constrained_equilibrium import (  # type: ignore
        CARD_RANKS,
        CARD_SUITS,
        SCHEMA,
        TOLERANCE,
        ZERO,
        canonical_digest,
        fail,
        fraction_text,
    )

ROW_SCHEMA = "pe-strategy-analysis-row/v1"
CONTEXT_SCHEMA = "pe-strategy-context/v1"
SUMMARY_SCHEMA = "pe-strategy-analysis-summary/v1"
ELIGIBILITY_SCHEMA = "pe-strategy-analysis-eligibility/v1"
BRIDGE_SCHEMA = "pe-strategic-constraint-analysis-bridge/v1"

REFUSAL_REASONS = (
    "incomplete_context",
    "context_artifacts_unverified",
    "incomplete_rows",
    "actions_not_canonical",
    "unsupported_action_mapping",
    "abstraction_only",
    "unverified_weights",
    "no_positive_reach",
    "conditional_ev_unavailable",
    "partial_conditional_ev",
    "ev_uncertainty_incomplete",
    "monker_provenance_unverified",
    "ev_units_or_provenance_unverified",
    "full_tree_transitions_unverified",
)
CONTEXT_HASH_ROLES = (
    "canonical_game",
    "game_tree",
    "frozen_policy",
    "ordered_history",
    "seat_state",
    "pot_commitments_stacks",
    "rules",
    "payoff",
    "rake",
    "antes",
    "legal_actions",
    "range_provenance",
    "chance_provenance",
)
MAX_DESCRIPTOR_BYTES = 63
HOLDEM_VARIANT_ID = 2
HOLDEM_DECK_CARDS = 52
BOARD_STREET_IDS = {0: 0, 3: 1, 4: 2, 5: 3}
_NUMBER = r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
_SIZED = re.compile(
    r"^(bet|raise_to|raise_by):(" + _NUMBER + r")(chips|chip|bb|pot|%pot)$"
)
_ALL_IN = re.compile(
    r"^(all_in_bet|all_in_raise_to|all_in_raise_by):(" + _NUMBER
    + r")(chips|chip|bb|pot|%pot):(reopens|no_reopen)$"
)
_SIMPLE_DESCRIPTORS = {"fold", "check", "call", "all_in_call"}


def stable_infoset_key(infoset: str) -> int:
    """Return the deterministic uint64 solver-v3 infoset key for an ID."""
    digest = hashlib.sha256(("pe-strategic-constraint-infoset:" + infoset).encode("utf-8"))
    return int.from_bytes(digest.digest()[:8], "big")


def solver_infoset_keys(campaign: dict[str, Any]) -> dict[str, int]:
    """Map every declared decision infoset to a unique uint64 solver key."""
    keys: dict[str, int] = {}
    seen: dict[int, str] = {}
    for node in campaign["game"]["nodes"].values():
        if node["kind"] != "decision":
            continue
        infoset = node["infoset"]
        key = stable_infoset_key(infoset)
        previous = seen.get(key)
        if previous is not None and previous != infoset:
            fail(f"infoset key collision between {previous!r} and {infoset!r}")
        seen[key] = infoset
        keys[infoset] = key
    return keys


def _normalize_decimal(text: str, percent: bool) -> str:
    try:
        value = Decimal(text)
    except InvalidOperation:
        fail(f"invalid action descriptor number {text!r}")
    if not value.is_finite() or value <= 0:
        fail(f"invalid action descriptor number {text!r}")
    if percent:
        value = value / Decimal(100)
    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if rendered in ("", "-0"):
        fail(f"invalid action descriptor number {text!r}")
    return rendered


def canonicalize_action_descriptor(descriptor: Any) -> str:
    """Validate and normalize one #455 canonical action descriptor."""
    if not isinstance(descriptor, str) or not descriptor:
        fail("action descriptor must be a non-empty string")
    if len(descriptor.encode("utf-8")) > MAX_DESCRIPTOR_BYTES:
        fail(f"action descriptor {descriptor!r} exceeds {MAX_DESCRIPTOR_BYTES} bytes")
    if any(ord(character) < 0x20 or ord(character) == 0x7f for character in descriptor):
        fail(f"action descriptor {descriptor!r} contains control characters")
    if descriptor in _SIMPLE_DESCRIPTORS:
        return descriptor
    match = _SIZED.fullmatch(descriptor)
    all_in = False
    if match is None:
        match = _ALL_IN.fullmatch(descriptor)
        all_in = True
    if match is None:
        fail(f"invalid action descriptor {descriptor!r}")
    if all_in:
        prefix, number, unit, suffix = match.groups()
    else:
        prefix, number, unit = match.groups()
        suffix = None
    rendered = _normalize_decimal(number, unit == "%pot")
    normalized_unit = "chips" if unit == "chip" else ("pot" if unit == "%pot" else unit)
    body = f"{prefix}:{rendered}{normalized_unit}"
    canonical = f"{body}:{suffix}" if suffix is not None else body
    if len(canonical.encode("utf-8")) > MAX_DESCRIPTOR_BYTES:
        fail(f"canonical action descriptor for {descriptor!r} is too long")
    return canonical


def _is_sha256_reference(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 71
        and value.startswith("sha256:")
        and all(character in "0123456789abcdefABCDEF" for character in value[7:])
    )


def _freeze(value: Any) -> Any:
    """Convert parsed campaign values into deterministic JSON-safe values."""
    if isinstance(value, Fraction):
        return fraction_text(value)
    if isinstance(value, dict):
        return {str(key): _freeze(item) for key, item in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_freeze(item) for item in value]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value
    fail(f"cannot canonicalize value of type {type(value).__name__}")


def _stable_game_id(campaign: dict[str, Any]) -> int:
    raw = f"{campaign['campaign_id']}|{campaign['game_id']}".encode()
    value = int.from_bytes(hashlib.sha256(raw).digest()[:4], "big")
    return value or 1


def classify_eligibility(profile: dict[str, Any]) -> dict[str, Any]:
    """Mirror ``pe_strategy_analysis_eligibility_v1`` for one profile."""
    display_reasons: set[str] = set()
    if not profile["context_complete"]:
        display_reasons.add("incomplete_context")
    if not profile["actions_canonical"]:
        display_reasons.add("actions_not_canonical")
    if not profile["action_mapping_supported"]:
        display_reasons.add("unsupported_action_mapping")
    if profile["rows_read"] != profile["rows_expected"]:
        display_reasons.add("incomplete_rows")
    display = not display_reasons

    reasons = set(display_reasons)
    if profile["weight_kind"] == "unit_fallback_unverified":
        reasons.add("unverified_weights")
    if profile["rows_positive_reach"] == 0:
        reasons.add("no_positive_reach")
    weighted = (
        display
        and profile["weight_kind"] != "unit_fallback_unverified"
        and profile["rows_positive_reach"] > 0
    )

    if profile["hand_mapping"] != "concrete_mask":
        reasons.add("abstraction_only")
    if not profile["context_artifacts_verified"]:
        reasons.add("context_artifacts_unverified")
    if (
        profile["ev_kind"] != "conditional_action"
        or profile["rows_with_conditional_ev"] == 0
    ):
        reasons.add("conditional_ev_unavailable")
    elif profile["rows_with_conditional_ev"] != profile["rows_read"]:
        reasons.add("partial_conditional_ev")
    if (
        profile["ev_kind"] == "conditional_action"
        and profile["rows_with_conditional_ev"] > 0
        and profile["rows_with_ev_uncertainty"]
        != profile["rows_with_conditional_ev"]
    ):
        reasons.add("ev_uncertainty_incomplete")
    if not profile["ev_units_present"] or not profile["ev_provenance_verified"]:
        reasons.add("ev_units_or_provenance_unverified")
    if (
        profile["monker_source"]
        and profile["monker_decoder_version"] != 2
    ):
        reasons.add("monker_provenance_unverified")
    if not profile["full_tree_transitions_verified"]:
        reasons.add("full_tree_transitions_unverified")

    monker_verified = (
        not profile["monker_source"]
        or profile["monker_decoder_version"] == 2
    )
    economic = (
        weighted
        and profile["hand_mapping"] == "concrete_mask"
        and profile["context_artifacts_verified"]
        and profile["ev_kind"] == "conditional_action"
        and profile["ev_units_present"]
        and profile["ev_provenance_verified"]
        and profile["rows_with_conditional_ev"] == profile["rows_read"]
        and profile["rows_with_ev_uncertainty"]
        == profile["rows_with_conditional_ev"]
        and monker_verified
    )
    full_tree = (
        display
        and profile["hand_mapping"] == "concrete_mask"
        and profile["context_artifacts_verified"]
        and profile["full_tree_transitions_verified"]
        and monker_verified
    )
    return {
        "display": display,
        "weighted_aggregation": weighted,
        "economic_grading": economic,
        "full_tree_navigation": full_tree,
        "refusal_reasons": [name for name in REFUSAL_REASONS if name in reasons],
    }


def eligibility_document(profile: dict[str, Any]) -> dict[str, Any]:
    return {"schema": ELIGIBILITY_SCHEMA, **classify_eligibility(profile)}


def _infoset_labels(actions: list[str],
                    descriptors: dict[str, tuple[str, bool]]) -> tuple[list[str], bool]:
    labels = [descriptors[action][0] for action in actions]
    canonical = all(descriptors[action][1] for action in actions)
    if len(set(labels)) != len(labels):
        fail(f"actions {actions} normalize to duplicate canonical descriptors")
    return labels, canonical


def _complete_policy(campaign: dict[str, Any], report: dict[str, Any],
                     policy_id: str) -> dict[tuple[str | None, str], dict[str, Fraction]]:
    entry = report["policies"].get(policy_id)
    if entry is None:
        fail(f"report does not contain policy {policy_id!r}")
    if not entry.get("feasible") or not entry.get("behavioral_policy"):
        fail(f"analysis policy {policy_id!r} is infeasible or has no behavioral policy")
    policy: dict[tuple[str | None, str], dict[str, Fraction]] = {}
    optimizer = campaign["optimizer"]
    for infoset, values in campaign["opponent_policy"].items():
        policy[(None, infoset)] = dict(values)
    for infoset, entry_row in entry["behavioral_policy"].items():
        exact = entry_row.get("exact_probabilities")
        actions = entry_row.get("actions")
        if not isinstance(exact, dict) or not isinstance(actions, list):
            fail(f"behavioral policy for {infoset} is missing exact probabilities")
        if set(exact) != set(actions):
            fail(f"behavioral policy for {infoset} does not match its actions")
        distribution = {action: Fraction(exact[action]) for action in actions}
        if any(value < ZERO for value in distribution.values()) or \
                abs(sum(distribution.values(), ZERO) - Fraction(1)) > TOLERANCE:
            fail(f"behavioral policy for {infoset} is not normalized")
        policy[(optimizer, infoset)] = distribution
    return policy


def _policy_lookup(policy: dict[tuple[str | None, str], dict[str, Fraction]],
                   campaign: dict[str, Any], node: dict[str, Any]) -> dict[str, Fraction]:
    infoset = node["infoset"]
    player = node["player"]
    direct = policy.get((player, infoset))
    if direct is not None:
        return direct
    shared = policy.get((None, infoset))
    if shared is not None:
        return shared
    fail(f"missing behavioral policy for player {player} infoset {infoset}")


def _descriptor_mapping(campaign: dict[str, Any]) -> dict[str, tuple[str, bool]]:
    game = campaign["game"]
    optimizer = campaign["optimizer"]
    optimizer_actions: set[str] = set()
    all_decision_actions: set[str] = set()
    for node in game["nodes"].values():
        if node["kind"] != "decision":
            continue
        for action in node["actions"]:
            all_decision_actions.add(action["id"])
            if node["player"] == optimizer:
                optimizer_actions.add(action["id"])
    explicit = campaign.get("analysis", {}).get("action_descriptors", {})
    unknown = sorted(set(explicit) - optimizer_actions)
    if unknown:
        fail(f"analysis.action_descriptors references unknown optimizer actions {unknown}")
    result: dict[str, tuple[str, bool]] = {}
    for action_id in sorted(all_decision_actions):
        if action_id in explicit:
            result[action_id] = (
                canonicalize_action_descriptor(explicit[action_id]), True
            )
            continue
        try:
            canonical = canonicalize_action_descriptor(action_id)
        except ValueError:
            result[action_id] = (action_id, False)
            continue
        if canonical == action_id:
            result[action_id] = (action_id, True)
        else:
            result[action_id] = (action_id, False)
    return result


def _context_hashes(campaign: dict[str, Any], report: dict[str, Any],
                    policy_id: str,
                    history: tuple[tuple[str, str], ...],
                    forced: tuple[tuple[str, str, str], ...],
                    actions: list[str],
                    labels: list[str],
                    canonical: bool) -> dict[str, str]:
    game = campaign["game"]
    nodes = game["nodes"]
    terminal_payoffs = {
        node_id: {player: fraction_text(value)
                   for player, value in sorted(node["payoffs"].items())}
        for node_id, node in sorted(nodes.items()) if node["kind"] == "terminal"
    }
    chance_and_forced = []
    for node_id, node in sorted(nodes.items()):
        if node["kind"] == "chance":
            chance_and_forced.append({
                "node": node_id,
                "kind": "chance",
                "outcomes": [
                    {"id": outcome["id"], "probability": fraction_text(outcome["probability"]),
                     "child": outcome["child"]}
                    for outcome in node["outcomes"]
                ],
            })
        elif node["kind"] == "forced":
            chance_and_forced.append({
                "node": node_id,
                "kind": "forced",
                "player": node["player"],
                "action": node["action"],
                "amount": fraction_text(node["amount"]),
                "child": node["child"],
            })
    forced_posts = [
        {"player": node["player"], "action": node["action"],
         "amount": fraction_text(node["amount"]), "node": node_id}
        for node_id, node in sorted(nodes.items()) if node["kind"] == "forced"
    ]
    optimizer_projection: dict[str, dict[str, str]] = {}
    for infoset, entry in report["policies"][policy_id]["behavioral_policy"].items():
        optimizer_projection[infoset] = {
            action: entry["exact_probabilities"][action] for action in entry["actions"]
        }
    policy_projection = {
        "policy_id": policy_id,
        "optimizer": campaign["optimizer"],
        "opponent_policy": campaign["opponent_policy"],
        "optimizer_policy": optimizer_projection,
    }
    public_history = [{"player": player, "action": action} for player, action in history]
    board_cards = list(campaign.get("board_cards", []))
    canonical_game = {
        "schema": SCHEMA,
        "campaign_id": campaign["campaign_id"],
        "game_id": campaign["game_id"],
        "variant": campaign["variant"],
        "players": game["players"],
        "optimizer": campaign["optimizer"],
        "utility_unit": campaign["utility_unit"],
        "reach_provenance": campaign["reach_provenance"],
    }
    chance_payload: Any = chance_and_forced
    if board_cards:
        canonical_game["board_cards"] = board_cards
        chance_payload = {
            "board_cards": board_cards,
            "nodes": chance_and_forced,
        }
    return {
        "canonical_game": canonical_digest(canonical_game),
        "game_tree": canonical_digest(_freeze(game)),
        "frozen_policy": canonical_digest(_freeze(policy_projection)),
        "ordered_history": canonical_digest({"history": public_history}),
        "seat_state": canonical_digest(_freeze({
            "players": game["players"],
            "history": public_history,
            "forced_posts_on_path": [
                {"player": player, "action": action, "amount": amount}
                for player, action, amount in forced
            ],
            "stacks_modeled": False,
        })),
        "pot_commitments_stacks": canonical_digest(_freeze({
            "forced_commitments_on_path": [
                {"player": player, "action": action, "amount": amount}
                for player, action, amount in forced
            ],
            "decision_action_count": len(history),
            "pot_and_stacks_modeled": False,
        })),
        "rules": canonical_digest(_freeze({
            "variant": campaign["variant"],
            "utility_unit": campaign["utility_unit"],
            "optimizer": campaign["optimizer"],
            "seat_count": len(game["players"]),
            "scope": "one_hand",
        })),
        "payoff": canonical_digest(_freeze(terminal_payoffs)),
        "rake": canonical_digest({"modeled": False, "schema": SCHEMA}),
        "antes": canonical_digest(_freeze({
            "forced_posts": forced_posts,
            "antes_modeled": False,
        })),
        "legal_actions": canonical_digest(_freeze({
            "actions": actions,
            "descriptors": labels,
            "actions_canonical": canonical,
        })),
        "range_provenance": canonical_digest(_freeze({
            "reach_provenance": campaign["reach_provenance"],
            "opponent_policy": campaign["opponent_policy"],
        })),
        "chance_provenance": canonical_digest(_freeze(chance_payload)),
    }


def _board_context(campaign: dict[str, Any]) -> tuple[int, int, str]:
    board_cards = list(campaign.get("board_cards", []))
    if len(board_cards) not in BOARD_STREET_IDS:
        fail("analysis contract requires 0, 3, 4 or 5 board cards")
    mask = 0
    for card in board_cards:
        if (not isinstance(card, str) or len(card) != 2 or
                card[0] not in CARD_RANKS or card[1] not in CARD_SUITS):
            fail("analysis contract received an invalid board card")
        index = CARD_RANKS.index(card[0]) + 13 * CARD_SUITS.index(card[1])
        mask |= 1 << index
    return len(board_cards), BOARD_STREET_IDS[len(board_cards)], f"0x{mask:016x}"


def _row_eligibility_profile(reach: Fraction, canonical: bool) -> dict[str, Any]:
    return {
        "context_complete": True,
        "hand_mapping": "abstraction_key",
        "weight_kind": "realization_reach",
        "ev_kind": "unknown",
        "actions_canonical": canonical,
        "context_artifacts_verified": False,
        "action_mapping_supported": True,
        "monker_source": False,
        "monker_decoder_version": 0,
        "ev_units_present": False,
        "ev_provenance_verified": False,
        "full_tree_transitions_verified": False,
        "rows_expected": 1,
        "rows_read": 1,
        "rows_positive_reach": 1 if reach > ZERO else 0,
        "rows_with_conditional_ev": 0,
        "rows_with_ev_uncertainty": 0,
    }


def aggregate_eligibility(rows: list[dict[str, Any]]) -> dict[str, Any]:
    positive = sum(1 for row in rows if float(row["reach_weight"]) > 0.0)
    profile = {
        "context_complete": True,
        "hand_mapping": "abstraction_key",
        "weight_kind": "realization_reach",
        "ev_kind": "unknown",
        # Our row contexts are always complete and mapped; display therefore
        # equals action canonicality for every emitted row.
        "actions_canonical": all(row["eligibility"]["display"] for row in rows),
        "context_artifacts_verified": False,
        "action_mapping_supported": True,
        "monker_source": False,
        "monker_decoder_version": 0,
        "ev_units_present": False,
        "ev_provenance_verified": False,
        "full_tree_transitions_verified": False,
        "rows_expected": len(rows),
        "rows_read": len(rows),
        "rows_positive_reach": positive,
        "rows_with_conditional_ev": 0,
        "rows_with_ev_uncertainty": 0,
    }
    return eligibility_document(profile)


def build_analysis_rows(campaign: dict[str, Any], report: dict[str, Any],
                        policy_id: str,
                        infoset_keys: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """Build contract rows for one policy, one row per optimizer node visit."""
    game = campaign["game"]
    players = game["players"]
    if not 2 <= len(players) <= 8:
        fail("analysis contract supports 2 to 8 seats")
    optimizer = campaign["optimizer"]
    seat_index = players.index(optimizer)
    keys = solver_infoset_keys(campaign) if infoset_keys is None else dict(infoset_keys)
    policy = _complete_policy(campaign, report, policy_id)
    descriptors = _descriptor_mapping(campaign)
    optimizer_policy = {
        infoset: distribution
        for (player, infoset), distribution in policy.items()
        if player == optimizer
    }
    board_card_count, street_id, board_mask = _board_context(campaign)
    if not optimizer_policy:
        fail("analysis policy has no optimizer infosets")
    occurrences: list[dict[str, Any]] = []

    def walk(node_id: str, probability: Fraction,
             history: tuple[tuple[str, str], ...],
             forced: tuple[tuple[str, str, str], ...]) -> None:
        node = game["nodes"][node_id]
        kind = node["kind"]
        if kind == "terminal":
            return
        if kind == "chance":
            for outcome in node["outcomes"]:
                walk(outcome["child"], probability * outcome["probability"],
                     history, forced)
            return
        if kind == "forced":
            walk(node["child"], probability, history,
                 forced + ((node["player"], node["action"],
                            fraction_text(node["amount"])),))
            return
        player = node["player"]
        infoset = node["infoset"]
        actions = [action["id"] for action in node["actions"]]
        distribution = _policy_lookup(policy, campaign, node)
        if set(distribution) != set(actions):
            fail(f"behavioral policy for {infoset} does not match its actions")
        if any(value < ZERO for value in distribution.values()) or \
                abs(sum(distribution.values(), ZERO) - Fraction(1)) > TOLERANCE:
            fail(f"behavioral policy for {infoset} is not normalized")
        if player == optimizer:
            occurrences.append({
                "node_id": node_id,
                "infoset": infoset,
                "actions": actions,
                "distribution": distribution,
                "reach": probability,
                "history": history,
                "forced": forced,
            })
        for action in node["actions"]:
            action_id = action["id"]
            walk(action["child"], probability * distribution[action_id],
                 history + ((player, action_id),), forced)

    walk(game["root"], Fraction(1), (), ())
    frozen_policy_hash = canonical_digest(_freeze({
        "policy_id": policy_id,
        "optimizer": optimizer,
        "opponent_policy": campaign["opponent_policy"],
        "optimizer_policy": {
            infoset: {action: fraction_text(value)
                      for action, value in sorted(distribution.items())}
            for infoset, distribution in optimizer_policy.items()
        },
    }))
    weight_provenance = canonical_digest(_freeze({
        "reach_provenance": campaign["reach_provenance"],
        "campaign_sha256": report["campaign_sha256"],
        "policy_id": policy_id,
        "method": "exact_finite_tree_enumeration",
    }))
    rows: list[dict[str, Any]] = []
    for ordinal, occurrence in enumerate(occurrences):
        infoset = occurrence["infoset"]
        actions = occurrence["actions"]
        labels, canonical = _infoset_labels(actions, descriptors)
        history = occurrence["history"]
        forced = occurrence["forced"]
        hashes = _context_hashes(
            campaign, report, policy_id,
            history, forced, actions, labels, canonical,
        )
        context = {
            "schema": CONTEXT_SCHEMA,
            "game_id": _stable_game_id(campaign),
            "variant_id": HOLDEM_VARIANT_ID,
            "deck_card_count": HOLDEM_DECK_CARDS,
            "street_id": street_id,
            "acting_seat": seat_index,
            "seat_count": len(players),
            "board_card_count": board_card_count,
            "board_mask": board_mask,
            "legal_action_count": len(actions),
            "hashes": {role: hashes[role] for role in CONTEXT_HASH_ROLES},
        }
        context_hash = canonical_digest(_freeze({
            "context": context,
        }))
        context["decision_context_hash"] = context_hash
        ordered_context = {
            "schema": context["schema"],
            "decision_context_hash": context["decision_context_hash"],
            "game_id": context["game_id"],
            "variant_id": context["variant_id"],
            "deck_card_count": context["deck_card_count"],
            "street_id": context["street_id"],
            "acting_seat": context["acting_seat"],
            "seat_count": context["seat_count"],
            "board_card_count": context["board_card_count"],
            "board_mask": context["board_mask"],
            "legal_action_count": context["legal_action_count"],
            "hashes": dict(context["hashes"]),
        }
        for role in CONTEXT_HASH_ROLES:
            if not _is_sha256_reference(ordered_context["hashes"][role]):
                fail(f"context hash role {role} is malformed")
        key = keys.get(infoset)
        if key is None:
            key = stable_infoset_key(infoset)
        reach = occurrence["reach"]
        probabilities = [
            float(occurrence["distribution"][action_id]) for action_id in actions
        ]
        row = {
            "schema": ROW_SCHEMA,
            "decision_context": ordered_context,
            "context_identity_status": "complete_references_unverified",
            "source_sha256": frozen_policy_hash,
            "hand_mapping_sha256": frozen_policy_hash,
            "weight_provenance_sha256": weight_provenance,
            "ordinal": ordinal,
            "hand_mapping": "abstraction_key",
            "hand_id": f"0x{key:016x}",
            "weight_kind": "realization_reach",
            "weight_semantics_status": "exact_finite_tree_enumeration",
            "reach_weight": float(reach),
            "conditional_action_ev_available": False,
            "conditional_action_ev_status": "not_provided_for_row",
            "action_probabilities": [
                {"action": label, "probability": probability}
                for label, probability in zip(labels, probabilities)
            ],
        }
        row["eligibility"] = eligibility_document(
            _row_eligibility_profile(reach, canonical)
        )
        rows.append(row)
    return rows


def rows_jsonl(rows: list[dict[str, Any]]) -> bytes:
    """Render rows as canonical JSON Lines bytes."""
    lines = [
        _canonical_json(row) + "\n"
        for row in rows
    ]
    return "".join(lines).encode("utf-8")


def rows_jsonl_sha256(rows: list[dict[str, Any]]) -> str:
    return "sha256:" + hashlib.sha256(rows_jsonl(rows)).hexdigest()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)
