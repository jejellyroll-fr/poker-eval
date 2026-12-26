"""Exact bounded PLO4 turn-to-river chance transitions for weighted ranges.

This module computes only deal compatibility and conditional chance mass. It
does not create betting policies, carry action reach, or evaluate payoffs.
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any

_CARD = re.compile(r"^[2-9TJQKA][cdhs]$")
RANKS = "23456789TJQKA"
SUITS = "cdhs"
DECK = tuple(rank + suit for rank in RANKS for suit in SUITS)
MAX_CARTESIAN_PAIR_ROWS = 4096


class TurnRiverChanceError(ValueError):
    """Invalid turn board or weighted PLO4 private range input."""


def _cards(value: Any, label: str, expected: int) -> tuple[str, ...]:
    if not isinstance(value, str) or len(value) != expected * 2:
        raise TurnRiverChanceError(f"{label} must encode exactly {expected} cards")
    cards = tuple(value[offset:offset + 2] for offset in range(0, len(value), 2))
    if any(not _CARD.fullmatch(card) for card in cards) or len(set(cards)) != expected:
        raise TurnRiverChanceError(f"{label} contains malformed or duplicate cards")
    return cards


def _weight(value: Any, label: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TurnRiverChanceError(f"{label} must be finite and nonnegative")
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise TurnRiverChanceError(f"{label} must be finite and nonnegative") from None
    if not parsed.is_finite() or parsed < 0:
        raise TurnRiverChanceError(f"{label} must be finite and nonnegative")
    return parsed


def _decimal_output(value: Decimal) -> float | str:
    """Use JSON numbers where representable and decimal strings otherwise."""
    converted = float(value)
    if converted != 0.0 and converted != float("inf") and converted != float("-inf"):
        return converted
    if value == 0:
        return 0.0
    return format(value, "f")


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
    if any(not isinstance(rows, Sequence) or isinstance(rows, (str, bytes))
           for rows in ranges):
        raise TurnRiverChanceError("both seat ranges must be ordered sequences")
    if any(not rows for rows in ranges):
        raise TurnRiverChanceError("both seat ranges must be nonempty")
    if len(ranges[0]) * len(ranges[1]) > MAX_CARTESIAN_PAIR_ROWS:
        raise TurnRiverChanceError(
            f"Cartesian range product exceeds pair limit {MAX_CARTESIAN_PAIR_ROWS}"
        )

    parsed: list[list[tuple[tuple[str, ...], Decimal]]] = []
    for seat, range_rows in enumerate(ranges):
        rows: list[tuple[tuple[str, ...], Decimal]] = []
        seen: set[tuple[str, ...]] = set()
        for index, row in enumerate(range_rows):
            if not isinstance(row, Mapping):
                raise TurnRiverChanceError(f"seat {seat} row {index} must be a mapping")
            combo = _cards(row.get("cards"), f"seat {seat} combo {index}", 4)
            identity = tuple(sorted(combo))
            if identity in seen:
                raise TurnRiverChanceError(f"seat {seat} has a duplicate physical combo")
            seen.add(identity)
            rows.append((combo, _weight(row.get("weight"), f"seat {seat} combo weight")))
        parsed.append(rows)

    pair_rows: list[dict[str, Any]] = []
    aggregate: dict[str, Decimal] = {card: Decimal(0) for card in DECK}
    total_joint_mass = Decimal(0)
    with localcontext() as decimal_context:
        decimal_context.prec = 50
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
                "joint_weight": _decimal_output(joint_mass),
                "legal_river_count": len(legal),
                "conditional_probability_per_legal_river": 1.0 / len(legal),
                "legal_rivers": legal,
            })
    if total_joint_mass <= 0:
        raise TurnRiverChanceError("ranges have no positive compatible joint mass")
    marginal = {card: float(mass / total_joint_mass)
                for card, mass in aggregate.items() if mass > 0}
    return {
        "schema": "pe-plo4-turn-river-chance/v1",
        "evidence_scope": "weighted_joint_range_and_conditional_uniform_river_only",
        "turn_board": "".join(board_cards),
        "compatible_pair_count": len(pair_rows),
        "joint_weighted_mass": _decimal_output(total_joint_mass),
        "pair_rows": pair_rows,
        "marginal_river_probability": marginal,
        "marginal_probability_sum": math.fsum(marginal.values()),
        "limitations": [
            "No betting tree or native turn strategy is included.",
            "No policy action reach, river continuation, or terminal payoff is evaluated.",
            "Marginal river probabilities are range-weighted; pair-conditional river probabilities are uniform.",
        ],
    }
