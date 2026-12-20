#!/usr/bin/env python3
"""Build a bounded card-and-range NLHE river campaign for (#531).

The compact source manifest declares a real five-card board, weighted two-card
ranges, a pot, a bet size and frozen opponent responses. This module expands
every compatible legal deal into exact rational chance probabilities, evaluates
the seven-card Hold'em showdowns independently, and writes a
``pe-strategic-constraint-campaign/v1`` fixture for
``constrained_equilibrium.py``.

The produced tree is deliberately bounded. Hero acts first on the river and
can check (opponent checks back for showdown) or bet half the pot. Villain
folds or calls the bet. Only the optimizer's aggregate bet-frequency constraint
is modeled; no production solver tree is inferred.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from typing import Any

try:  # package import
    from .analysis_contract import canonicalize_action_descriptor
    from .constrained_equilibrium import (
        CONSTRAINT_SCHEMA,
        ID_RE,
        SCHEMA,
        TOLERANCE,
        CampaignError,
        exact_keys,
        fail,
    )
except ImportError:  # direct script execution
    from analysis_contract import canonicalize_action_descriptor  # type: ignore
    from constrained_equilibrium import (  # type: ignore
        CONSTRAINT_SCHEMA,
        ID_RE,
        SCHEMA,
        TOLERANCE,
        CampaignError,
        exact_keys,
        fail,
    )

SOURCE_SCHEMA = "pe-strategic-constraint-nlhe-river-example/v1"
RANKS = "23456789TJQKA"
SUITS = "cdhs"


def _number(value: Any, label: str, *, positive: bool = False,
            minimum: Fraction | None = None) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(f"{label} must be a finite number")
    if not math.isfinite(float(value)):
        fail(f"{label} must be a finite number")
    result = Fraction(str(value))
    if minimum is not None and result < minimum:
        fail(f"{label} is below its supported minimum")
    if positive and result <= 0:
        fail(f"{label} must be positive")
    return result


def _parse_card(value: Any, label: str) -> str:
    if (not isinstance(value, str) or len(value) != 2 or
            value[0] not in RANKS or value[1] not in SUITS):
        fail(f"{label} must use two-character rank/suit notation")
    return value


def _card_index(card: str) -> int:
    return RANKS.index(card[0]) + 13 * SUITS.index(card[1])


def _five_card_rank(cards: tuple[str, ...]) -> tuple[int, ...]:
    ranks = sorted((RANKS.index(card[0]) + 2 for card in cards), reverse=True)
    suits = {card[1] for card in cards}
    counts: dict[int, int] = {}
    for rank in ranks:
        counts[rank] = counts.get(rank, 0) + 1
    groups = sorted(((count, rank) for rank, count in counts.items()), reverse=True)
    unique = sorted(counts, reverse=True)
    straight_high = 0
    if len(unique) == 5:
        sequence = unique + ([1] if unique[0] == 14 else [])
        for index in range(len(sequence) - 4):
            window = sequence[index:index + 5]
            if window[0] - window[-1] == 4:
                straight_high = window[0]
                break
    flush = len(suits) == 1
    if flush and straight_high:
        return (8, straight_high)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if groups[0][0] == 3 and groups[1][0] == 2:
        return (6, groups[0][1], groups[1][1])
    if flush:
        return (5, *ranks)
    if straight_high:
        return (4, straight_high)
    if groups[0][0] == 3:
        return (3, groups[0][1],
                *sorted((rank for rank in ranks if rank != groups[0][1]), reverse=True))
    if groups[0][0] == 2 and groups[1][0] == 2:
        pairs = sorted((groups[0][1], groups[1][1]), reverse=True)
        kicker = next(rank for rank in ranks if rank not in pairs)
        return (2, *pairs, kicker)
    if groups[0][0] == 2:
        pair = groups[0][1]
        return (1, pair,
                *sorted((rank for rank in ranks if rank != pair), reverse=True))
    return (0, *ranks)


def seven_card_rank(hole: tuple[str, ...], board: tuple[str, ...]) -> tuple[int, ...]:
    """Return the exact best five-of-seven Hold'em rank for real cards."""
    cards = tuple(hole) + tuple(board)
    if len(cards) != 7 or len(set(cards)) != 7:
        fail("a Hold'em showdown requires seven distinct cards")
    return max(_five_card_rank(five) for five in itertools.combinations(cards, 5))


