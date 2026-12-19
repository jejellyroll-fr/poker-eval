#!/usr/bin/env python3
"""Independent exact PLO4 closing flop call EV oracle (issue 659).

Standalone standard-library implementation using rational arithmetic. It does
not link or import the poker-eval library. It reads the versioned fixture and
enumerates every legal complete joint deal and every remaining two-card board,
ranking exactly two hole cards plus three board cards and splitting tied pots.

Run:
    python3 research/plo4_flop_call_ev/oracle.py \
        --fixture tests/fixtures/plo4_flop_call_ev_v1.json
"""

from __future__ import annotations

import argparse
import json
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path

RANKS = "23456789TJQKA"
SUITS = "cdhs"


def parse_card(text: str) -> int:
    if len(text) != 2 or text[0] not in RANKS or text[1] not in SUITS:
        raise ValueError(f"bad card: {text!r}")
    return RANKS.index(text[0]) + 13 * SUITS.index(text[1])


def parse_cards(text: str) -> tuple[int, ...]:
    compact = text.replace(" ", "").replace(",", "")
    if len(compact) % 2:
        raise ValueError(f"bad card list: {text!r}")
    return tuple(parse_card(compact[i : i + 2]) for i in range(0, len(compact), 2))


def cards_mask(cards: tuple[int, ...]) -> int:
    mask = 0
    for card in cards:
        bit = 1 << card
        if mask & bit:
            raise ValueError("duplicate card in holding")
        mask |= bit
    return mask


