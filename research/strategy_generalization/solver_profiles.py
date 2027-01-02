#!/usr/bin/env python3
"""Solve and certify bounded PLO4 river profiles on a multi-size raise tree.

This offline research adapter for issue #555 drives the existing
`pe-plo4-lane-a` solver and `pe-plo4-certify` exact best-response tools. For
each declared profile it:

1. solves a weighted two-seat PLO4 river game on a multi-size pot-limit tree
   with raises and writes the solver's frozen average profile;
2. validates the tree manifest, ranges, profile rows and canonical profile
   hash independently in Python;
3. certifies the solver profile with the exact same-game best-response
   evaluator;
4. derives a deterministic per-combo argmax policy from the solver profile,
   writes its canonical hash and certifies it on the same tree and ranges.

The report measures exact paired simplification loss on a tree family
distinct from the legacy fold/call-only fixture. It adds no solver engine,
runtime dependency or population claim.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import re
import struct
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from native_certificate_contract import (
    CertificateContractError,
    validate_native_plo4_certificate,
)
from native_process import (
    NativeProcessError,
    NativeTimeoutError,
    run_native_process,
    strict_json,
)

FIXTURE_SCHEMA = "pe-strategy-generalization-solver-profile-fixture/v1"
REPORT_SCHEMA = "pe-strategy-generalization-solver-profiles/v1"
LEGACY_TREE_FAMILY = "plo4-river-fold-call-v1"
DEFAULT_TIMEOUT_SECONDS = 120

_FIXTURE_FIELDS = {"schema", "tree_family", "profiles"}
_PROFILE_FIELDS = {
    "profile_id", "board", "pot", "stack", "invested", "big_blind",
    "bet_fractions", "raise_fractions", "min_raise", "range0", "range1",
    "algorithm", "seed", "iterations", "exploitability_interval",
    "certify_max_iterations",
}
_PROFILE_DOC_FIELDS = {
    "schema", "game", "tree_hash", "range_hashes", "board", "combo_width",
    "averaging", "quantization", "strategy_hash", "decisions",
}
_RANKS = "23456789TJQKA"
_SUITS = "cdhs"


class SolverProfileError(ValueError):
    """Malformed fixture, tool output or certification evidence."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SolverProfileError(message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _require_finite(value: Any, label: str, *, positive: bool = False,
                    nonnegative: bool = False) -> float:
    _require(_is_finite_number(value), f"{label} must be a finite number")
    number = float(value)
    if positive:
        _require(number > 0.0, f"{label} must be positive")
    if nonnegative:
        _require(number >= 0.0, f"{label} must be nonnegative")
    return number


def _require_positive_int(value: Any, label: str) -> int:
    _require(_is_int(value) and value > 0, f"{label} must be a positive integer")
    return int(value)


def _require_nonnegative_int(value: Any, label: str) -> int:
    _require(_is_int(value) and value >= 0, f"{label} must be a nonnegative integer")
    return int(value)


def _require_sha256(value: Any, label: str) -> str:
    _require(isinstance(value, str) and value.startswith("sha256:") and
             len(value) == 71 and
             all(char in "0123456789abcdef" for char in value[7:]),
             f"{label} must be sha256: followed by 64 lowercase hex characters")
    return value


def _board_cards(board: Any, label: str = "board") -> list[str]:
    _require(isinstance(board, str) and len(board) == 10,
             f"{label} must contain five two-character cards")
    cards = [board[index:index + 2] for index in range(0, 10, 2)]
    for card in cards:
        _require(card[0] in _RANKS and card[1] in _SUITS,
                 f"{label} contains an invalid card {card!r}")
    _require(len(set(cards)) == 5, f"{label} must contain five distinct cards")
    return cards


def _card_id(card: str) -> int:
    return _RANKS.index(card[0]) + 13 * _SUITS.index(card[1])


def _require_matching_board_cards(cards: Any, expected: str, label: str) -> None:
    _require(isinstance(cards, list) and len(cards) == 5 and
             all(isinstance(card, str) for card in cards),
             f"{label} must contain five cards")
    _require(all(card in {expected[index:index + 2] for index in range(0, 10, 2)}
                 for card in cards) and len(set(cards)) == 5,
             f"{label} does not match the declared board")