def _decimal_text(value: Fraction) -> str:
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    numerator = abs(value.numerator)
    denominator = value.denominator
    twos = 0
    fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        fail(f"value {value} has no finite decimal representation")
    digits = max(twos, fives)
    scaled = numerator * (10 ** digits) // value.denominator
    text = str(scaled).rjust(digits + 1, "0")
    if digits:
        whole, fraction = text[:-digits], text[-digits:]
        fraction = fraction.rstrip("0")
        text = whole if not fraction else whole + "." + fraction
    return sign + text


def _json_number(value: Fraction, label: str) -> int | float:
    text = _decimal_text(value)
    number: int | float = float(text) if "." in text else int(text)
    if Fraction(str(number)) != value:
        fail(f"{label} cannot be represented exactly as a JSON number")
    return number


def _parse_range(raw: Any, board: tuple[str, ...], label: str) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        fail(f"{label} must be a non-empty list of weighted hands")
    parsed: list[dict[str, Any]] = []
    seen: set[frozenset[str]] = set()
    board_set = set(board)
    for index, entry in enumerate(raw):
        hand_label = f"{label}[{index}]"
        exact_keys(entry, {"cards", "weight"}, {"cards", "weight"}, hand_label)
        cards = entry["cards"]
        if not isinstance(cards, list) or len(cards) != 2:
            fail(f"{hand_label}.cards must contain two cards")
        parsed_cards = tuple(_parse_card(card, f"{hand_label}.cards") for card in cards)
        if len(set(parsed_cards)) != 2:
            fail(f"{hand_label}.cards must contain distinct cards")
        if board_set.intersection(parsed_cards):
            fail(f"{hand_label}.cards must not use a board card")
        unordered = frozenset(parsed_cards)
        if unordered in seen:
            fail(f"{label} contains a duplicate hand")
        seen.add(unordered)
        hand_id = "".join(parsed_cards)
        if not ID_RE.fullmatch(hand_id):
            fail(f"{hand_label} cannot form a valid hand ID")
        weight = _number(entry["weight"], f"{hand_label}.weight", positive=True)
        parsed.append({
            "cards": parsed_cards,
            "weight": weight,
            "hand_id": hand_id,
        })
    return parsed


