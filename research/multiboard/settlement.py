"""Bounded shared-deck dealing and high-only multi-board pot settlement.

This reference accepts independently determined winner sets per pot and board.
It does not evaluate poker hands or implement a betting tree.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import re
from pathlib import Path
from typing import Any, Iterator


class ModelError(ValueError):
    pass


def integer(value: Any, label: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ModelError(f"{label} must be an integer in [{minimum}, {maximum}]")
    return value


def joint_boards(deck: list[str], private: list[list[str]], dead: list[str],
                 boards: list[list[str]], draw_counts: list[int], *,
                 max_deals: int = 100000, schedule: list[int] | None = None
                 ) -> Iterator[tuple[tuple[str, ...], ...]]:
    """Enumerate ordered board draws without replacement, including folded cards.

    `private` includes every dealt seat, even folded seats. Boards contain
    already public cards in reveal order. Draw slots default to board order.
    An explicit schedule names the board for each successive draw.
    """
    if not isinstance(deck, list) or not deck or not isinstance(private, list) or not isinstance(dead, list):
        raise ModelError("invalid deck, private cards or dead cards")
    if not isinstance(boards, list) or not 2 <= len(boards) <= 4 or not isinstance(draw_counts, list) or len(draw_counts) != len(boards):
        raise ModelError("two to four boards and matching draw counts are required")
    if any(not isinstance(cards, list) for cards in private + boards):
        raise ModelError("private and board entries must be card lists")
    if any(not isinstance(card, str) or not re.fullmatch(r"[2-9TJQKA][cdhs]", card) for card in deck):
        raise ModelError("invalid deck card")
    if len(set(deck)) != len(deck):
        raise ModelError("duplicate deck card")
    used = [card for cards in private + [dead] + boards for card in cards]
    if any(not isinstance(card, str) or card not in deck for card in used) or len(set(used)) != len(used):
        raise ModelError("duplicate or out-of-deck exposed/private/dead card")
    counts = [integer(n, "draw count", 0, 5) for n in draw_counts]
    if any(len(board) + n > 5 for board, n in zip(boards, counts)):
        raise ModelError("a board cannot exceed five cards")
    integer(max_deals, "max_deals", 1, 1000000)
    remaining = [card for card in deck if card not in used]
    needed = sum(counts)
    slots = [b for b, count in enumerate(counts) for _ in range(count)]
    if schedule is None:
        schedule = slots
    elif (not isinstance(schedule, (list, tuple)) or len(schedule) != needed or
          any(type(b) is not int or not 0 <= b < len(boards) for b in schedule) or
          any(schedule.count(b) != counts[b] for b in range(len(boards)))):
        raise ModelError("schedule must name each board exactly once per draw slot")
    if needed > len(remaining):
        raise ModelError("insufficient shared deck")
    count = math.perm(len(remaining), needed)
    if count > max_deals:
        raise ModelError(f"joint deal count {count} exceeds budget {max_deals}")
    for draw in itertools.permutations(remaining, needed):
        result = [list(board) for board in boards]
        for board, card in zip(schedule, draw):
            result[board].append(card)
        yield tuple(tuple(board) for board in result)


def allocate_boards(amount: int, weights: list[int]) -> list[int]:
    """Allocate integer chips proportionally, breaking remainder ties by board order."""
    integer(amount, "amount", 0, 8 * 10**15)
    if not isinstance(weights, (list, tuple)) or not 2 <= len(weights) <= 4:
        raise ModelError("two to four board weights required")
    weights = [integer(w, "board weight", 0, 10**15) for w in weights]
    total = sum(weights)
    if not total:
        raise ModelError("positive total board weight required")
    shares = [amount * w // total for w in weights]
    order = sorted(range(len(weights)), key=lambda b: (-(amount * weights[b] % total), b))
    for board in order[:amount - sum(shares)]:
        shares[board] += 1
    return shares


def _board_shares(pot, board_count):
    weights = pot.get("board_weights", [1] * board_count)
    if not isinstance(weights, (list, tuple)) or len(weights) != board_count:
        raise ModelError("one weight per board required")
    return allocate_boards(pot["amount"], weights)


def settle_pots(player_count: int, button: int, board_count: int,
                pots: list[dict[str, Any]]) -> list[int]:
    """Split integer chips across boards, then tied winners clockwise from button.

    Board weights default to equal shares. Each pot may supply board_weights.
    Remainder ties go to lower board indexes. Each pot supplies its eligible
    seats and one nonempty winner set per board. A sole eligible seat receives
    its uncontested pot. The caller constructs side pots from contributions.
    """
    integer(player_count, "player_count", 2, 8)
    integer(button, "button", 0, player_count - 1)
    integer(board_count, "board_count", 2, 4)
    if not isinstance(pots, list) or not pots:
        raise ModelError("at least one pot is required")
    awards = [0] * player_count
    for pot in pots:
        if (not isinstance(pot, dict) or
                set(pot) - {"board_weights"} != {"amount", "eligible", "winners"}):
            raise ModelError("invalid pot fields")
        amount = integer(pot["amount"], "amount", 1, 8 * 10**15)
        eligible, winners = pot["eligible"], pot["winners"]
        if not isinstance(eligible, list) or not eligible or not isinstance(winners, list) or len(winners) != board_count:
            raise ModelError("invalid eligibility or board allocations")
        eligible = [integer(p, "eligible seat", 0, player_count - 1) for p in eligible]
        if len(set(eligible)) != len(eligible):
            raise ModelError("duplicate eligible seat")
        shares = _board_shares(pot, board_count)
        for board, winning in enumerate(winners):
            if not isinstance(winning, list) or not winning:
                raise ModelError("each board requires winners")
            winning = [integer(p, "winner", 0, player_count - 1) for p in winning]
            if len(set(winning)) != len(winning) or not set(winning).issubset(eligible):
                raise ModelError("duplicate or ineligible winner")
            board_share = shares[board]
            each, odd = divmod(board_share, len(winning))
            clockwise = sorted(winning, key=lambda p: (p - button - 1) % player_count)
            for index, player in enumerate(clockwise):
                awards[player] += each + (index < odd)
    return awards


def settle_hilo_pots(player_count: int, button: int, board_count: int,
                     pots: list[dict[str, Any]]) -> list[int]:
    """Split each board share high/low, giving the odd chip to high.

    An empty low winner set means that no qualifying low exists. Tied shares
    follow the same clockwise odd-chip rule as high-only settlement.
    """
    if not isinstance(pots, list) or not pots or any(
            not isinstance(p, dict) or set(p) - {"board_weights"} != {"amount", "eligible", "winners", "low_winners"}
            for p in pots):
        raise ModelError("invalid high/low pot fields")
    # Validate high winners and all shared pot fields through the high-only port.
    settle_pots(player_count, button, board_count,
                [{k: v for k, v in p.items() if k != "low_winners"} for p in pots])
    awards = [0] * player_count
    for pot in pots:
        lows = pot["low_winners"]
        shares = _board_shares(pot, board_count)
        if not isinstance(lows, list) or len(lows) != board_count:
            raise ModelError("invalid low board allocations")
        for board, low in enumerate(lows):
            if not isinstance(low, list):
                raise ModelError("invalid low winners")
            low = [integer(p, "low winner", 0, player_count - 1) for p in low]
            if len(set(low)) != len(low) or not set(low).issubset(pot["eligible"]):
                raise ModelError("duplicate or ineligible low winner")
            share = shares[board]
            high_share = (share + 1) // 2 if low else share
            for amount, winners in ((high_share, pot["winners"][board]), (share - high_share, low)):
                if not winners:
                    continue
                each, odd = divmod(amount, len(winners))
                clockwise = sorted(winners, key=lambda p: (p - button - 1) % player_count)
                for index, player in enumerate(clockwise):
                    awards[player] += each + (index < odd)
    return awards


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--max-deals", type=int, default=100000)
    args = parser.parse_args()
    try:
        fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
        if fixture.get("schema") != "pe-multiboard-reference/v1":
            raise ModelError("unsupported fixture schema")
        count = sum(1 for _ in joint_boards(fixture["deck"], fixture["private"], fixture["dead"],
                                            fixture["boards"], fixture["draw_counts"], max_deals=args.max_deals,
                                            schedule=fixture.get("schedule")))
        awards = settle_pots(fixture["player_count"], fixture["button"], len(fixture["boards"]), fixture["pots"])
        print(json.dumps({"schema": "pe-multiboard-reference-result/v1", "joint_deals": count,
                          "awards": awards, "pot_total": sum(awards)}, sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, f"multiboard reference: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