def validate_fixture(fixture: Any) -> dict[str, Any]:
    """Validate the solver-profile fixture before any tool runs."""
    _require(isinstance(fixture, dict) and set(fixture) - {"training_priors"} == _FIXTURE_FIELDS,
             "fixture has missing or unsupported fields")
    _require(fixture.get("schema") == FIXTURE_SCHEMA,
             f"fixture schema must be {FIXTURE_SCHEMA}")
    training_priors = fixture.get("training_priors", "weighted")
    _require(training_priors in ("weighted", "legacy-unweighted"), "invalid training_priors")
    tree_family = fixture.get("tree_family")
    _require(isinstance(tree_family, str) and tree_family.strip(),
             "tree_family must be a non-empty string")
    _require(tree_family != LEGACY_TREE_FAMILY,
             f"tree_family must differ from legacy {LEGACY_TREE_FAMILY}")
    profiles = fixture.get("profiles")
    _require(isinstance(profiles, list) and len(profiles) >= 2,
             "at least two solver-resolved profiles are required")
    profile_ids: set[str] = set()
    boards: set[str] = set()
    range_pairs: set[tuple[str, str]] = set()
    parsed_profiles: list[dict[str, Any]] = []
    for index, profile in enumerate(profiles):
        label = f"profiles[{index}]"
        _require(isinstance(profile, dict) and set(profile) == _PROFILE_FIELDS,
                 f"{label} has missing or unsupported fields")
        profile_id = profile.get("profile_id")
        _require(isinstance(profile_id, str) and profile_id.strip(),
                 f"{label}.profile_id must be a non-empty string")
        _require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", profile_id) is not None,
                 f"{label}.profile_id must be a safe filename component")
        _require(profile_id not in profile_ids, "profile_id values must be unique")
        profile_ids.add(profile_id)
        board = profile.get("board")
        _board_cards(board, f"{label}.board")
        _require(board not in boards, "profile boards must be distinct")
        boards.add(board)
        pot = _require_finite(profile.get("pot"), f"{label}.pot", positive=True)
        stack = _require_finite(profile.get("stack"), f"{label}.stack", positive=True)
        invested = _require_finite(profile.get("invested"), f"{label}.invested",
                                   nonnegative=True)
        big_blind = _require_finite(profile.get("big_blind"), f"{label}.big_blind",
                                    positive=True)
        min_raise = _require_finite(profile.get("min_raise"), f"{label}.min_raise",
                                    positive=True)
        bet_fractions = profile.get("bet_fractions")
        _require(isinstance(bet_fractions, list) and 2 <= len(bet_fractions) <= 4 and
                 all(_is_finite_number(value) and float(value) > 0.0
                     for value in bet_fractions),
                 f"{label}.bet_fractions must contain two to four positive finite values")
        raise_fractions = profile.get("raise_fractions")
        _require(isinstance(raise_fractions, list) and 1 <= len(raise_fractions) <= 4 and
                 all(_is_finite_number(value) and float(value) > 0.0
                     for value in raise_fractions),
                 f"{label}.raise_fractions must contain one to four positive finite values")
        range0 = profile.get("range0")
        range1 = profile.get("range1")
        _require(isinstance(range0, str) and range0.strip() and
                 isinstance(range1, str) and range1.strip(),
                 f"{label} ranges must be non-empty strings")
        _require((range0, range1) not in range_pairs,
                 "profile range pairs must be distinct")
        range_pairs.add((range0, range1))
        algorithm = profile.get("algorithm")
        _require(isinstance(algorithm, str) and algorithm.strip(),
                 f"{label}.algorithm must be a non-empty string")
        _require_nonnegative_int(profile.get("seed"), f"{label}.seed")
        _require_positive_int(profile.get("iterations"), f"{label}.iterations")
        _require_positive_int(profile.get("exploitability_interval"),
                              f"{label}.exploitability_interval")
        _require_positive_int(profile.get("certify_max_iterations"),
                              f"{label}.certify_max_iterations")
        parsed_profiles.append({
            "profile_id": profile_id,
            "board": board,
            "pot": pot,
            "stack": stack,
            "invested": invested,
            "big_blind": big_blind,
            "min_raise": min_raise,
            "bet_fractions": [float(value) for value in bet_fractions],
            "raise_fractions": [float(value) for value in raise_fractions],
            "range0": range0,
            "range1": range1,
            "algorithm": algorithm,
            "seed": int(profile["seed"]),
            "iterations": int(profile["iterations"]),
            "exploitability_interval": int(profile["exploitability_interval"]),
            "certify_max_iterations": int(profile["certify_max_iterations"]),
        })
        if training_priors != "weighted":
            parsed_profiles[-1]["training_priors"] = training_priors
    return {"tree_family": tree_family, "profiles": parsed_profiles, "training_priors": training_priors}


def _format_number(value: float) -> str:
    return format(float(value), ".17g")


def _require_close(actual: Any, expected: float, label: str,
                   tolerance: float = 1e-9) -> None:
    _require(_is_finite_number(actual), f"{label} must be a finite number")
    difference = abs(float(actual) - expected)
    _require(difference <= tolerance * (1.0 + abs(expected)),
             f"{label} differs from the declared fixture value")


def _require_same_list(actual: Any, expected: list[float], label: str) -> None:
    _require(isinstance(actual, list) and len(actual) == len(expected),
             f"{label} length does not match the fixture")
    for index, value in enumerate(actual):
        _require(_is_finite_number(value), f"{label}[{index}] must be finite")
        _require(abs(float(value) - expected[index]) <= 1e-12,
                 f"{label}[{index}] differs from the declared fixture value")