def _parse_source(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        fail("source manifest must be an object")
    required = {
        "schema", "example_id", "variant", "board", "players", "optimizer",
        "pot", "bet", "utility_unit", "ranges",
        "frozen_opponent_policy_vs_bet", "constraint",
    }
    allowed = required | {"provenance"}
    exact_keys(raw, required, allowed, "source manifest")
    if raw["schema"] != SOURCE_SCHEMA:
        fail(f"source schema must be {SOURCE_SCHEMA}")
    example_id = raw["example_id"]
    if not isinstance(example_id, str) or not ID_RE.fullmatch(example_id):
        fail("example_id must be a valid ID")
    if raw["variant"] != "holdem":
        fail("this example supports holdem only")
    players = raw["players"]
    if (not isinstance(players, list) or len(players) != 2 or
            any(not isinstance(player, str) or not ID_RE.fullmatch(player)
                for player in players) or len(set(players)) != 2):
        fail("players must contain two distinct player IDs")
    optimizer = raw["optimizer"]
    if optimizer not in players:
        fail("optimizer must be one of the declared players")
    opponent = next(player for player in players if player != optimizer)
    if raw["utility_unit"] != "chips":
        fail("this example requires utility_unit chips")
    board_raw = raw["board"]
    if not isinstance(board_raw, list) or len(board_raw) != 5:
        fail("board must contain five real river cards")
    board = tuple(_parse_card(card, "board") for card in board_raw)
    if len(set(board)) != 5:
        fail("board must not contain duplicate cards")
    pot = _number(raw["pot"], "pot", positive=True)
    bet = _number(raw["bet"], "bet", positive=True)
    bet_ratio = bet / pot
    bet_action = canonicalize_action_descriptor(f"bet:{_decimal_text(bet_ratio)}pot")
    hero_actions = {"check", bet_action}

    raw_ranges = raw["ranges"]
    if not isinstance(raw_ranges, dict) or set(raw_ranges) != set(players):
        fail("ranges must declare exactly the two players")
    ranges = {
        player: _parse_range(raw_ranges[player], board, f"ranges.{player}")
        for player in players
    }

    opponent_hand_ids = {hand["hand_id"] for hand in ranges[opponent]}
    raw_policy = raw["frozen_opponent_policy_vs_bet"]
    if not isinstance(raw_policy, dict) or set(raw_policy) != opponent_hand_ids:
        fail("frozen_opponent_policy_vs_bet must declare every opponent hand")
    opponent_policy: dict[str, dict[str, Fraction]] = {}
    for hand_id in sorted(opponent_hand_ids):
        distribution = raw_policy[hand_id]
        if not isinstance(distribution, dict) or set(distribution) != {"fold", "call"}:
            fail(f"frozen opponent policy for {hand_id} must declare fold and call")
        fold = _number(distribution["fold"], f"policy.{hand_id}.fold",
                       minimum=Fraction(0))
        call = _number(distribution["call"], f"policy.{hand_id}.call",
                       minimum=Fraction(0))
        if fold > 1 or call > 1:
            fail(f"frozen opponent policy for {hand_id} must be a probability distribution")
        total = fold + call
        if total <= 0 or abs(total - 1) > TOLERANCE:
            fail(f"frozen opponent policy for {hand_id} must be normalized")
        opponent_policy[hand_id] = {
            "fold": fold / total,
            "call": call / total,
        }

    constraint = deepcopy(raw["constraint"])
    if not isinstance(constraint, dict) or constraint.get("schema") != CONSTRAINT_SCHEMA:
        fail(f"constraint schema must be {CONSTRAINT_SCHEMA}")
    if constraint.get("actor") != optimizer:
        fail("constraint actor must be the optimizer")
    event = constraint.get("event")
    if isinstance(event, dict) and event.get("kind") == "action_taken":
        actions = event.get("actions")
        if not isinstance(actions, list) or any(action not in hero_actions for action in actions):
            fail("constraint action_taken must reference declared hero actions")
    if "provenance" in raw:
        provenance = raw["provenance"]
        if (not isinstance(provenance, str) or not provenance or
                len(provenance.encode("utf-8")) > 512):
            fail("provenance must be a bounded non-empty string")

    deals: list[dict[str, Any]] = []
    for hero_hand in ranges[optimizer]:
        for villain_hand in ranges[opponent]:
            if set(hero_hand["cards"]).intersection(villain_hand["cards"]):
                continue
            deals.append({
                "hero_hand": hero_hand,
                "villain_hand": villain_hand,
                "weight": hero_hand["weight"] * villain_hand["weight"],
            })
    if not deals:
        fail("ranges have no compatible legal hand pair")
    for player in players:
        used = {
            deal["hero_hand" if player == optimizer else "villain_hand"]["hand_id"]
            for deal in deals
        }
        unused = sorted(hand["hand_id"] for hand in ranges[player]
                        if hand["hand_id"] not in used)
        if unused:
            fail(f"ranges.{player} contains hands with no legal deal: {unused}")
    total_weight = sum((deal["weight"] for deal in deals), Fraction(0))
    for deal in deals:
        probability = deal["weight"] / total_weight
        deal["probability"] = probability
        deal["probability_json"] = _json_number(
            probability, "normalized deal probability"
        )
        deal["hero_rank"] = seven_card_rank(
            deal["hero_hand"]["cards"], board
        )
        deal["villain_rank"] = seven_card_rank(
            deal["villain_hand"]["cards"], board
        )
        deal["result"] = ((deal["hero_rank"] > deal["villain_rank"]) -
                          (deal["hero_rank"] < deal["villain_rank"]))

    return {
        "example_id": example_id,
        "board": board,
        "players": list(players),
        "optimizer": optimizer,
        "opponent": opponent,
        "pot": pot,
        "bet": bet,
        "bet_action": bet_action,
        "ranges": ranges,
        "opponent_policy": opponent_policy,
        "constraint": constraint,
        "deals": deals,
        "utility_unit": raw["utility_unit"],
    }


def _terminal_payoffs(hero_payoff: Fraction, players: list[str],
                      optimizer: str, opponent: str) -> dict[str, int | float]:
    payoffs = {
        optimizer: _json_number(hero_payoff, "terminal hero payoff"),
        opponent: _json_number(-hero_payoff, "terminal opponent payoff"),
    }
    if set(payoffs) != set(players):
        fail("terminal payoffs must cover every declared player")
    return payoffs


def build_campaign_from_source(raw: Any) -> dict[str, Any]:
    """Expand one compact card/range source manifest into a campaign."""
    source = _parse_source(raw)
    optimizer = source["optimizer"]
    opponent = source["opponent"]
    players = source["players"]
    board = source["board"]
    pot = source["pot"]
    bet = source["bet"]
    bet_action = source["bet_action"]
    stake = pot / 2
    nodes: dict[str, Any] = {}
    outcomes: list[dict[str, Any]] = []
    opponent_policy: dict[str, dict[str, int | float]] = {}

    for deal in source["deals"]:
        hero_id = deal["hero_hand"]["hand_id"]
        villain_id = deal["villain_hand"]["hand_id"]
        deal_id = f"{hero_id}_vs_{villain_id}"
        result = deal["result"]
        hero_node = f"hero_{deal_id}_river"
        villain_node = f"villain_{deal_id}_vs_bet"
        check_terminal = f"terminal_{deal_id}_check_showdown"
        fold_terminal = f"terminal_{deal_id}_bet_fold"
        call_terminal = f"terminal_{deal_id}_bet_call"
        for node_id in (hero_node, villain_node, check_terminal,
                        fold_terminal, call_terminal):
            if node_id in nodes:
                fail(f"duplicate generated node ID {node_id}")
            if not ID_RE.fullmatch(node_id):
                fail(f"generated node ID {node_id} is invalid")

        nodes[check_terminal] = {
            "kind": "terminal",
            "payoffs": _terminal_payoffs(result * stake, players,
                                         optimizer, opponent),
        }
        nodes[fold_terminal] = {
            "kind": "terminal",
            "payoffs": _terminal_payoffs(stake, players, optimizer, opponent),
        }
        nodes[call_terminal] = {
            "kind": "terminal",
            "payoffs": _terminal_payoffs(result * (stake + bet), players,
                                         optimizer, opponent),
        }
        nodes[villain_node] = {
            "kind": "decision",
            "player": opponent,
            "infoset": f"villain_{villain_id}_vs_bet",
            "actions": [
                {"id": "fold", "voluntary_investment": False,
                 "child": fold_terminal},
                {"id": "call", "voluntary_investment": True,
                 "child": call_terminal},
            ],
        }
        nodes[hero_node] = {
            "kind": "decision",
            "player": optimizer,
            "infoset": f"hero_{hero_id}_river",
            "actions": [
                {"id": "check", "voluntary_investment": False,
                 "child": check_terminal},
                {"id": bet_action, "voluntary_investment": True,
                 "child": villain_node},
            ],
        }
        outcomes.append({
            "id": f"deal_{deal_id}",
            "probability": deal["probability_json"],
            "child": hero_node,
        })

    for hand_id, distribution in sorted(source["opponent_policy"].items()):
        opponent_policy[f"villain_{hand_id}_vs_bet"] = {
            "fold": _json_number(distribution["fold"], f"policy.{hand_id}.fold"),
            "call": _json_number(distribution["call"], f"policy.{hand_id}.call"),
        }

    return {
        "schema": SCHEMA,
        "campaign_id": source["example_id"],
        "variant": "holdem",
        "optimizer": optimizer,
        "game_id": source["example_id"],
        "utility_unit": source["utility_unit"],
        "reach_provenance": "exact_finite_tree_enumeration",
        "board_cards": list(board),
        "game": {
            "players": players,
            "root": "deal",
            "nodes": {
                "deal": {"kind": "chance", "outcomes": outcomes},
                **nodes,
            },
        },
        "opponent_policy": opponent_policy,
        "locks": [],
        "constraints": [source["constraint"]],
    }


def load_source(path: Path) -> Any:
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read NLHE river source manifest: {error}")


def build_campaign_file(path: Path) -> dict[str, Any]:
    return build_campaign_from_source(load_source(path))


def render_campaign(campaign: dict[str, Any]) -> str:
    return json.dumps(campaign, indent=2, sort_keys=True,
                      ensure_ascii=False, allow_nan=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        source_path = args.source.resolve()
        campaign = build_campaign_file(source_path)
        rendered = render_campaign(campaign)
        if args.output is not None:
            output_path = args.output.resolve()
            if output_path == source_path:
                fail("campaign output must not overwrite the source manifest")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except CampaignError as error:
        print(f"NLHE river example: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
