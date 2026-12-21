#!/usr/bin/env python3
"""Export solver-resolved PLO4 profile rows to the C rule/scorecard pipeline.

This offline research adapter for issue #555 drives the existing
`pe-plo4-lane-a`, `pe-plo4-certify` and `pe-strategy-rules` tools. For each
declared solver profile it:

1. solves and validates one bounded PLO4 river tree and frozen average profile;
2. certifies the profile exactly and recomputes both players' exact policy
   values from the exported per-decision rows;
3. exports, for every decision node, a `pe-strategy-context/v1` CSV sidecar and
   a `pe-strategy-rule-rows/v1` CSV row file with hand masks, normalized joint
   reach weights, frozen action probabilities and exact conditional action EVs;
4. feeds each exported context/row pair to `pe-strategy-rules`: scorecard
   learning on two-action nodes and mixed distribution rule extraction on
   nodes with three or more actions;
5. records deterministic source hashes, fit summaries and explicit limits.

It adds no solver engine, runtime dependency or population claim.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import subprocess
import sys
import tempfile
from collections import Counter, deque
from functools import cache
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from solver_profiles import (
    LEGACY_TREE_FAMILY,
    SolverProfileError,
    _certify_command,
    _lane_command,
    _require,
    _run_json,
    validate_certificate,
    validate_fixture,
    validate_lane_report,
    validate_manifest,
    validate_profile_payload,
)

REPORT_SCHEMA = "pe-strategy-generalization-solver-rows/v1"
CONTEXT_SCHEMA = "pe-strategy-context/v1"
ROW_SCHEMA = "pe-strategy-rule-rows/v1"
DEFAULT_TIMEOUT_SECONDS = 120
DEFAULT_PLO4_VARIANT_ID = 4
DEFAULT_STREET_ID = 3
DECK_CARD_COUNT = 52
PE_HF_DIM_MADE = 1 << 0
PE_HF_K_DIMS = 48

_RANKS = "23456789TJQKA"
_SUITS = "cdhs"
_CONTEXT_COLUMNS = (
    "decision_context_hash,game_id,variant_id,deck_card_count,street_id,"
    "acting_seat,seat_count,board_card_count,board_mask,legal_action_count,"
    "canonical_game_hash,game_tree_hash,frozen_policy_hash,"
    "ordered_history_hash,seat_state_hash,pot_commitments_stacks_hash,"
    "rules_hash,payoff_hash,rake_hash,antes_hash,legal_actions_hash,"
    "range_provenance_hash,chance_provenance_hash"
)
_ROW_COLUMNS = "hand_mask,reach_weight,action_probabilities,conditional_action_ev"


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _format_number(value: float) -> str:
    return format(float(value), ".17g")


def _write_lf(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _card_id(card: str) -> int:
    return _RANKS.index(card[0]) + 13 * _SUITS.index(card[1])


def parse_weighted_range(text: str, label: str) -> list[dict[str, Any]]:
    """Parse one weighted PLO4 range into canonical mask-sorted combos."""
    _require(isinstance(text, str) and text.strip(),
             f"{label} must be a non-empty range string")
    entries: list[dict[str, Any]] = []
    seen_masks: set[int] = set()
    for raw in text.split(","):
        entry = raw.strip()
        _require(bool(entry), f"{label} contains an empty range entry")
        hand, _, weight_text = entry.partition(":")
        hand = hand.strip()
        _require(len(hand) == 8, f"{label} entry {entry!r} must specify four cards")
        cards = [hand[index:index + 2] for index in range(0, 8, 2)]
        mask = 0
        for card in cards:
            _require(card[0] in _RANKS and card[1] in _SUITS,
                     f"{label} entry {entry!r} contains an invalid card")
            bit = _card_id(card)
            _require((mask >> bit) & 1 == 0,
                     f"{label} entry {entry!r} repeats a card")
            mask |= 1 << bit
        _require(mask not in seen_masks, f"{label} repeats a hand mask")
        seen_masks.add(mask)
        if weight_text:
            try:
                weight = float(weight_text)
            except ValueError as error:
                raise SolverProfileError(
                    f"{label} entry {entry!r} has an invalid weight"
                ) from error
            _require(math.isfinite(weight) and weight >= 0.0,
                     f"{label} entry {entry!r} weight must be finite and nonnegative")
        else:
            weight = 1.0
        entries.append({
            "mask": mask,
            "weight": float(weight),
            "cards": tuple(cards),
            "label": hand,
        })
    entries.sort(key=lambda item: item["mask"])
    return entries


def _evaluate_five(cards: list[str]) -> tuple[int, ...]:
    ranks = sorted((_RANKS.index(card[0]) for card in cards), reverse=True)
    suits = [card[1] for card in cards]
    counts = Counter(ranks)
    flush = len(set(suits)) == 1
    unique = sorted(set(ranks), reverse=True)
    straight_high: int | None = None
    if len(unique) == 5:
        if unique[0] - unique[4] == 4:
            straight_high = unique[0]
        elif unique == [12, 3, 2, 1, 0]:
            straight_high = 3
    groups = sorted(counts.items(), key=lambda item: (-item[1], -item[0]))
    shape = tuple(count for _, count in groups)
    ordered = [rank for rank, _ in groups]
    if flush and straight_high is not None:
        return (8, straight_high)
    if shape == (4, 1):
        return (7, ordered[0], ordered[1])
    if shape == (3, 2):
        return (6, ordered[0], ordered[1])
    if flush:
        return (5, *ranks)
    if straight_high is not None:
        return (4, straight_high)
    if shape == (3, 1, 1):
        return (3, *ordered)
    if shape == (2, 2, 1):
        pairs = sorted((rank for rank, count in groups if count == 2),
                       reverse=True)
        kicker = next(rank for rank, count in groups if count == 1)
        return (2, pairs[0], pairs[1], kicker)
    if shape == (2, 1, 1, 1):
        return (1, ordered[0], ordered[1], ordered[2], ordered[3])
    return (0, *ranks)


def omaha_best_value(hole: tuple[str, ...], board: list[str]) -> tuple[int, ...]:
    """Exact PLO4 high-hand rank using exactly two hole and three board cards."""
    _require(isinstance(hole, (tuple, list)) and len(hole) == 4,
             "PLO4 hand evaluation requires four hole cards")
    best: tuple[int, ...] | None = None
    for hole_pair in itertools.combinations(hole, 2):
        for board_triple in itertools.combinations(board, 3):
            value = _evaluate_five(list(hole_pair) + list(board_triple))
            if best is None or value > best:
                best = value
    _require(best is not None, "PLO4 hand evaluation requires four hole cards")
    return best


def _hand_feature_key(category: int) -> int:
    return (PE_HF_DIM_MADE << PE_HF_K_DIMS) | (category & 0xF)


def _board_cards_from_text(board: str) -> list[str]:
    parts = board.split(",") if "," in board else [
        board[index:index + 2] for index in range(0, len(board), 2)
    ]
    cards = [part.strip() for part in parts]
    cards = [card[0].upper() + card[1].lower()
             if len(card) == 2 else card for card in cards]
    _require(len(cards) == 5 and all(
        len(card) == 2 and card[0] in _RANKS and card[1] in _SUITS
        for card in cards), "board must contain five valid cards")
    return cards


def _board_mask(board_cards: list[str]) -> int:
    mask = 0
    for card in board_cards:
        mask |= 1 << _card_id(card)
    return mask


def build_context_record(
    *,
    profile_index: int,
    manifest: dict[str, Any],
    spec: dict[str, Any],
    profile_document: dict[str, Any],
    node: dict[str, Any],
) -> dict[str, str]:
    """Build the 23 scalar/hash fields of a `pe-strategy-context/v1` row."""
    board_cards = _board_cards_from_text(spec["board"])
    action_ids = [action["id"] for action in node["actions"]]
    action_kinds = [action["kind"] for action in node["actions"]]
    terminal_entries = [
        {
            "id": item["id"],
            "path": item["path"],
            "kind": item.get("terminal_kind"),
            "pot": item.get("pot"),
            "invested": item.get("invested"),
            "rake": item.get("rake"),
            "payoff": item.get("payoff"),
            "winner": item.get("winner"),
        }
        for item in manifest["nodes"]
        if item.get("terminal")
    ]
    context_core = {
        "profile_index": profile_index,
        "profile_id": spec["profile_id"],
        "tree_hash": manifest["tree_hash"],
        "strategy_hash": profile_document["strategy_hash"],
        "range_hashes": [
            entry["hash"] for entry in manifest["ranges"]
        ],
        "board": spec["board"],
        "node_id": node["id"],
        "path": node["path"],
        "player": node["player"],
        "action_ids": action_ids,
    }
    fields = {
        "decision_context_hash": _canonical_sha256(context_core),
        "game_id": str(profile_index + 1),
        "variant_id": str(DEFAULT_PLO4_VARIANT_ID),
        "deck_card_count": str(DECK_CARD_COUNT),
        "street_id": str(DEFAULT_STREET_ID),
        "acting_seat": str(int(node["player"])),
        "seat_count": str(int(manifest["seats"])),
        "board_card_count": str(len(board_cards)),
        "board_mask": f"0x{_board_mask(board_cards):016x}",
        "legal_action_count": str(len(action_ids)),
        "canonical_game_hash": _canonical_sha256({
            "game": "plo4_river_tree",
            "variant_id": DEFAULT_PLO4_VARIANT_ID,
            "board": spec["board"],
            "pot": manifest["pot"],
            "stacks": manifest["stacks"],
            "invested": manifest["invested"],
            "big_blind": manifest["big_blind"],
            "seat_count": manifest["seats"],
        }),
        "game_tree_hash": manifest["tree_hash"],
        "frozen_policy_hash": profile_document["strategy_hash"],
        "ordered_history_hash": _canonical_sha256({
            "node_id": node["id"],
            "path": node["path"],
            "action_ids": action_ids,
        }),
        "seat_state_hash": _canonical_sha256({
            "acting_seat": node["player"],
            "pot": node["pot"],
            "to_call": node.get("to_call"),
            "stacks": node.get("stacks"),
            "invested": node.get("invested"),
            "min_raise": node.get("min_raise"),
        }),
        "pot_commitments_stacks_hash": _canonical_sha256({
            "pot": node["pot"],
            "invested": node.get("invested"),
            "stacks": node.get("stacks"),
            "round_contrib": node.get("round_contrib"),
            "rake": manifest.get("rake"),
        }),
        "rules_hash": _canonical_sha256({
            "pot_limit": manifest["pot_limit"],
            "big_blind": manifest["big_blind"],
            "min_raise": manifest["min_raise"],
            "bet_fractions": manifest["bet_fractions"],
            "raise_fractions": manifest["raise_fractions"],
            "raise_cap": manifest.get("raise_cap"),
        }),
        "payoff_hash": _canonical_sha256({
            "terminals": terminal_entries,
        }),
        "rake_hash": _canonical_sha256({
            "rake": manifest.get("rake"),
            "rounding_chip": manifest.get("rounding_chip"),
        }),
        "antes_hash": _canonical_sha256({"antes": [0, 0]}),
        "legal_actions_hash": _canonical_sha256({
            "action_ids": action_ids,
            "action_kinds": action_kinds,
        }),
        "range_provenance_hash": _canonical_sha256({
            "range0": spec["range0"],
            "range1": spec["range1"],
            "range_hashes": [entry["hash"] for entry in manifest["ranges"]],
        }),
        "chance_provenance_hash": _canonical_sha256({
            "board": spec["board"],
            "board_mask": f"0x{_board_mask(board_cards):016x}",
            "deck_card_count": DECK_CARD_COUNT,
        }),
    }
    return fields


def context_csv_text(fields: dict[str, str]) -> str:
    """Serialize one context record in the exact sidecar CSV column order."""
    column_names = _CONTEXT_COLUMNS.split(",")
    _require(set(fields) == set(column_names),
             "context record keys do not match the context CSV columns")
    row = ",".join(fields[name] for name in column_names)
    return f"schema,{CONTEXT_SCHEMA}\n{_CONTEXT_COLUMNS}\n{row}\n"


def rows_csv_text(rows: list[dict[str, Any]]) -> str:
    """Serialize exported decision rows in `pe-strategy-rule-rows/v1` format."""
    lines = [f"schema,{ROW_SCHEMA}", _ROW_COLUMNS]
    for row in rows:
        probabilities = "|".join(
            _format_number(value) for value in row["action_probabilities"]
        )
        evs = row["conditional_action_ev"]
        if evs is None or all(value is None for value in evs):
            ev_text = ""
        else:
            _require(all(value is not None for value in evs),
                     "conditional action EV vector must be complete or empty")
            ev_text = "|".join(_format_number(value) for value in evs)
        lines.append(
            f"0x{int(row['hand_mask']):016x},"
            f"{_format_number(row['reach_weight'])},"
            f"{probabilities},{ev_text}"
        )
    return "\n".join(lines) + "\n"


def export_decision_rows(
    *,
    manifest: dict[str, Any],
    spec: dict[str, Any],
    profile_document: dict[str, Any],
    board_cards: list[str],
    ranges: list[list[dict[str, Any]]],
    node_id: int,
    reach: dict[int, tuple[list[float], list[float]]],
) -> dict[str, Any]:
    """Compute exact reach weights and conditional action EVs for one node."""
    nodes = {int(node["id"]): node for node in manifest["nodes"]}
    node = nodes.get(node_id)
    _require(node is not None and not node.get("terminal"),
             f"decision node {node_id} is not in the tree manifest")
    probabilities = {
        int(row["node"]): row["probabilities"]
        for row in profile_document["decisions"]
    }
    _require(node_id in probabilities,
             f"frozen profile is missing decision node {node_id}")
    player = int(node["player"])
    opponent = 1 - player
    actions = node["actions"]
    action_count = len(actions)
    node_probabilities = probabilities[node_id]
    _require(len(node_probabilities) == action_count,
             f"node {node_id} action count differs from the frozen profile")

    prior = [[combo["weight"] for combo in ranges[p]] for p in range(2)]
    joint_mass = sum(
        prior[0][c0] * prior[1][c1]
        for c0, combo0 in enumerate(ranges[0])
        for c1, combo1 in enumerate(ranges[1])
        if combo0["mask"] & combo1["mask"] == 0
    )
    _require(joint_mass > 0.0,
             f"node {node_id} has zero compatible joint range mass")

    hand_rank = [
        [omaha_best_value(combo["cards"], board_cards) for combo in ranges[p]]
        for p in range(2)
    ]

    @cache
    def showdown_value(current_node_id: int, hero: int,
                       hero_combo: int, opponent_combo: int) -> float:
        current = nodes[current_node_id]
        _require(current.get("terminal") is True,
                 f"node {current_node_id} is not terminal")
        hero_rank = hand_rank[hero][hero_combo]
        opponent_rank = hand_rank[1 - hero][opponent_combo]
        pot = float(current["pot"]) - float(current.get("rake", 0.0))
        invested = float(current["invested"][hero])
        if hero_rank > opponent_rank:
            return pot - invested
        if hero_rank < opponent_rank:
            return -invested
        return pot * 0.5 - invested

    @cache
    def node_value(current_node_id: int, hero: int,
                   hero_combo: int, opponent_combo: int) -> float:
        current = nodes[current_node_id]
        if current.get("terminal"):
            if current.get("terminal_kind") == "fold":
                return float(current["payoff"][hero])
            return showdown_value(current_node_id, hero,
                                  hero_combo, opponent_combo)
        acting = int(current["player"])
        own_combo = hero_combo if acting == hero else opponent_combo
        total = 0.0
        for action_index, action in enumerate(current["actions"]):
            total += float(probabilities[current_node_id][action_index][own_combo]) * \
                node_value(int(action["child"]), hero,
                           hero_combo, opponent_combo)
        return total

    current_reach = reach[node_id]
    opponent_weights = [
        prior[opponent][combo] * current_reach[opponent][combo]
        for combo in range(len(ranges[opponent]))
    ]
    rows: list[dict[str, Any]] = []
    for combo, combo_entry in enumerate(ranges[player]):
        mask = combo_entry["mask"]
        _require(mask & _board_mask(board_cards) == 0,
                 f"node {node_id} combo {combo_entry['label']} overlaps the board")
        compatible_weights = [
            opponent_weights[other]
            for other, other_entry in enumerate(ranges[opponent])
            if mask & other_entry["mask"] == 0
        ]
        denominator = sum(compatible_weights)
        reach_weight = (
            prior[player][combo] * current_reach[player][combo] *
            denominator / joint_mass
        )
        evs: list[float | None]
        if denominator <= 0.0:
            evs = [None] * action_count
        else:
            evs = []
            for action in actions:
                child = int(action["child"])
                numerator = 0.0
                for other, other_entry in enumerate(ranges[opponent]):
                    if mask & other_entry["mask"] != 0:
                        continue
                    hero_combo, opponent_combo = (
                        (combo, other) if player == 0 else (other, combo)
                    )
                    numerator += opponent_weights[other] * node_value(
                        child, player, hero_combo, opponent_combo
                    )
                evs.append(numerator / denominator)
        row_probabilities = [
            float(node_probabilities[action][combo])
            for action in range(action_count)
        ]
        _require(abs(sum(row_probabilities) - 1.0) <= 1e-9,
                 f"node {node_id} combo {combo} probabilities are not normalized")
        rank = hand_rank[player][combo]
        rows.append({
            "hand_mask": mask,
            "hand": combo_entry["label"],
            "made_category": int(rank[0]),
            "made_predicate_key": f"0x{_hand_feature_key(int(rank[0])):016x}",
            "reach_weight": reach_weight,
            "action_probabilities": row_probabilities,
            "conditional_action_ev": evs,
        })
    rows.sort(key=lambda row: row["hand_mask"])
    _require(len({row["hand_mask"] for row in rows}) == len(rows),
             f"node {node_id} exported duplicate hand masks")
    return {
        "rows": rows,
        "joint_mass": joint_mass,
        "joint_reach_mass_ratio": sum(row["reach_weight"] for row in rows),
        "policy_value_by_player": {
            str(hero): _policy_value_for_player(
                hero, ranges, prior, joint_mass, node_value
            )
            for hero in (0, 1)
        },
    }


def _policy_value_for_player(
    hero: int,
    ranges: list[list[dict[str, Any]]],
    prior: list[list[float]],
    joint_mass: float,
    node_value: Any,
) -> float:
    opponent = 1 - hero
    total = 0.0
    for hero_combo, hero_entry in enumerate(ranges[hero]):
        for opponent_combo, opponent_entry in enumerate(ranges[opponent]):
            if hero_entry["mask"] & opponent_entry["mask"] != 0:
                continue
            total += (
                prior[hero][hero_combo] * prior[opponent][opponent_combo] *
                node_value(0, hero, hero_combo, opponent_combo)
            )
    return total / joint_mass


def _forward_reach(
    manifest: dict[str, Any],
    profile_document: dict[str, Any],
    ranges: list[list[dict[str, Any]]],
) -> dict[int, tuple[list[float], list[float]]]:
    nodes = {int(node["id"]): node for node in manifest["nodes"]}
    probabilities = {
        int(row["node"]): row["probabilities"]
        for row in profile_document["decisions"]
    }
    reach: dict[int, tuple[list[float], list[float]]] = {
        0: (
            [1.0] * len(ranges[0]),
            [1.0] * len(ranges[1]),
        )
    }
    queue: deque[int] = deque([0])
    while queue:
        node_id = queue.popleft()
        node = nodes[node_id]
        if node.get("terminal"):
            continue
        player = int(node["player"])
        node_probabilities = probabilities[node_id]
        for action_index, action in enumerate(node["actions"]):
            child = int(action["child"])
            _require(child not in reach,
                     f"tree node {child} has more than one parent")
            parent_reach = reach[node_id]
            child_reach = [list(parent_reach[0]), list(parent_reach[1])]
            for combo in range(len(ranges[player])):
                child_reach[player][combo] *= float(
                    node_probabilities[action_index][combo]
                )
            reach[child] = (child_reach[0], child_reach[1])
            queue.append(child)
    expected = set(nodes)
    _require(set(reach) == expected,
             "forward reach does not cover every tree node")
    return reach


def _tool_command(tool: Path, arguments: list[str]) -> list[str]:
    return [str(tool), *arguments]


def _run_fit(command: list[str], json_path: Path, timeout: int, label: str,
             accepted_codes: tuple[int, ...] = (0,)) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SolverProfileError(f"{label} failed to run: {error}") from error
    if completed.returncode not in accepted_codes:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise SolverProfileError(
            f"{label} failed with exit code {completed.returncode}: "
            f"{detail[-1000:]}"
        )
    try:
        report = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise SolverProfileError(
            f"{label} emitted invalid JSON: {error}"
        ) from error
    _require(isinstance(report, dict), f"{label} result must be a JSON object")
    return report


def _fit_scorecard(
    tool: Path,
    context_path: Path,
    rows_path: Path,
    rows: list[dict[str, Any]],
    provenance: str,
    fit_path: Path,
    timeout: int,
    label: str,
) -> dict[str, Any]:
    keys = sorted({row["made_predicate_key"] for row in rows})
    arguments = [
        "--context-csv", str(context_path),
        "--rows-csv", str(rows_path),
        "--conditional-ev-provenance", provenance,
        "--feature-dimensions", hex(PE_HF_DIM_MADE),
        "--scorecard",
        "--scorecard-predicates", ",".join(keys),
        "--scorecard-max-predicates", str(min(2, len(keys))),
        "--scorecard-max-abs-points", "2",
        "--scorecard-threshold-min", "-2",
        "--scorecard-threshold-max", "2",
        "--scorecard-min-ev-support-combos", "1",
        "--scorecard-min-ev-support-weight", "0",
        "--scorecard-min-ev-coverage", "0.5",
        "--scorecard-max-states", "10000",
        "--scorecard-tie-action", "0",
        "--json", str(fit_path),
    ]
    report = _run_fit(
        _tool_command(tool, arguments), fit_path, timeout, label,
        accepted_codes=(0, 4),
    )
    return {
        "kind": "scorecard",
        "status": report.get("status"),
        "complete": report.get("complete"),
        "optimality": report.get("optimality"),
        "feature_dimensions": PE_HF_DIM_MADE,
        "predicate_candidates": keys,
        "model": report.get("scorecard"),
        "metrics": report.get("metrics"),
        "game_certificate": report.get("game_certificate"),
        "conditional_ev_provenance": report.get("conditional_ev_provenance"),
        "training_rows_sha256": report.get("training_rows_sha256"),
    }


def _fit_rules(
    tool: Path,
    context_path: Path,
    rows_path: Path,
    provenance: str,
    fit_path: Path,
    timeout: int,
    label: str,
) -> dict[str, Any]:
    arguments = [
        "--context-csv", str(context_path),
        "--rows-csv", str(rows_path),
        "--conditional-ev-provenance", provenance,
        "--feature-dimensions", hex(PE_HF_DIM_MADE),
        "--mode", "mixed",
        "--max-criteria", "2",
        "--max-rules", "64",
        "--max-candidates", "4096",
        "--minimum-support-combos", "1",
        "--minimum-support-weight", "0",
        "--minimum-weighted-probability", "0.5",
        "--json", str(fit_path),
    ]
    report = _run_fit(
        _tool_command(tool, arguments), fit_path, timeout, label,
    )
    return {
        "kind": "rules_mixed_distribution",
        "status": report.get("status"),
        "complete": report.get("complete"),
        "budget_exhausted": report.get("budget_exhausted"),
        "rules_limited": report.get("rules_limited"),
        "candidate_count": report.get("candidate_count"),
        "qualifying_rules": report.get("qualifying_rules"),
        "settings": report.get("settings"),
        "application": report.get("application"),
        "conditional_ev": report.get("conditional_ev"),
        "source_action_mass": report.get("source_action_mass"),
        "action_absence_reasons": report.get("action_absence_reasons"),
        "training_rows_sha256": (report.get("training_rows_sha256") or
                                 report.get("source_rows_sha256")),
        "source_rows_sha256": report.get("source_rows_sha256"),
    }


def evaluate_solver_profile_rows(
    fixture: Any,
    lane_a: Path,
    certify: Path,
    strategy_rules: Path,
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Export every solver-profile decision node and run C rule/scorecard fits."""
    parsed = validate_fixture(fixture)
    lane_a = Path(lane_a)
    certify = Path(certify)
    strategy_rules = Path(strategy_rules)
    _require(lane_a.is_file(), f"lane-a executable not found: {lane_a}")
    _require(certify.is_file(), f"certify executable not found: {certify}")
    _require(strategy_rules.is_file(),
             f"strategy-rules executable not found: {strategy_rules}")
    tree_family = parsed["tree_family"]
    profile_reports: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="pe555-solver-rows-") as directory:
        temporary = Path(directory)
        for profile_index, spec in enumerate(parsed["profiles"]):
            profile_id = spec["profile_id"]
            prefix = f"profile-{profile_index}"
            manifest_path = temporary / f"{prefix}-manifest.json"
            profile_path = temporary / f"{prefix}-profile.json"

            lane = validate_lane_report(
                _run_json(
                    _lane_command(lane_a, spec, manifest_path, profile_path),
                    timeout, f"lane-a profile {profile_id}",
                ),
                spec,
            )
            try:
                manifest = json.loads(
                    manifest_path.read_text(encoding="utf-8")
                )
                profile_document = json.loads(
                    profile_path.read_text(encoding="utf-8")
                )
            except (OSError, UnicodeError, json.JSONDecodeError) as error:
                raise SolverProfileError(
                    f"cannot read solver artifacts for {profile_id}: {error}"
                ) from error
            manifest_summary = validate_manifest(manifest, lane, spec)
            profile_summary = validate_profile_payload(
                profile_document, manifest_summary, spec
            )
            raw_certificate = _run_json(
                _certify_command(certify, manifest_path, profile_path, spec),
                timeout, f"certify source profile {profile_id}",
            )
            certificate = validate_certificate(
                raw_certificate,
                expected_tree_hash=manifest_summary["hash"],
                expected_strategy_hash=profile_summary["strategy_hash"],
                expected_range_hashes=lane["range_hashes"],
                board=spec["board"],
                label=f"source certificate {profile_id}",
            )
            _require(lane["metrics"]["nash_conv"] >= -1e-9,
                     f"invalid NashConv for profile {profile_id}")
            board_cards = _board_cards_from_text(spec["board"])
            ranges = [
                parse_weighted_range(spec["range0"], f"{profile_id}.range0"),
                parse_weighted_range(spec["range1"], f"{profile_id}.range1"),
            ]
            reach = _forward_reach(manifest, profile_document, ranges)
            decision_nodes = sorted(
                (
                    node for node in manifest["nodes"]
                    if not node.get("terminal")
                ),
                key=lambda node: int(node["id"]),
            )
            node_reports: list[dict[str, Any]] = []
            recomputed_policy_values: dict[str, Any] | None = None
            for node in decision_nodes:
                node_id = int(node["id"])
                exported = export_decision_rows(
                    manifest=manifest,
                    spec=spec,
                    profile_document=profile_document,
                    board_cards=board_cards,
                    ranges=ranges,
                    node_id=node_id,
                    reach=reach,
                )
                if recomputed_policy_values is None:
                    recomputed_policy_values = exported["policy_value_by_player"]
                context_fields = build_context_record(
                    profile_index=profile_index,
                    manifest=manifest,
                    spec=spec,
                    profile_document=profile_document,
                    node=node,
                )
                context_text = context_csv_text(context_fields)
                rows_text = rows_csv_text(exported["rows"])
                context_hash = "sha256:" + hashlib.sha256(
                    context_text.encode("utf-8")
                ).hexdigest()
                rows_hash = "sha256:" + hashlib.sha256(
                    rows_text.encode("utf-8")
                ).hexdigest()
                context_path = temporary / f"{prefix}-node-{node_id}-context.csv"
                rows_path = temporary / f"{prefix}-node-{node_id}-rows.csv"
                fit_path = temporary / f"{prefix}-node-{node_id}-fit.json"
                _write_lf(context_path, context_text)
                _write_lf(rows_path, rows_text)
                action_count = len(node["actions"])
                if action_count == 2:
                    fit = _fit_scorecard(
                        strategy_rules, context_path, rows_path,
                        exported["rows"], rows_hash, fit_path, timeout,
                        f"scorecard fit {profile_id} node {node_id}",
                    )
                elif action_count >= 3:
                    fit = _fit_rules(
                        strategy_rules, context_path, rows_path, rows_hash,
                        fit_path, timeout,
                        f"rule extraction {profile_id} node {node_id}",
                    )
                else:
                    fit = None
                node_reports.append({
                    "node": node_id,
                    "path": node["path"],
                    "player": int(node["player"]),
                    "action_ids": [action["id"] for action in node["actions"]],
                    "action_count": action_count,
                    "decision_context_hash": context_fields["decision_context_hash"],
                    "context_csv_sha256": context_hash,
                    "rows_csv_sha256": rows_hash,
                    "conditional_ev_provenance": rows_hash,
                    "row_count": len(exported["rows"]),
                    "positive_reach_row_count": sum(
                        1 for row in exported["rows"]
                        if row["reach_weight"] > 0.0
                    ),
                    "reach_weight_sum": exported["joint_reach_mass_ratio"],
                    "rows": exported["rows"],
                    "fit": fit,
                })
            certified_values = [
                float(value) for value in
                raw_certificate.get("policy_value", {}).get("chips", [])
            ]
            _require(len(certified_values) == 2,
                     f"certificate for {profile_id} lacks two policy values")
            _require(recomputed_policy_values is not None,
                     f"profile {profile_id} has no decision nodes")
            differences = [
                abs(float(recomputed_policy_values[str(player)]) -
                    certified_values[player])
                for player in range(2)
            ]
            _require(all(diff <= 1e-8 * (1.0 + abs(value))
                         for diff, value in zip(differences, certified_values)),
                     f"recomputed policy values differ from certificate for {profile_id}")
            scorecard_nodes = [n for n in node_reports if n["fit"]
                               and n["fit"]["kind"] == "scorecard"]
            rule_nodes = [n for n in node_reports if n["fit"]
                          and n["fit"]["kind"] == "rules_mixed_distribution"]
            profile_reports.append({
                "profile_id": profile_id,
                "board": spec["board"],
                "tree_family": tree_family,
                "legacy_tree_family": LEGACY_TREE_FAMILY,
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
                    "pot_limit": True,
                    "distinct_from_legacy_fold_call": (
                        tree_family != LEGACY_TREE_FAMILY
                    ),
                },
                "ranges": manifest_summary["ranges"],
                "source_profile": {
                    "policy": "solver_average_policy",
                    "strategy_hash": profile_summary["strategy_hash"],
                    "averaging": profile_summary["averaging"],
                    "quantization": profile_summary["quantization"],
                    "combo_width": profile_summary["combo_width"],
                    "certificate": certificate,
                    "policy_value_chips": certified_values,
                },
                "policy_value_recompute": {
                    "certified_chips": certified_values,
                    "recomputed_chips": [
                        float(recomputed_policy_values[str(player)])
                        for player in range(2)
                    ],
                    "abs_difference_chips": differences,
                    "max_abs_difference_chips": max(differences),
                },
                "export_summary": {
                    "decision_nodes": len(node_reports),
                    "total_rows": sum(n["row_count"] for n in node_reports),
                    "scorecard_nodes": len(scorecard_nodes),
                    "rule_nodes": len(rule_nodes),
                    "distinct_decision_context_hashes": len({
                        n["decision_context_hash"] for n in node_reports
                    }),
                },
                "nodes": node_reports,
            })
    return {
        "schema": REPORT_SCHEMA,
        "protocol": "offline; solver-resolved bounded PLO4 river profile rows "
                    "exported to the existing C strategy context/rows CSV "
                    "contract and fitted with pe-strategy-rules",
        "tree_family": tree_family,
        "legacy_tree_family": LEGACY_TREE_FAMILY,
        "distinct_from_legacy_tree_family": tree_family != LEGACY_TREE_FAMILY,
        "profiles": profile_reports,
        "summary": summarize_solver_profile_rows(profile_reports),
        "limitations": [
            "Finite bounded profiles only; no population or global equilibrium claim.",
            "Each exported CSV pair describes one declared decision node, tree, board and weighted range.",
            "Fits are descriptive fits on the exported rows; they do not certify the fitted policy against the exact solver game.",
            "Conditional action EV provenance is the SHA-256 of the exported rows CSV bytes.",
            "The multi-size raise tree family is one declared family, not broad tree coverage.",
        ],
        "runtime_dependencies_added": [],
    }