def validate_lane_report(report: Any, profile: dict[str, Any]) -> dict[str, Any]:
    """Validate one `pe-plo4-lane-a` JSON report against its fixture spec."""
    _require(isinstance(report, dict), "lane-a report must be an object")
    schema = report.get("schema")
    _require(isinstance(schema, str) and schema.startswith("pe-plo4-lane-a/"),
             "lane-a report has an unsupported schema")
    _require_matching_board_cards(
        [report.get("board", "")[index:index + 2]
         for index in range(0, len(report.get("board", "")), 2)]
        if isinstance(report.get("board", ""), str) and len(report.get("board", "")) == 10
        else None,
        profile["board"],
        "lane-a report board",
    )
    metrics = report.get("metrics")
    _require(isinstance(metrics, dict), "lane-a report is missing metrics")
    nash_conv = _require_finite(metrics.get("nash_conv"),
                                "lane-a metrics.nash_conv", nonnegative=True)
    exploitability = _require_finite(metrics.get("exploitability_chips"),
                                     "lane-a metrics.exploitability_chips",
                                     nonnegative=True)
    _require(abs(exploitability - nash_conv * 0.5) <= 1e-7 * (1.0 + nash_conv),
             "lane-a exploitability does not equal half NashConv")
    br_gap = metrics.get("br_gap")
    _require(isinstance(br_gap, list) and len(br_gap) == 2 and
             all(_is_finite_number(value) and float(value) >= 0.0
                 for value in br_gap),
             "lane-a metrics.br_gap must contain two finite nonnegative values")
    _require(abs(sum(float(value) for value in br_gap) - nash_conv) <=
             1e-7 * (1.0 + nash_conv),
             "lane-a NashConv does not equal the sum of BR gaps")
    _require(metrics.get("br_mode") == "exact" and metrics.get("guarantee") == "nash",
             "lane-a report must use exact NASH measurement")
    progress = report.get("progress")
    _require(isinstance(progress, dict) and
             _is_int(progress.get("iteration")) and
             isinstance(progress.get("complete"), bool) and
             isinstance(progress.get("target_reached"), bool),
             "lane-a report is missing valid progress")
    tree = report.get("tree")
    _require(isinstance(tree, dict), "lane-a report is missing tree metadata")
    _require(tree.get("version") == 1, "lane-a tree version must be 1")
    tree_hash = _require_sha256(tree.get("hash"), "lane-a tree hash")
    _require_positive_int(tree.get("nodes"), "lane-a tree nodes")
    decisions = _require_positive_int(tree.get("decisions"), "lane-a tree decisions")
    _require_positive_int(tree.get("terminals"), "lane-a tree terminals")
    max_actions = _require_positive_int(tree.get("max_actions"),
                                        "lane-a tree max_actions")
    _require(max_actions >= 3, "multi-size raise tree must allow at least three actions")
    _require_same_list(tree.get("bet_fractions"), profile["bet_fractions"],
                       "lane-a bet_fractions")
    _require_same_list(tree.get("raise_fractions"), profile["raise_fractions"],
                       "lane-a raise_fractions")
    _require_close(tree.get("min_raise"), profile["min_raise"],
                   "lane-a tree min_raise")
    range_hashes = report.get("range_hashes")
    _require(isinstance(range_hashes, list) and len(range_hashes) == 2,
             "lane-a report must contain two range hashes")
    _require_sha256(range_hashes[0], "lane-a range_hashes[0]")
    _require_sha256(range_hashes[1], "lane-a range_hashes[1]")
    return {
        "schema": schema,
        "board": profile["board"],
        "metrics": {
            "nash_conv": nash_conv,
            "exploitability_chips": exploitability,
            "exploitability_mbb_per_game": float(metrics.get(
                "exploitability_mbb_per_game", 0.0)),
            "br_gap": [float(value) for value in br_gap],
            "br_mode": metrics["br_mode"],
            "guarantee": metrics["guarantee"],
            "measurement_iteration": int(metrics.get("measurement_iteration", 0)),
        },
        "progress": progress,
        "tree": {
            "version": int(tree["version"]),
            "hash": tree_hash,
            "nodes": int(tree["nodes"]),
            "decisions": decisions,
            "terminals": int(tree["terminals"]),
            "max_actions": max_actions,
            "bet_fractions": [float(value) for value in tree["bet_fractions"]],
            "raise_fractions": [float(value) for value in tree["raise_fractions"]],
            "min_raise": float(tree["min_raise"]),
        },
        "range_hashes": list(range_hashes),
    }


