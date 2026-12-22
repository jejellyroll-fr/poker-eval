"""Exact bounded PLO4 turn-to-river chance transitions for weighted ranges.

This module computes only deal compatibility and conditional chance mass. It
does not create betting policies, carry action reach, or evaluate payoffs.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

_CARD = re.compile(r"^[2-9TJQKA][cdhs]$")
RANKS = "23456789TJQKA"
SUITS = "cdhs"
DECK = tuple(rank + suit for rank in RANKS for suit in SUITS)


class TurnRiverChanceError(ValueError):
    """Invalid turn board or weighted PLO4 private range input."""


def _cards(value: Any, label: str, expected: int) -> tuple[str, ...]:
    if not isinstance(value, str) or len(value) != expected * 2:
        raise TurnRiverChanceError(f"{label} must encode exactly {expected} cards")
    cards = tuple(value[offset:offset + 2] for offset in range(0, len(value), 2))
    if any(not _CARD.fullmatch(card) for card in cards) or len(set(cards)) != expected:
        raise TurnRiverChanceError(f"{label} contains malformed or duplicate cards")
    return cards


def enumerate_turn_river_chance(
    board: str,
    ranges: Sequence[Sequence[Mapping[str, Any]]],
) -> dict[str, Any]:
    """Enumerate all compatible weighted combo pairs and their legal rivers.

    `ranges` must be seat ordered. A compatible pair contributes joint mass
    `weight0 * weight1`; conditional on that exact pair, each remaining river
    card has probability `1 / legal_river_count`. The returned marginal river
    distribution averages these pair-conditional transitions using normalized
    joint range mass.
    """
    board_cards = _cards(board, "turn board", 4)
    if not isinstance(ranges, Sequence) or isinstance(ranges, (str, bytes)) or len(ranges) != 2:
        raise TurnRiverChanceError("exactly two ordered seat ranges are required")
    parsed: list[list[tuple[str, ...] | tuple[tuple[str, ...], float]]] = []
    for seat, range_rows in enumerate(ranges):
        if not isinstance(range_rows, Sequence) or isinstance(range_rows, (str, bytes)) or not range_rows:
            raise TurnRiverChanceError(f"seat {seat} range must be a nonempty sequence")
        rows: list[Any] = []
        seen: set[tuple[str, ...]] = set()
        for index, row in enumerate(range_rows):
            if not isinstance(row, Mapping):
                raise TurnRiverChanceError(f"seat {seat} row {index} must be a mapping")
            combo = _cards(row.get("cards"), f"seat {seat} combo {index}", 4)
            if combo in seen:
                raise TurnRiverChanceError(f"seat {seat} has a duplicate ordered combo")
            seen.add(combo)
            weight = row.get("weight")
            if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight) or weight < 0:
                raise TurnRiverChanceError(f"seat {seat} combo weight must be finite and nonnegative")
            rows.append((combo, float(weight)))
        parsed.append(rows)

    pair_rows: list[dict[str, Any]] = []
    aggregate: dict[str, float] = {card: 0.0 for card in DECK}
    total_joint_mass = 0.0
    for row0, row1 in itertools.product(parsed[0], parsed[1]):
        hand0, weight0 = row0
        hand1, weight1 = row1
        removed = set(board_cards) | set(hand0) | set(hand1)
        if len(removed) != 12:
            continue
        joint_mass = weight0 * weight1
        if joint_mass == 0:
            continue
        legal = [card for card in DECK if card not in removed]
        if len(legal) != 40:
            raise TurnRiverChanceError("a compatible PLO4 pair must have exactly 40 legal river cards")
        total_joint_mass += joint_mass
        per_river = joint_mass / len(legal)
        for card in legal:
            aggregate[card] += per_river
        pair_rows.append({
            "seat0_cards": "".join(hand0),
            "seat1_cards": "".join(hand1),
            "joint_weight": joint_mass,
            "legal_river_count": len(legal),
            "conditional_probability_per_legal_river": 1.0 / len(legal),
            "legal_rivers": legal,
        })
    if total_joint_mass <= 0 or not math.isfinite(total_joint_mass):
        raise TurnRiverChanceError("ranges have no positive compatible joint mass")
    marginal = {card: mass / total_joint_mass for card, mass in aggregate.items() if mass > 0}
    return {
        "schema": "pe-plo4-turn-river-chance/v1",
        "evidence_scope": "weighted_joint_range_and_conditional_uniform_river_only",
        "turn_board": "".join(board_cards),
        "compatible_pair_count": len(pair_rows),
        "joint_weighted_mass": total_joint_mass,
        "pair_rows": pair_rows,
        "marginal_river_probability": marginal,
        "marginal_probability_sum": math.fsum(marginal.values()),
        "limitations": [
            "No betting tree or native turn strategy is included.",
            "No policy action reach, river continuation, or terminal payoff is evaluated.",
            "Marginal river probabilities are range-weighted; pair-conditional river probabilities are uniform.",
        ],
    }
