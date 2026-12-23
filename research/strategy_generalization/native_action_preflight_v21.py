"""Outcome-blind structural MPF tree/action-map construction for v2.1."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

SIZINGS = (("pot_25", 0.25, "RAISE_25"), ("pot_33", 0.33, "RAISE_33"),
           ("pot_50", 0.50, "RAISE_50"), ("pot_75", 0.75, "RAISE_75"),
           ("pot_100", 1.00, "RAISE_100"))
SIZING_RATIONALS = {
    "RAISE_25": (1, 4), "RAISE_33": (33, 100), "RAISE_50": (1, 2),
    "RAISE_75": (3, 4), "RAISE_100": (1, 1),
}
SEMANTIC_ACTIONS = ("CHECK", *(label for _, _, label in SIZINGS))
RANK_INDEX = {rank: index for index, rank in enumerate("23456789TJQKA")}
SUIT_INDEX = {suit: index for index, suit in enumerate("cdhs")}


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False,
                       allow_nan=False) + "\n").encode("utf-8")


def sha256(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def native_source_hashes() -> dict[str, str]:
    root = Path(__file__).resolve().parents[2]
    sources = (
        "src/engine/solvers/cfr/mpf_tree.c",
        "include/poker_eval/engine/solvers/cfr/mpf_tree.h",
    )
    return {path: hashlib.sha256((root / path).read_bytes()).hexdigest()
            for path in sources}


def implementation_source_hashes() -> dict[str, str]:
    root = Path(__file__).resolve().parents[2]
    sources = (
        "research/strategy_generalization/native_action_preflight_v21.py",
        "research/strategy_generalization/generate_v21_native_action_preflight.py",
        "tests/validate_v21_native_action_preflight.c",
    )
    return {path: hashlib.sha256((root / path).read_bytes()).hexdigest()
            for path in sources}


def native_card_id(card: str) -> int:
    """Use native deck ids: suit * 13 + rank, matching pe_deck_string_to_card."""
    if len(card) != 2 or card[0] not in RANK_INDEX or card[1] not in SUIT_INDEX:
        raise ValueError(f"invalid PLO4 card {card!r}")
    return SUIT_INDEX[card[1]] * 13 + RANK_INDEX[card[0]]


def _range_profile(context: dict[str, Any], player: int) -> dict[str, Any]:
    return {
        "id": f"context_{context['context_id']}_p{player}",
        "player": player,
        "street": "RIVER",
        "combos": [
            {"hand": row["hand"], "weight": float(row["weight"])}
            for row in context[f"range{player}_rows"]
        ],
    }


def build_native_tree(context: dict[str, Any]) -> dict[str, Any]:
    """Build the exact root-only tree; never invokes a solver or evaluator."""
    if context.get("materialization_status") != "MATERIALIZED_OUTCOME_BLIND":
        raise ValueError("native trees require a materialized physical context")
    if context.get("action_history_identity") != "unopened_river_root_hero_to_act":
        raise ValueError("unsupported action history")
    pot, stack = float(context["pot"]), float(context["stack"])
    if not (0 < pot < stack):
        raise ValueError("effective stack must exceed the pot for every exact pot fraction")
    board_text = context["board"]
    board = [native_card_id(board_text[index:index + 2])
             for index in range(0, len(board_text), 2)]
    if len(board) != 5 or len(set(board)) != 5:
        raise ValueError("native root requires five unique board cards")
    player = int(context["hero_seat"])
    profile_id = f"context_{context['context_id']}_p{player}"
    root_id = f"root_{context['context_id']}"
    actions = [{"type": "call", "next": f"terminal_{context['context_id']}_check"}]
    for index, (_semantic, fraction, _label) in enumerate(SIZINGS):
        actions.append({"type": "raise", "size_index": index,
                        "next": f"terminal_{context['context_id']}_raise_{index}"})
        amount = fraction * pot
        if amount + 1e-12 < float(context["min_raise"]):
            raise ValueError(f"exact size {fraction} pot is below the native min-raise")
        if amount > stack + 1e-12:
            raise ValueError(f"exact size {fraction} pot exceeds effective stack")
    root = {
        "id": root_id,
        "type": "player",
        "street": "RIVER",
        "player": player,
        "bet_profile": f"context_{context['context_id']}_sizes",
        "range_profile": profile_id,
        "actions": actions,
        "snapshot": {
            "defined": True, "num_players": 2, "street": "RIVER", "to_act": player,
            "first_to_act": player, "pot": pot, "to_call": 0.0, "current_bet": 0.0,
            "raises_made": 0, "board": board, "board_revealed": 5,
            "stacks": [stack, stack], "invested": [0.0, 0.0],
            "round_contrib": [0.0, 0.0], "active": [1, 1], "acted": [0, 0],
        },
    }
    terminals = [
        {"id": f"terminal_{context['context_id']}_check", "type": "terminal",
         "street": "SHOWDOWN"},
        *[{"id": f"terminal_{context['context_id']}_raise_{index}", "type": "terminal",
           "street": "SHOWDOWN"} for index in range(len(SIZINGS))],
    ]
    return {
        "version": 1,
        "root": root_id,
        "betProfiles": [{"id": f"context_{context['context_id']}_sizes",
                         "sizes": [fraction for _, fraction, _ in SIZINGS],
                         "pot_sizing": True}],
        "rangeProfiles": [_range_profile(context, player)],
        "nodes": [root, *terminals],
    }


def build_action_map(context: dict[str, Any], tree: dict[str, Any]) -> dict[str, Any]:
    tree_hash = sha256(tree)
    actions = [{"semantic_action_id": "CHECK", "native_action_id": "CALL",
                "native_action_type": "call", "native_size_index": None,
                "native_label": "CALL", "exact": True}]
    actions.extend({"semantic_action_id": label, "native_action_id": label,
                    "native_action_type": "raise", "native_size_index": index,
                    "fraction_of_unopened_pot": fraction, "native_label": label,
                    "fraction_of_pot_exact_rational": {
                        "numerator": SIZING_RATIONALS[label][0],
                        "denominator": SIZING_RATIONALS[label][1],
                        "source": "frozen v2.1 semantic sizing ID; no nearest-size substitution",
                    },
                    "exact": True}
                   for index, (_semantic, fraction, label) in enumerate(SIZINGS))
    action_identity = sha256(actions)
    support = {
        action["semantic_action_id"]: {
            "status": "SUPPORTED_STRUCTURAL_PREFLIGHT",
            "native_tree_sha256": tree_hash,
            "native_action_map_sha256": action_identity,
            "native_label": action["native_label"],
            "exact_size": action.get("fraction_of_unopened_pot"),
            "reason": ("unopened root check maps to native CALL with to_call=0"
                       if action["semantic_action_id"] == "CHECK" else
                       "exact declared pot fraction; stack exceeds pot; min-raise passes"),
        } for action in actions
    }
    return {"tree": tree, "tree_sha256": tree_hash, "action_map": actions,
            "action_map_sha256": action_identity, "support": support}


def build_preflight(
    fixture: dict[str, Any], parser_attestation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if fixture.get("materialization_generation") != "physical-v2.1-generation-5":
        raise ValueError("native preflight is pinned to physical generation 5")
    contexts: list[dict[str, Any]] = []
    strata: dict[str, dict[str, Any]] = {}

    def gate_for(stratum: str, split: str) -> dict[str, Any]:
        counts = strata.setdefault(stratum, {
            "by_split": {},
            "actions": {action: {"supported_context_count": 0,
                                 "unsupported_context_ids": [], "expected_context_count": 0}
                        for action in SEMANTIC_ACTIONS},
        })
        return counts["by_split"].setdefault(split, {
            action: {"supported_context_count": 0, "unsupported_context_ids": [],
                     "expected_context_count": 0}
            for action in SEMANTIC_ACTIONS
        })

    def record_unsupported(source: dict[str, Any], reason: str) -> None:
        context_id = source["context_id"]
        stratum = source.get("stratum", "negative_control")
        split = source.get("split", "unknown")
        split_counts = gate_for(stratum, split)
        for action in SEMANTIC_ACTIONS:
            gate = split_counts[action]
            gate["expected_context_count"] += 1
            gate["unsupported_context_ids"].append(context_id)
            aggregate = strata[stratum]["actions"][action]
            aggregate["expected_context_count"] += 1
            aggregate["unsupported_context_ids"].append(context_id)
        contexts.append({"context_id": context_id, "split": split, "stratum": stratum,
                         "board_family_id": source.get("board_family_id"),
                         "status": "UNSUPPORTED", "reason": reason})

    for source in fixture["contexts"]:
        if source.get("materialization_status") != "MATERIALIZED_OUTCOME_BLIND":
            record_unsupported(source, source.get("unsupported_reason", "fixture unresolved"))
            continue
        try:
            tree = build_native_tree(source)
            mapped = build_action_map(source, tree)
        except ValueError as error:
            record_unsupported(source, str(error))
            continue
        row = {"context_id": source["context_id"], "split": source["split"],
               "stratum": source.get("stratum"), "board_family_id": source.get("board_family_id"),
               "pot": source["pot"], "effective_stack": source["stack"],
               "status": "SUPPORTED_STRUCTURAL_PREFLIGHT", **mapped}
        contexts.append(row)
        key = source.get("stratum", "negative_control")
        split_counts = gate_for(key, source["split"])
        for action in SEMANTIC_ACTIONS:
            split_counts[action]["expected_context_count"] += 1
            split_counts[action]["supported_context_count"] += 1
            aggregate = strata[key]["actions"][action]
            aggregate["expected_context_count"] += 1
            aggregate["supported_context_count"] += 1
    support_gate = {
        stratum: {
            split: {
                action: {
                    "status": ("SUPPORTED_STRUCTURAL_PREFLIGHT"
                               if result["supported_context_count"] ==
                               result["expected_context_count"] and
                               not result["unsupported_context_ids"] else "UNSUPPORTED"),
                    **result,
                    "exact_native_tree_action_hashes_present": result[
                        "supported_context_count"] > 0 and not result[
                            "unsupported_context_ids"],
                }
                for action, result in actions.items()
            }
            for split, actions in data["by_split"].items()
        }
        for stratum, data in strata.items()
    }
    if parser_attestation is not None:
        tree_manifest_hash = sha256([
            {"context_id": row["context_id"], "tree_sha256": row["tree_sha256"]}
            for row in contexts if row.get("tree_sha256") is not None
        ])
        if parser_attestation.get("tree_manifest_sha256") != tree_manifest_hash:
            raise ValueError("native parser attestation does not bind this tree manifest")
        emitted_tree_count = sum(row.get("tree_sha256") is not None for row in contexts)
        if parser_attestation.get("validated_tree_count") != emitted_tree_count:
            raise ValueError("native parser attestation count does not match emitted trees")
        if parser_attestation.get("result") != "PASSED":
            raise ValueError("native parser attestation is not a pass")
        source_hashes = {
            **native_source_hashes(),
            **implementation_source_hashes(),
        }
        attested = parser_attestation.get("source_sha256", {})
        if attested != source_hashes:
            raise ValueError("native parser attestation source hashes do not match current bytes")
        original_binary = parser_attestation.get("original_binary", {})
        replay = parser_attestation.get("independent_source_replay", {})
        if original_binary.get("retained") is not False:
            raise ValueError("original parser binary retention must be explicitly false")
        if replay.get("result") != "PASSED" or not replay.get("binary_sha256"):
            raise ValueError("independent parser replay must include its distinct binary SHA")
        if replay["binary_sha256"] == original_binary.get("sha256"):
            raise ValueError("independent replay binary must be distinguished from original")
    return {
        "schema": "pe-555-v21-native-action-preflight/v1",
        "parent_fixture_id": "prospective-economic-factorial-v21-physical-generation-5.json",
        "parent_fixture_sha256": hashlib.sha256(canonical_bytes(fixture)).hexdigest(),
        "native_tree_schema": "MPF tree JSON v1; river root; call plus five exact pot-sizing raises",
        "native_tree_source_sha256": native_source_hashes(),
        "preflight_implementation_source_sha256": implementation_source_hashes(),
        "native_sizing_profile": [
            {"semantic_action_id": label, "fraction": fraction, "native_label": label,
             "fraction_of_pot_exact_rational": {
                 "numerator": SIZING_RATIONALS[label][0],
                 "denominator": SIZING_RATIONALS[label][1],
                 "source": "frozen v2.1 semantic sizing ID; no nearest-size substitution",
             }}
            for _, fraction, label in SIZINGS
        ],
        "native_check_mapping": "CHECK -> CALL at unopened root where snapshot.to_call=0",
        "context_count": len(contexts),
        "emitted_tree_count": sum(row.get("tree_sha256") is not None for row in contexts),
        "supported_context_count": sum(row.get("status") == "SUPPORTED_STRUCTURAL_PREFLIGHT"
                                        for row in contexts),
        "per_stratum_action_support_context_counts": strata,
        "per_split_stratum_sizing_support_gate": support_gate,
        "parser_validation_status": (
            "PASSED: native MPF C parser loaded and validated every generated tree"
            if parser_attestation is not None else
            "NOT RUN: structural JSON/schema generation only"),
        "native_parser_attestation": parser_attestation,
        "native_parser_attestation_sha256": (
            sha256(parser_attestation) if parser_attestation is not None else None),
        "execution_status": "NOT EXECUTABLE: native parser validation and all protocol policy gates remain pending",
        "candidate_outcomes_read": False,
        "contexts": contexts,
    }