def validate_manifest(manifest: Any, lane: dict[str, Any],
                      profile: dict[str, Any]) -> dict[str, Any]:
    """Validate the canonical multi-size tree manifest and its range identity."""
    _require(isinstance(manifest, dict), "tree manifest must be an object")
    _require(manifest.get("schema") == "pe-plo4-river-tree/v1" and
             manifest.get("version") == 1 and manifest.get("seats") == 2,
             "tree manifest has unsupported schema, version or seat count")
    raw_board = manifest.get("board")
    _require(isinstance(raw_board, str),
             "manifest board must be a comma-separated card string")
    _require_matching_board_cards(raw_board.split(","), profile["board"],
                                  "tree manifest board")
    _require(manifest.get("tree_hash") == lane["tree"]["hash"],
             "tree manifest hash differs from the lane-a report")
    _require_close(manifest.get("pot"), profile["pot"], "manifest pot")
    stacks = manifest.get("stacks")
    _require(isinstance(stacks, list) and len(stacks) == 2,
             "manifest stacks must contain two values")
    for index, value in enumerate(stacks):
        _require_close(value, profile["stack"], f"manifest stacks[{index}]")
    invested = manifest.get("invested")
    _require(isinstance(invested, list) and len(invested) == 2,
             "manifest invested must contain two values")
    for index, value in enumerate(invested):
        _require_close(value, profile["invested"], f"manifest invested[{index}]")
    _require_close(manifest.get("big_blind"), profile["big_blind"],
                   "manifest big_blind")
    _require(manifest.get("pot_limit") is True,
             "manifest tree must be pot-limit")
    _require_same_list(manifest.get("bet_fractions"), profile["bet_fractions"],
                       "manifest bet_fractions")
    _require_same_list(manifest.get("raise_fractions"), profile["raise_fractions"],
                       "manifest raise_fractions")
    _require_close(manifest.get("min_raise"), profile["min_raise"],
                   "manifest min_raise")
    tree_nodes = manifest.get("tree_nodes")
    _require(isinstance(tree_nodes, dict), "manifest tree_nodes must be an object")
    _require(tree_nodes.get("decisions") == lane["tree"]["decisions"] and
             tree_nodes.get("terminals") == lane["tree"]["terminals"] and
             tree_nodes.get("total") == lane["tree"]["nodes"] and
             tree_nodes.get("max_actions") == lane["tree"]["max_actions"],
             "manifest node counts differ from the lane-a report")
    ranges = manifest.get("ranges")
    _require(isinstance(ranges, list) and len(ranges) == 2,
             "manifest must contain two weighted ranges")
    for index, range_entry in enumerate(ranges):
        _require(isinstance(range_entry, dict), "manifest range entry must be an object")
        _require(range_entry.get("player") == index,
                 "manifest range player order is invalid")
        _require(range_entry.get("hash") == lane["range_hashes"][index],
                 f"manifest range hash {index} differs from lane-a report")
        _require_positive_int(range_entry.get("declared_combos"),
                              f"manifest ranges[{index}].declared_combos")
        _require_positive_int(range_entry.get("live_combos"),
                              f"manifest ranges[{index}].live_combos")
        _require_finite(range_entry.get("positive_weight_sum"),
                        f"manifest ranges[{index}].positive_weight_sum",
                        positive=True)
    nodes = manifest.get("nodes")
    _require(isinstance(nodes, list) and len(nodes) == lane["tree"]["nodes"] and nodes,
             "manifest nodes list differs from lane-a report")
    kinds: set[str] = set()
    decision_nodes: dict[int, dict[str, Any]] = {}
    bet_action_ids: set[str] = set()
    for node in nodes:
        _require(isinstance(node, dict) and _is_int(node.get("id")),
                 "manifest node has invalid identity")
        if node.get("terminal"):
            continue
        decision_nodes[node["id"]] = node
        actions = node.get("actions")
        _require(isinstance(actions, list) and actions,
                 f"manifest node {node['id']} has no actions")
        for action in actions:
            _require(isinstance(action, dict) and
                     isinstance(action.get("id"), str) and action["id"] and
                     isinstance(action.get("kind"), str) and action["kind"],
                     f"manifest node {node['id']} has an invalid action")
            kinds.add(action["kind"])
            if action["kind"] == "bet":
                bet_action_ids.add(action["id"])
    _require(len(decision_nodes) == lane["tree"]["decisions"],
             "manifest decision node count differs from lane-a report")
    _require("bet" in kinds and "raise" in kinds and len(bet_action_ids) >= 2,
             "manifest tree must contain multiple bet sizes and raise actions")
    return {
        "schema": manifest["schema"],
        "hash": manifest["tree_hash"],
        "nodes": int(tree_nodes["total"]),
        "decisions": int(tree_nodes["decisions"]),
        "terminals": int(tree_nodes["terminals"]),
        "max_actions": int(tree_nodes["max_actions"]),
        "bet_fractions": [float(value) for value in manifest["bet_fractions"]],
        "raise_fractions": [float(value) for value in manifest["raise_fractions"]],
        "min_raise": float(manifest["min_raise"]),
        "action_kinds": sorted(kinds),
        "bet_action_ids": sorted(bet_action_ids),
        "decision_nodes": decision_nodes,
        "ranges": [
            {
                "player": int(entry["player"]),
                "declared_combos": int(entry["declared_combos"]),
                "live_combos": int(entry["live_combos"]),
                "declared_weight_sum": float(entry.get("declared_weight_sum", 0.0)),
                "positive_weight_sum": float(entry["positive_weight_sum"]),
                "hash": entry["hash"],
            }
            for entry in ranges
        ],
    }