def five_card_rank(cards: tuple[int, ...]) -> tuple[int, ...]:
    ranks = sorted((card % 13 for card in cards), reverse=True)
    suits = {card // 13 for card in cards}  # card = rank + 13 * suit
    counts: dict[int, int] = {}
    for rank in ranks:
        counts[rank] = counts.get(rank, 0) + 1
    unique = sorted(counts, reverse=True)
    straight_high = None
    if len(unique) == 5:
        if unique[0] - unique[4] == 4:
            straight_high = unique[0]
        elif unique == [12, 3, 2, 1, 0]:
            straight_high = 3
    groups = sorted(counts.items(), key=lambda item: (item[1], item[0]), reverse=True)
    flush = len(suits) == 1
    if straight_high is not None and flush:
        return (8, straight_high)
    if groups[0][1] == 4:
        return (7, groups[0][0], groups[1][0])
    if groups[0][1] == 3 and groups[1][1] == 2:
        return (6, groups[0][0], groups[1][0])
    if flush:
        return (5, *ranks)
    if straight_high is not None:
        return (4, straight_high)
    if groups[0][1] == 3:
        return (3, groups[0][0], *(r for r in ranks if r != groups[0][0]))
    if groups[0][1] == 2 and groups[1][1] == 2:
        pairs = sorted((groups[0][0], groups[1][0]), reverse=True)
        kicker = next(r for r in ranks if r not in pairs)
        return (2, *pairs, kicker)
    if groups[0][1] == 2:
        pair = groups[0][0]
        return (1, pair, *(r for r in ranks if r != pair))
    return (0, *ranks)


def omaha_rank(hole: int, board: int) -> tuple[int, ...]:
    hole_cards = [card for card in range(52) if hole >> card & 1]
    board_cards = [card for card in range(52) if board >> card & 1]
    best = None
    for two in combinations(hole_cards, 2):
        for three in combinations(board_cards, 3):
            rank = five_card_rank(two + three)
            if best is None or rank > best:
                best = rank
    assert best is not None
    return best


def rational_string(value: Fraction) -> str:
    return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"


def scenario_parameters(scenario: dict) -> dict:
    data = scenario["input"]
    board = cards_mask(parse_cards(data["board"]))
    dead = cards_mask(parse_cards(data.get("dead", ""))) if data.get("dead") else 0
    live_count = int(data["live_seat_count"])
    has_folded = bool(data["has_folded_seat"])
    live_ranges = []
    folded_range = []
    if data.get("input_mode") != "joint_deals":
        holdings = scenario["conditional_holdings"]
        weights = scenario["weights"]
        for seat in range(live_count):
            combos = []
            for combo_index, hand in enumerate(holdings["live"][seat]):
                weight_text = weights["live"][seat][combo_index]
                combos.append((cards_mask(parse_cards(hand)), Fraction(weight_text)))
            live_ranges.append(combos)
        if has_folded:
            for index, hand in enumerate(holdings.get("folded", [])):
                folded_range.append(
                    (cards_mask(parse_cards(hand)), Fraction(weights["folded"][index]))
                )
    return {
        "board": board,
        "dead": dead,
        "live_count": live_count,
        "has_folded": has_folded,
        "live_ranges": live_ranges,
        "folded_range": folded_range,
        "input": data,
        "rake": scenario["rake"],
        "joint_deals": scenario.get("joint_deals", []),
    }


def legal_joint_deals(params: dict) -> list[tuple[tuple[int, ...], int, Fraction]]:
    """Return (live masks, folded mask, joint weight) over the legal support."""
    board = params["board"] | params["dead"]
    live_count = params["live_count"]
    has_folded = params["has_folded"]

    if params["input"].get("input_mode") == "joint_deals":
        deals = []
        for joint in params["joint_deals"]:
            live = tuple(cards_mask(parse_cards(hand)) for hand in joint["live"])
            folded = cards_mask(parse_cards(joint["folded"])) if has_folded else 0
            weight = Fraction(joint["weight"])
            if len(live) != live_count:
                raise ValueError("joint deal wrong live seat count")
            used = board
            for hand in live + ((folded,) if has_folded else ()):
                if used & hand:
                    raise ValueError("joint deal has a conflicting card")
                used |= hand
            if weight > 0:
                deals.append((live, folded, weight))
        return deals

    ranges = list(params["live_ranges"])
    if has_folded:
        ranges.append(params["folded_range"])
    deals = []
    for choice in product(*ranges):
        masks = tuple(item[0] for item in choice)
        weights = [item[1] for item in choice]
        if any(weight <= 0 for weight in weights):
            continue
        used = board
        legal = True
        for mask in masks:
            if used & mask:
                legal = False
                break
            used |= mask
        if not legal:
            continue
        weight = Fraction(1)
        for item in weights:
            weight *= item
        deals.append((masks[:live_count], masks[live_count] if has_folded else 0, weight))
    return deals


def evaluate_scenario(scenario: dict) -> dict:
    params = scenario_parameters(scenario)
    input_data = params["input"]
    deals = legal_joint_deals(params)
    mass = sum((deal[2] for deal in deals), Fraction(0))
    if not deals or mass <= 0:
        raise ValueError("zero compatible mass")
    board = params["board"]
    dead = params["dead"]
    live_count = params["live_count"]
    has_folded = params["has_folded"]

    normalised_counts = [Fraction(0)] * 8
    per_deal = []
    boards_per_deal = None
    for live, folded, weight in deals:
        used = board | dead | folded
        for hand in live:
            used |= hand
        remaining = [card for card in range(52) if not (used >> card & 1)]
        board_count = len(list(combinations(remaining, 2)))
        if boards_per_deal is None:
            boards_per_deal = board_count
        elif board_count != boards_per_deal:
            raise ValueError("inconsistent board count")
        outcome = [0] * 8
        for two in combinations(remaining, 2):
            full_board = board | (1 << two[0]) | (1 << two[1])
            ranks = [omaha_rank(hand, full_board) for hand in live]
            best = max(ranks)
            winners = sum(1 << seat for seat, rank in enumerate(ranks) if rank == best)
            outcome[winners] += 1
        for mask in range(1, 8):
            normalised_counts[mask] += weight / mass * outcome[mask]
        per_deal.append(
            {
                "live_cards": [mask_to_cards(hand) for hand in live],
                "folded_cards": mask_to_cards(folded) if has_folded else [],
                "weight": rational_string(weight),
                "boards": board_count,
                "outcome_counts": outcome,
            }
        )

    if boards_per_deal is None:
        raise ValueError("no boards")
    seat_equity = [Fraction(0)] * live_count
    for mask in range(1, 8):
        winners = [seat for seat in range(live_count) if mask >> seat & 1]
        if not winners:
            continue
        share = normalised_counts[mask] / boards_per_deal
        for seat in winners:
            seat_equity[seat] += share / len(winners)

    actor = int(input_data["actor"])
    big_blind = Fraction(input_data["big_blind"])
    pot = Fraction(input_data["pot"])
    contributions = [Fraction(value) for value in input_data["contributions"]]
    max_live = max(contributions[seat] for seat in range(live_count))
    call_price = max_live - contributions[actor]
    if call_price <= 0:
        raise ValueError("call price must be positive")
    gross = pot + call_price
    rake_fraction = Fraction(params["rake"]["fraction"])
    rake_cap = Fraction(params["rake"]["cap"])
    rake = rake_fraction * gross
    if rake_cap > 0 and rake > rake_cap:
        rake = rake_cap
    net = gross - rake
    actor_equity = seat_equity[actor]
    ev_chips = net * actor_equity - call_price
    ev_bb = ev_chips / big_blind
    return {
        "compatible_mass": rational_string(mass),
        "legal_joint_deals": len(deals),
        "boards_per_deal": boards_per_deal,
        "boards_enumerated": boards_per_deal * len(deals),
        "per_deal": per_deal,
        "seat_equity": [rational_string(value) for value in seat_equity],
        "actor_equity": rational_string(actor_equity),
        "call_price": rational_string(call_price),
        "gross_pot_after_call": rational_string(gross),
        "rake_applied": rational_string(rake),
        "net_pot_after_call": rational_string(net),
        "break_even_equity": rational_string(call_price / net),
        "call_ev_chips": rational_string(ev_chips),
        "call_ev_bb": rational_string(ev_bb),
    }


def mask_to_cards(mask: int) -> list[str]:
    result = []
    for card in range(52):
        if mask >> card & 1:
            result.append(RANKS[card % 13] + SUITS[card // 13])
    return result


def run_fixture(fixture: dict) -> dict:
    results = {}
    for scenario in fixture["scenarios"]:
        if scenario.get("expected", {}).get("status", "ok") != "ok":
            continue
        results[scenario["id"]] = evaluate_scenario(scenario)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    print(json.dumps(run_fixture(fixture), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