def summarize_solver_profile_rows(profiles: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize exported nodes, rows and C fitting results."""
    _require(isinstance(profiles, list) and profiles,
             "at least one profile export is required for a summary")
    nodes = [node for profile in profiles for node in profile["nodes"]]
    scorecard_nodes = [
        node for node in nodes
        if node.get("fit") and node["fit"]["kind"] == "scorecard"
    ]
    rule_nodes = [
        node for node in nodes
        if node.get("fit") and node["fit"]["kind"] == "rules_mixed_distribution"
    ]
    return {
        "profile_count": len(profiles),
        "exported_decision_nodes": len(nodes),
        "exported_row_count": sum(node["row_count"] for node in nodes),
        "scorecard_fit_count": len(scorecard_nodes),
        "scorecard_complete_count": sum(
            1 for node in scorecard_nodes
            if node["fit"].get("complete") is True
        ),
        "scorecard_model_count": sum(
            1 for node in scorecard_nodes
            if node["fit"].get("model") is not None
        ),
        "rule_fit_count": len(rule_nodes),
        "rule_complete_count": sum(
            1 for node in rule_nodes
            if node["fit"].get("complete") is True
        ),
        "rule_qualifying_rule_count": sum(
            int(node["fit"].get("qualifying_rules") or 0)
            for node in rule_nodes
        ),
        "distinct_decision_context_hashes": len({
            node["decision_context_hash"] for node in nodes
        }),
        "max_policy_value_recompute_abs_diff_chips": max(
            float(profile["policy_value_recompute"]["max_abs_difference_chips"])
            for profile in profiles
        ),
        "all_policy_values_exact": all(
            float(profile["policy_value_recompute"]["max_abs_difference_chips"])
            <= 1e-8 * (1.0 + max(abs(float(value)) for value in
                                  profile["policy_value_recompute"]["certified_chips"]))
            for profile in profiles
        ),
        "uncertainty": (
            "descriptive counts across the declared finite solver profiles; "
            "not a confidence interval or population estimate"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--lane-a", type=Path, required=True)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--strategy-rules", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        fixture = json.loads(args.fixture.resolve().read_text(encoding="utf-8"))
        report = evaluate_solver_profile_rows(
            fixture, args.lane_a, args.certify, args.strategy_rules,
            timeout=args.timeout,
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
        print(f"strategy-solver-profile-rows: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