def canonical_profile_hash(profile: dict[str, Any]) -> str:
    """Recompute the canonical `pe-plo4-frozen-strategy/v1` strategy hash."""
    board = profile["board"]
    _require(isinstance(board, list) and len(board) == 5 and
             all(isinstance(card, str) and len(card) == 2 and
                 card[0] in _RANKS and card[1] in _SUITS for card in board),
             "profile board must contain five valid cards")
    parts = [
        profile["schema"] + "|",
        profile["tree_hash"], "|",
        profile["range_hashes"][0], "|",
        profile["range_hashes"][1], "|board:",
    ]
    for card in sorted(board, key=_card_id):
        parts.append(str(_card_id(card)) + ",")
    parts += [
        "|width:", str(profile["combo_width"]),
        "|rows:", str(len(profile["decisions"])),
        "|avg:", profile["averaging"],
        "|quant:", profile["quantization"],
    ]
    for row in sorted(profile["decisions"], key=lambda item: item["node"]):
        action_ids = row["action_ids"]
        probabilities = row["probabilities"]
        _require(isinstance(row["node"], int) and
                 isinstance(row["path"], str) and
                 _is_int(row["player"]) and
                 isinstance(action_ids, list) and
                 isinstance(probabilities, list) and
                 len(probabilities) == len(action_ids),
                 "profile decision row has invalid fields")
        parts += [
            "\n{", str(row["node"]), "|", row["path"], "|p:",
            str(int(row["player"]) & 0xFF), "|a:", str(len(action_ids)),
        ]
        for action_id in action_ids:
            _require(isinstance(action_id, str), "profile action id must be a string")
            parts += ["|", action_id]
        parts.append("|v:")
        for action_probs in probabilities:
            _require(isinstance(action_probs, list), "profile probabilities must be lists")
            for probability in action_probs:
                _require(_is_finite_number(probability),
                         "profile probability must be finite")
                bits = struct.unpack(">Q", struct.pack(">d", float(probability)))[0]
                parts += [f"{bits:016x}", ","]
        parts.append("}")
    encoded = "".join(parts).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def validate_profile_payload(profile: Any, manifest: dict[str, Any],
                             spec: dict[str, Any]) -> dict[str, Any]:
    """Validate profile rows, action identity, normalization and exact hash."""
    _require(isinstance(profile, dict) and set(profile) == _PROFILE_DOC_FIELDS,
             "frozen profile has missing or unsupported fields")
    _require(profile.get("schema") == "pe-plo4-frozen-strategy/v1" and
             profile.get("game") == "plo4_river_tree",
             "frozen profile has an unsupported schema or game")
    _require(profile.get("tree_hash") == manifest["hash"],
             "frozen profile tree hash differs from the manifest")
    _require(profile.get("range_hashes") == [entry["hash"] for entry in manifest["ranges"]],
             "frozen profile range hashes differ from the manifest")
    _require_matching_board_cards(profile.get("board"), spec["board"],
                                  "frozen profile board")
    _require(profile["board"] == sorted(profile["board"], key=_card_id),
             "frozen profile board must be in canonical card order")
    expected_width = max(entry["declared_combos"] for entry in manifest["ranges"])
    _require(profile.get("combo_width") == expected_width,
             "frozen profile combo_width differs from declared range width")
    _require(profile.get("averaging") in {"average_policy", "declared"},
             "frozen profile averaging must be average_policy or declared")
    _require(profile.get("quantization") == "float64",
             "frozen profile quantization must be float64")
    _require_sha256(profile.get("strategy_hash"), "frozen profile strategy_hash")
    decisions = profile.get("decisions")
    _require(isinstance(decisions, list) and
             len(decisions) == manifest["decisions"],
             "frozen profile decision count differs from the tree manifest")
    manifest_nodes = manifest["decision_nodes"]
    seen: set[int] = set()
    width = expected_width
    for index, row in enumerate(decisions):
        _require(isinstance(row, dict) and set(row) ==
                 {"node", "path", "player", "action_ids", "probabilities"},
                 f"frozen profile decisions[{index}] has missing or unsupported fields")
        node_id = row.get("node")
        _require(_is_int(node_id) and node_id in manifest_nodes and
                 node_id not in seen,
                 f"frozen profile decisions[{index}] has an invalid or duplicate node")
        seen.add(node_id)
        node = manifest_nodes[node_id]
        _require(row.get("path") == node.get("path") and
                 row.get("player") == node.get("player"),
                 f"frozen profile decisions[{index}] path or player differs from tree")
        expected_action_ids = [action["id"] for action in node["actions"]]
        _require(row.get("action_ids") == expected_action_ids,
                 f"frozen profile decisions[{index}] action order differs from tree")
        probabilities = row.get("probabilities")
        _require(isinstance(probabilities, list) and
                 len(probabilities) == len(expected_action_ids),
                 f"frozen profile decisions[{index}] probability rows are invalid")
        for action_probs in probabilities:
            _require(isinstance(action_probs, list) and len(action_probs) == width and
                     all(_is_finite_number(value) and 0.0 <= float(value) <= 1.0
                         for value in action_probs),
                     f"frozen profile decisions[{index}] has invalid probabilities")
        for combo in range(width):
            total = sum(float(probabilities[action][combo])
                        for action in range(len(expected_action_ids)))
            _require(abs(total - 1.0) <= 1e-9,
                     f"frozen profile decisions[{index}] combo {combo} is not normalized")
    _require(seen == set(manifest_nodes),
             "frozen profile does not cover every decision node")
    expected_hash = canonical_profile_hash(profile)
    _require(profile["strategy_hash"] == expected_hash,
             "frozen profile strategy_hash does not match canonical content")
    return {
        "strategy_hash": expected_hash,
        "averaging": profile["averaging"],
        "quantization": profile["quantization"],
        "combo_width": int(width),
        "decision_count": len(decisions),
    }


def simplify_profile_argmax(profile: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Return a deterministic per-combo argmax profile and mixed-column count."""
    simplified = copy.deepcopy(profile)
    mixed_columns = 0
    for row in simplified["decisions"]:
        probabilities = row["probabilities"]
        actions = len(probabilities)
        width = len(probabilities[0])
        deterministic = [[0.0] * width for _ in range(actions)]
        for combo in range(width):
            values = [float(probabilities[action][combo])
                      for action in range(actions)]
            positive = sum(1 for value in values if value > 0.0)
            if positive > 1:
                mixed_columns += 1
            best = max(values)
            chosen = next(action for action, value in enumerate(values)
                          if value == best)
            deterministic[chosen][combo] = 1.0
        row["probabilities"] = deterministic
    simplified["strategy_hash"] = canonical_profile_hash(simplified)
    return simplified, mixed_columns


def _run_json(
    command: list[str], timeout: int, label: str, *, cwd: Path | None = None,
    object_pairs_hook: Callable[[list[tuple[str, Any]]], Any] | None = None,
) -> dict[str, Any]:
    """Run a native JSON tool without a shell and validate its response."""
    _require(isinstance(command, list) and bool(command)
             and all(isinstance(arg, str) and "\0" not in arg for arg in command)
             and bool(command[0]), f"{label} command must be a nonempty argument list")
    _require(isinstance(timeout, (int, float)) and not isinstance(timeout, bool)
             and math.isfinite(timeout) and timeout > 0,
             f"{label} timeout must be positive and finite")
    try:
        completed = run_native_process(command, cwd=cwd, timeout=timeout)
    except NativeTimeoutError as error:
        raise SolverProfileError(f"{label} timed out after {timeout} seconds") from error
    except (NativeProcessError, OSError, UnicodeError) as error:
        raise SolverProfileError(f"{label} failed to run or decode output: {error}") from error
    if completed.returncode != 0:
        raise SolverProfileError(f"{label} failed with exit code {completed.returncode}")
    if not completed.stdout.strip():
        raise SolverProfileError(f"{label} emitted empty JSON")
    try:
        return strict_json(completed.stdout, object_pairs_hook=object_pairs_hook)
    except NativeProcessError as error:
        if isinstance(error.__cause__, SolverProfileError):
            raise error.__cause__
        if str(error) == "duplicate JSON key":
            raise SolverProfileError(f"{label} emitted duplicate JSON key") from error
        if str(error) == "native JSON must be an object":
            raise SolverProfileError(f"{label} result must be a JSON object") from error
        raise SolverProfileError(f"{label} emitted invalid JSON") from error


def _lane_command(lane_a: Path, spec: dict[str, Any],
                  manifest_path: Path, profile_path: Path) -> list[str]:
    range_count = max(len(spec["range0"].split(",")),
                      len(spec["range1"].split(",")))
    return [
        str(lane_a),
        "--board", spec["board"],
        "--pot", _format_number(spec["pot"]),
        "--stack", _format_number(spec["stack"]),
        "--invested", _format_number(spec["invested"]),
        "--big-blind", _format_number(spec["big_blind"]),
        "--bet-fractions", ",".join(_format_number(value)
                                    for value in spec["bet_fractions"]),
        "--raise-fractions", ",".join(_format_number(value)
                                      for value in spec["raise_fractions"]),
        "--min-raise", _format_number(spec["min_raise"]),
        "--combos", str(range_count),
        "--iterations", str(spec["iterations"]),
        "--exploitability-interval", str(spec["exploitability_interval"]),
        "--algorithm", spec["algorithm"],
        *(["--training-priors", spec["training_priors"]] if "training_priors" in spec else []),
        "--seed", str(spec["seed"]),
        "--range0", spec["range0"],
        "--range1", spec["range1"],
        "--tree-manifest", str(manifest_path),
        "--frozen-strategy", str(profile_path),
    ]


def _certify_command(certify: Path, manifest_path: Path, profile_path: Path,
                     spec: dict[str, Any]) -> list[str]:
    return [
        str(certify),
        "--tree-manifest", str(manifest_path),
        "--frozen-strategy", str(profile_path),
        "--range0", spec["range0"],
        "--range1", spec["range1"],
        "--max-iterations", str(spec["certify_max_iterations"]),
    ]


def validate_certificate(certificate: Any, *, expected_tree_hash: str,
                         expected_strategy_hash: str,
                         expected_range_hashes: list[str],
                         board: str, label: str) -> dict[str, Any]:
    """Validate a `pe-plo4-tree-certification/v1` exact result."""
    cards = _board_cards(board, f"{label} board")
    try:
        checked = validate_native_plo4_certificate(
            certificate,
            expected_tree_hash=expected_tree_hash,
            expected_strategy_hash=expected_strategy_hash,
            expected_range_hashes=expected_range_hashes,
            expected_board=cards,
            expected_root_ev_chips=[None, None],
            comparison_tolerance_chips=1e-10,
        )
    except CertificateContractError as error:
        raise SolverProfileError(f"{label}: {error}") from error
    nashconv = certificate["nashconv"]
    exploitability = certificate["exploitability"]
    br_gap = certificate["br_gap"]
    scope = certificate["exactness_scope"]
    nash = checked["nashconv_chips"]
    exp = checked["exploitability_chips"]
    gaps = checked["br_gap_chips"]
    nash_mbb = _require_finite(nashconv.get("mbb_per_game", 0.0),
                               f"{label} nashconv.mbb_per_game", nonnegative=True)
    exp_pct = _require_finite(exploitability.get("percent_of_reference_pot", 0.0),
                              f"{label} exploitability.percent_of_reference_pot", nonnegative=True)
    gap_mbb = br_gap.get("mbb_per_game", [])
    _require(isinstance(gap_mbb, list) and len(gap_mbb) in (0, 2),
             f"{label} br_gap.mbb_per_game must contain two seat values")
    gap_mbb = [_require_finite(value, f"{label} br_gap.mbb_per_game[]", nonnegative=True)
               for value in gap_mbb]
    return {
        "verdict": certificate["verdict"],
        "converged": certificate["converged"],
        "mode": certificate.get("mode"),
        "guarantee": certificate.get("guarantee"),
        "tree_hash": expected_tree_hash,
        "strategy_hash": expected_strategy_hash,
        "range_hashes": expected_range_hashes,
        "nashconv_chips": nash,
        "exploitability_chips": exp,
        "nashconv_mbb_per_game": nash_mbb,
        "exploitability_pct_of_reference_pot": exp_pct,
        "br_gap_chips": [float(value) for value in gaps],
        "br_gap_mbb_per_game": gap_mbb,
        "br_iterations": certificate.get("br_iterations"),
        "combo_width": certificate.get("combo_width"),
        "combos": certificate.get("combos"),
        "averaging": certificate.get("averaging"),
        "quantization": certificate.get("quantization"),
        "exactness_scope": {
            "kind": scope.get("kind"),
            "br_mode": scope.get("br_mode"),
            "all_legal_deviations": scope.get("all_legal_deviations"),
        },
    }


def _summarize(values: list[float]) -> dict[str, float]:
    return {
        "minimum": min(values),
        "maximum": max(values),
        "mean": sum(values) / len(values),
    }


def summarize_profiles(profiles: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize paired source/simplified exact NashConv results."""
    _require(isinstance(profiles, list) and len(profiles) >= 2,
             "at least two profiles are required for a summary")
    source = [float(entry["source_profile"]["certificate"]["nashconv_chips"])
              for entry in profiles]
    simplified = [float(entry["simplified_profile"]["certificate"]["nashconv_chips"])
                  for entry in profiles]
    deltas = [float(entry["paired_delta_simplified_minus_source"]["nash_conv_chips"])
              for entry in profiles]
    boards = {entry["board"] for entry in profiles}
    range_pairs = {tuple(entry["context"]["range_hashes"]) for entry in profiles}
    tree_hashes = {entry["context"]["tree_hash"] for entry in profiles}
    contexts = {(entry["board"], entry["context"]["tree_hash"],
                 tuple(entry["context"]["range_hashes"])) for entry in profiles}
    return {
        "profile_count": len(profiles),
        "distinct_boards": len(boards),
        "distinct_range_pairs": len(range_pairs),
        "distinct_tree_hashes": len(tree_hashes),
        "distinct_contexts": len(contexts),
        "source_nash_conv_chips": _summarize(source),
        "simplified_nash_conv_chips": _summarize(simplified),
        "paired_delta_simplified_minus_source_nash_conv_chips": _summarize(deltas),
        "profiles_where_simplified_is_worse": sum(value > 0.0 for value in deltas),
        "profiles_where_simplified_is_better": sum(value < 0.0 for value in deltas),
        "profiles_tied": sum(value == 0.0 for value in deltas),
        "all_source_profiles_certified": all(
            entry["source_profile"]["certificate"]["verdict"] == "certified" and
            entry["source_profile"]["certificate"]["converged"] is True
            for entry in profiles
        ),
        "all_simplified_profiles_certified": all(
            entry["simplified_profile"]["certificate"]["verdict"] == "certified" and
            entry["simplified_profile"]["certificate"]["converged"] is True
            for entry in profiles
        ),
        "solve_certificate_max_abs_nash_conv_diff_chips": max(
            float(entry["solve_certificate_nash_conv_abs_diff_chips"])
            for entry in profiles
        ),
        "uncertainty": (
            "descriptive min/max/mean across the declared finite solver "
            "profiles; not a confidence interval or population estimate"
        ),
    }


def evaluate_solver_profiles(fixture: Any, lane_a: Path, certify: Path, *,
                             timeout: int = DEFAULT_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Run lane-a solve + exact certification for every fixture profile."""
    parsed = validate_fixture(fixture)
    lane_a = Path(lane_a)
    certify = Path(certify)
    _require(lane_a.is_file(), f"lane-a executable not found: {lane_a}")
    _require(certify.is_file(), f"certify executable not found: {certify}")
    tree_family = parsed["tree_family"]
    profile_reports: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="pe555-solver-profiles-") as directory:
        temporary = Path(directory)
        for spec in parsed["profiles"]:
            profile_id = spec["profile_id"]
            manifest_path = temporary / f"{profile_id}-manifest.json"
            profile_path = temporary / f"{profile_id}-profile.json"
            simplified_path = temporary / f"{profile_id}-argmax-profile.json"
            lane = validate_lane_report(
                _run_json(_lane_command(lane_a, spec, manifest_path, profile_path),
                          timeout, f"lane-a profile {profile_id}"),
                spec,
            )
            try:
                manifest = strict_json(manifest_path.read_text(encoding="utf-8"))
                profile_document = strict_json(profile_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, NativeProcessError) as error:
                raise SolverProfileError(
                    f"cannot read solver artifacts for {profile_id}"
                ) from error
            manifest_summary = validate_manifest(manifest, lane, spec)
            profile_summary = validate_profile_payload(
                profile_document, manifest_summary, spec
            )
            simplified_document, mixed_columns = simplify_profile_argmax(
                profile_document
            )
            validate_profile_payload(simplified_document, manifest_summary, spec)
            try:
                simplified_path.write_text(
                    json.dumps(simplified_document, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8",
                )
            except OSError as error:
                raise SolverProfileError(
                    f"cannot write simplified profile for {profile_id}: {error}"
                ) from error

            source_certificate = validate_certificate(
                _run_json(
                    _certify_command(certify, manifest_path, profile_path, spec),
                    timeout, f"certify source profile {profile_id}",
                ),
                expected_tree_hash=manifest_summary["hash"],
                expected_strategy_hash=profile_summary["strategy_hash"],
                expected_range_hashes=lane["range_hashes"],
                board=spec["board"],
                label=f"source certificate {profile_id}",
            )
            solve_difference = abs(
                source_certificate["nashconv_chips"] - lane["metrics"]["nash_conv"]
            )
            _require(solve_difference <=
                     1e-7 * (1.0 + abs(source_certificate["nashconv_chips"])),
                     f"solve and certificate NashConv differ for {profile_id}")

            simplified_certificate = validate_certificate(
                _run_json(
                    _certify_command(certify, manifest_path, simplified_path, spec),
                    timeout, f"certify simplified profile {profile_id}",
                ),
                expected_tree_hash=manifest_summary["hash"],
                expected_strategy_hash=simplified_document["strategy_hash"],
                expected_range_hashes=lane["range_hashes"],
                board=spec["board"],
                label=f"simplified certificate {profile_id}",
            )
            delta = (simplified_certificate["nashconv_chips"] -
                     source_certificate["nashconv_chips"])
            direction = "worse" if delta > 0.0 else ("better" if delta < 0.0 else "tied")
            profile_reports.append({
                "profile_id": profile_id,
                "board": spec["board"],
                "tree_family": tree_family,
                "legacy_tree_family": LEGACY_TREE_FAMILY,
                "context": {
                    "board": spec["board"],
                    "tree_hash": manifest_summary["hash"],
                    "range_hashes": lane["range_hashes"],
                },
                "tree": {
                    "schema": manifest_summary["schema"],
                    "hash": manifest_summary["hash"],
                    "family": tree_family,
                    "nodes": manifest_summary["nodes"],
                    "decisions": manifest_summary["decisions"],
                    "terminals": manifest_summary["terminals"],
                    "max_actions": manifest_summary["max_actions"],
                    "bet_fractions": manifest_summary["bet_fractions"],
                    "raise_fractions": manifest_summary["raise_fractions"],
                    "min_raise": manifest_summary["min_raise"],
                    "action_kinds": manifest_summary["action_kinds"],
                    "bet_action_ids": manifest_summary["bet_action_ids"],
                    "pot_limit": True,
                    "distinct_from_legacy_fold_call": (
                        tree_family != LEGACY_TREE_FAMILY
                    ),
                },
                "ranges": manifest_summary["ranges"],
                "solver": {
                    "algorithm": spec["algorithm"],
                    "seed": spec["seed"],
                    "iterations": spec["iterations"],
                    "exploitability_interval": spec["exploitability_interval"],
                    "progress": lane["progress"],
                    "metrics": lane["metrics"],
                },
                "source_profile": {
                    "policy": "solver_average_policy",
                    "strategy_hash": profile_summary["strategy_hash"],
                    "averaging": profile_summary["averaging"],
                    "quantization": profile_summary["quantization"],
                    "combo_width": profile_summary["combo_width"],
                    "certificate": source_certificate,
                },
                "simplified_profile": {
                    "policy": "argmax_average_policy_v1",
                    "strategy_hash": simplified_document["strategy_hash"],
                    "averaging": simplified_document["averaging"],
                    "quantization": simplified_document["quantization"],
                    "combo_width": simplified_certificate["combo_width"],
                    "mixed_columns_replaced": mixed_columns,
                    "certificate": simplified_certificate,
                },
                "paired_delta_simplified_minus_source": {
                    "nash_conv_chips": delta,
                    "exploitability_chips": (
                        simplified_certificate["exploitability_chips"] -
                        source_certificate["exploitability_chips"]
                    ),
                    "br_gap_chips": [
                        simplified_certificate["br_gap_chips"][player] -
                        source_certificate["br_gap_chips"][player]
                        for player in range(2)
                    ],
                    "direction": direction,
                },
                "solve_certificate_nash_conv_abs_diff_chips": solve_difference,
            })
    return {
        "schema": REPORT_SCHEMA,
        "protocol": "offline; bounded solver-resolved PLO4 river profiles; "
                    "exact per-profile best-response certification",
        "tree_family": tree_family,
        "legacy_tree_family": LEGACY_TREE_FAMILY,
        "distinct_from_legacy_tree_family": tree_family != LEGACY_TREE_FAMILY,
        "profiles": profile_reports,
        "summary": summarize_profiles(profile_reports),
        "limitations": [
            "Finite bounded profiles only; no population or global equilibrium claim.",
            "The multi-size raise tree family is one declared family, not broad tree coverage.",
            "The simplified policy is a per-combo argmax conversion, not a compact scorecard rule.",
            "Exact certification covers each declared tree, board and weighted ranges only.",
        ],
        "runtime_dependencies_added": [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--lane-a", type=Path, required=True)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        fixture = strict_json(args.fixture.resolve().read_text(encoding="utf-8"))
        report = evaluate_solver_profiles(
            fixture, args.lane_a, args.certify, timeout=args.timeout
        )
        encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except (SolverProfileError, OSError, UnicodeError,
            json.JSONDecodeError, TypeError, ValueError) as error:
        print(f"strategy-solver-profiles: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
