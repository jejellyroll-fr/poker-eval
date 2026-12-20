#!/usr/bin/env python3
"""Exact reach-weighted strategic constraint research adapter (#531).

This offline adapter evaluates a bounded finite extensive-form game with one
optimized actor and a frozen opponent model. It supports per-hand aggregate
event-probability constraints weighted by exact decision reach, fixed infoset
locks, and an exact rational sequence-form LP oracle. It does not change the
production solver, infer hand-level strategies from aggregate frequencies, or
claim a two-player Nash equilibrium.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

SCHEMA = "pe-strategic-constraint-campaign/v1"
CONSTRAINT_SCHEMA = "pe-strategic-constraint/v1"
REPORT_SCHEMA = "pe-strategic-constraint-report/v1"
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
CARD_RANKS = "23456789TJQKA"
CARD_SUITS = "cdhs"
ZERO = Fraction(0)
ONE = Fraction(1)
TOLERANCE = Fraction(1, 10**9)
HARD_LIMITS = {
    "max_nodes": 5000,
    "max_infosets": 256,
    "max_sequences": 1024,
    "max_constraints": 64,
}
DEFAULT_LIMITS = {
    "max_nodes": 2000,
    "max_infosets": 128,
    "max_sequences": 512,
    "max_constraints": 32,
}
VARIANTS = {"holdem"}
EVENT_KINDS = {"voluntary_investment", "action_taken"}
CONDITIONING_KINDS = {"decision_opportunity", "all_hands", "reached_infoset"}
SCOPES = {"one_hand"}


class CampaignError(ValueError):
    pass


class InfeasibleLP(ValueError):
    pass


class UnboundedLP(ValueError):
    pass


def fail(message: str) -> None:
    raise CampaignError(message)


def exact_keys(value: Any, required: set[str], allowed: set[str], label: str) -> None:
    if not isinstance(value, dict):
        fail(f"{label} must be an object")
    missing = required - set(value)
    extra = set(value) - allowed
    if missing or extra:
        fail(f"{label} has missing keys {sorted(missing)} or unexpected keys {sorted(extra)}")


def number_fraction(value: Any, label: str, minimum: Fraction | None = None,
                    maximum: Fraction | None = None) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(f"{label} must be a finite number")
    if not math.isfinite(float(value)):
        fail(f"{label} must be a finite number")
    result = Fraction(str(value))
    if (minimum is not None and result < minimum) or \
            (maximum is not None and result > maximum):
        fail(f"{label} is outside its supported range")
    return result


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def canonical_digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(value)).hexdigest()


def fraction_text(value: Fraction) -> str:
    return f"{value.numerator}/{value.denominator}"


def fraction_report(value: Fraction) -> dict[str, Any]:
    return {"exact": fraction_text(value), "value": float(value)}


def _pivot(tableau: list[list[Fraction]], rhs: list[Fraction],
           basis: list[int], row: int, column: int) -> None:
    pivot = tableau[row][column]
    tableau[row] = [value / pivot for value in tableau[row]]
    rhs[row] = rhs[row] / pivot
    for other in range(len(tableau)):
        if other == row:
            continue
        factor = tableau[other][column]
        if factor != ZERO:
            tableau[other] = [
                tableau[other][index] - factor * tableau[row][index]
                for index in range(len(tableau[row]))
            ]
            rhs[other] = rhs[other] - factor * rhs[row]
    basis[row] = column


def _simplex(tableau: list[list[Fraction]], rhs: list[Fraction],
             basis: list[int], costs: list[Fraction],
             blocked: set[int]) -> Fraction:
    row_count = len(tableau)
    column_count = len(costs)
    while True:
        basis_costs = [costs[column] for column in basis]
        entering: int | None = None
        for column in range(column_count):
            if column in blocked:
                continue
            reduced = costs[column] - sum(
                (basis_costs[row] * tableau[row][column] for row in range(row_count)),
                ZERO,
            )
            if reduced > ZERO:
                entering = column
                break
        if entering is None:
            return sum(
                (basis_costs[row] * rhs[row] for row in range(row_count)),
                ZERO,
            )
        leaving: int | None = None
        best_ratio: Fraction | None = None
        for row in range(row_count):
            coefficient = tableau[row][entering]
            if coefficient > ZERO:
                ratio = rhs[row] / coefficient
                if (leaving is None or ratio < best_ratio or
                        (ratio == best_ratio and basis[row] < basis[leaving])):
                    leaving = row
                    best_ratio = ratio
        if leaving is None:
            raise UnboundedLP("linear program is unbounded")
        _pivot(tableau, rhs, basis, leaving, entering)


def solve_lp_max(objective: list[Fraction],
                 upper_bounds: list[tuple[list[Fraction], Fraction]],
                 equalities: list[tuple[list[Fraction], Fraction]]) -> list[Fraction]:
    """Solve max objective*x with x >= 0 using exact rational two-phase simplex."""
    original_count = len(objective)
    coefficients: list[dict[int, Fraction]] = []
    rhs: list[Fraction] = []
    basis: list[int] = []
    artificial: set[int] = set()
    next_variable = original_count

    def new_variable() -> int:
        nonlocal next_variable
        result = next_variable
        next_variable += 1
        return result

    for bound_index, (row, limit) in enumerate(upper_bounds):
        if len(row) != original_count:
            raise ValueError(f"upper bound row {bound_index} has the wrong length")
        if limit >= ZERO:
            entry = {index: value for index, value in enumerate(row) if value != ZERO}
            slack = new_variable()
            entry[slack] = ONE
            coefficients.append(entry)
            rhs.append(limit)
            basis.append(slack)
        else:
            entry = {index: -value for index, value in enumerate(row) if value != ZERO}
            surplus = new_variable()
            entry[surplus] = -ONE
            art = new_variable()
            entry[art] = ONE
            artificial.add(art)
            coefficients.append(entry)
            rhs.append(-limit)
            basis.append(art)
    for equality_index, (row, limit) in enumerate(equalities):
        if len(row) != original_count:
            raise ValueError(f"equality row {equality_index} has the wrong length")
        if limit < ZERO:
            row = [-value for value in row]
            limit = -limit
        entry = {index: value for index, value in enumerate(row) if value != ZERO}
        art = new_variable()
        entry[art] = ONE
        artificial.add(art)
        coefficients.append(entry)
        rhs.append(limit)
        basis.append(art)

    variable_count = next_variable
    row_count = len(coefficients)
    tableau = [[ZERO for _ in range(variable_count)] for _ in range(row_count)]
    for row_index, entry in enumerate(coefficients):
        for column, value in entry.items():
            tableau[row_index][column] = value

    if artificial:
        phase_one_costs = [Fraction(-1) if column in artificial else ZERO
                           for column in range(variable_count)]
        phase_one_value = _simplex(tableau, rhs, basis, phase_one_costs, set())
        if phase_one_value != ZERO:
            raise InfeasibleLP("linear program is infeasible")
        row_index = 0
        while row_index < len(basis):
            if basis[row_index] not in artificial:
                row_index += 1
                continue
            candidate = next(
                (column for column in range(variable_count)
                 if column not in artificial and column not in basis and
                 tableau[row_index][column] != ZERO),
                None,
            )
            if candidate is None:
                del tableau[row_index]
                del rhs[row_index]
                del basis[row_index]
                continue
            _pivot(tableau, rhs, basis, row_index, candidate)
            row_index += 1

    phase_two_costs = [
        objective[column] if column < original_count else ZERO
        for column in range(variable_count)
    ]
    _simplex(tableau, rhs, basis, phase_two_costs, artificial)
    solution = [ZERO for _ in range(original_count)]
    for row_index, column in enumerate(basis):
        if column < original_count:
            solution[column] = rhs[row_index]
    return solution

def parse_distribution(value: Any, actions: list[str] | None, label: str) -> dict[str, Fraction]:
    if not isinstance(value, dict) or not value:
        fail(f"{label} must be a non-empty action distribution")
    if actions is not None and set(value) != set(actions):
        fail(f"{label} must provide exactly the declared actions")
    parsed: dict[str, Fraction] = {}
    for action, probability in value.items():
        if not isinstance(action, str) or not ID_RE.fullmatch(action):
            fail(f"{label} has an invalid action ID")
        parsed[action] = number_fraction(probability, f"{label}.{action}", ZERO, ONE)
    total = sum(parsed.values(), ZERO)
    if total <= ZERO or abs(total - ONE) > TOLERANCE:
        fail(f"{label} must be a normalized probability distribution")
    return {action: probability / total for action, probability in parsed.items()}


def parse_event(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or "kind" not in value:
        fail(f"{label} must be a predicate object")
    kind = value["kind"]
    if kind not in EVENT_KINDS:
        fail(f"{label}.kind is unsupported")
    if kind == "voluntary_investment":
        exact_keys(value, {"kind"}, {"kind"}, label)
        return {"kind": kind}
    exact_keys(value, {"kind", "actions"}, {"kind", "actions"}, label)
    actions = value["actions"]
    if (not isinstance(actions, list) or not actions or
            any(not isinstance(item, str) or not ID_RE.fullmatch(item) for item in actions) or
            len(set(actions)) != len(actions)):
        fail(f"{label}.actions must contain distinct action IDs")
    return {"kind": kind, "actions": list(actions)}


def parse_conditioning(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or "kind" not in value:
        fail(f"{label} must be a predicate object")
    kind = value["kind"]
    if kind not in CONDITIONING_KINDS:
        fail(f"{label}.kind is unsupported")
    if kind == "reached_infoset":
        exact_keys(value, {"kind", "infoset"}, {"kind", "infoset"}, label)
        infoset = value["infoset"]
        if not isinstance(infoset, str) or not ID_RE.fullmatch(infoset):
            fail(f"{label}.infoset must be an infoset ID")
        return {"kind": kind, "infoset": infoset}
    exact_keys(value, {"kind"}, {"kind"}, label)
    return {"kind": kind}


def parse_limits(value: Any) -> dict[str, int]:
    if value is None:
        return dict(DEFAULT_LIMITS)
    if not isinstance(value, dict):
        fail("limits must be an object")
    exact_keys(value, set(), set(DEFAULT_LIMITS), "limits")
    result = dict(DEFAULT_LIMITS)
    for key, limit in value.items():
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            fail(f"limits.{key} must be a positive integer")
        if limit > HARD_LIMITS[key]:
            fail(f"limits.{key} exceeds the hard cap {HARD_LIMITS[key]}")
        result[key] = limit
    return result


def parse_constraints(value: Any, optimizer: str, limits: dict[str, int]) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= limits["max_constraints"]:
        fail(f"constraints must contain 1 to {limits['max_constraints']} entries")
    result: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(value):
        label = f"constraints[{index}]"
        required = {"schema", "id", "actor", "scope", "event", "conditioning",
                    "units", "min", "max"}
        exact_keys(raw, required, required, label)
        if raw["schema"] != CONSTRAINT_SCHEMA:
            fail(f"{label}.schema must be {CONSTRAINT_SCHEMA}")
        constraint_id = raw["id"]
        if (not isinstance(constraint_id, str) or not ID_RE.fullmatch(constraint_id) or
                constraint_id in seen_ids):
            fail(f"{label}.id must be unique and valid")
        seen_ids.add(constraint_id)
        actor = raw["actor"]
        if not isinstance(actor, str) or actor != optimizer:
            fail(f"{label}.actor must be the single optimized actor; "
                 "coupled multi-actor constraints are unsupported")
        scope = raw["scope"]
        if scope not in SCOPES:
            fail(f"{label}.scope {scope!r} is unsupported; only one_hand constraints are supported")
        if raw["units"] != "probability":
            fail(f"{label}.units must be probability")
        event = parse_event(raw["event"], f"{label}.event")
        conditioning = parse_conditioning(raw["conditioning"], f"{label}.conditioning")
        minimum = (None if raw["min"] is None else
                   number_fraction(raw["min"], f"{label}.min", ZERO, ONE))
        maximum = (None if raw["max"] is None else
                   number_fraction(raw["max"], f"{label}.max", ZERO, ONE))
        if minimum is None and maximum is None:
            fail(f"{label} must declare a lower or upper bound")
        if minimum is not None and maximum is not None and minimum > maximum:
            fail(f"{label} bounds are contradictory: min > max")
        result.append({
            "schema": CONSTRAINT_SCHEMA,
            "id": constraint_id,
            "actor": actor,
            "scope": scope,
            "event": event,
            "conditioning": conditioning,
            "units": "probability",
            "min": minimum,
            "max": maximum,
        })
    return result


def parse_game(raw: Any, optimizer: str, limits: dict[str, int]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        fail("game must be an object")
    exact_keys(raw, {"players", "root", "nodes"}, {"players", "root", "nodes"}, "game")
    players = raw["players"]
    if (not isinstance(players, list) or not 2 <= len(players) <= 12 or
            any(not isinstance(player, str) or not ID_RE.fullmatch(player) for player in players) or
            len(set(players)) != len(players)):
        fail("game.players must contain 2 to 12 distinct player IDs")
    if optimizer not in players:
        fail("optimizer must be one of game.players")
    root = raw["root"]
    if not isinstance(root, str) or not ID_RE.fullmatch(root):
        fail("game.root must be a node ID")
    raw_nodes = raw["nodes"]
    if (not isinstance(raw_nodes, dict) or not 1 <= len(raw_nodes) <= limits["max_nodes"]):
        fail(f"game.nodes must contain 1 to {limits['max_nodes']} nodes")
    if root not in raw_nodes:
        fail("game.root must reference a declared node")
    nodes: dict[str, Any] = {}
    for node_id, raw_node in raw_nodes.items():
        if not isinstance(node_id, str) or not ID_RE.fullmatch(node_id):
            fail("game node IDs must be valid IDs")
        if not isinstance(raw_node, dict) or "kind" not in raw_node:
            fail(f"game node {node_id} must be an object with a kind")
        kind = raw_node["kind"]
        label = f"game.nodes.{node_id}"
        if kind == "chance":
            exact_keys(raw_node, {"kind", "outcomes"}, {"kind", "outcomes"}, label)
            outcomes = raw_node["outcomes"]
            if not isinstance(outcomes, list) or not 1 <= len(outcomes) <= 64:
                fail(f"{label}.outcomes must contain 1 to 64 entries")
            parsed_outcomes = []
            seen_outcomes: set[str] = set()
            total = ZERO
            for outcome_index, outcome in enumerate(outcomes):
                outcome_label = f"{label}.outcomes[{outcome_index}]"
                exact_keys(outcome, {"id", "probability", "child"},
                           {"id", "probability", "child"}, outcome_label)
                outcome_id = outcome["id"]
                child = outcome["child"]
                if (not isinstance(outcome_id, str) or outcome_id in seen_outcomes or
                        not isinstance(child, str) or not ID_RE.fullmatch(child)):
                    fail(f"{outcome_label} has an invalid identity or child")
                probability = number_fraction(outcome["probability"],
                                              f"{outcome_label}.probability", ZERO, ONE)
                if probability <= ZERO:
                    fail(f"{outcome_label}.probability must be positive")
                seen_outcomes.add(outcome_id)
                total += probability
                parsed_outcomes.append({"id": outcome_id, "probability": probability,
                                        "child": child})
            if abs(total - ONE) > TOLERANCE:
                fail(f"{label} chance probabilities must sum to one")
            nodes[node_id] = {"kind": kind, "outcomes": parsed_outcomes}
        elif kind == "forced":
            exact_keys(raw_node, {"kind", "player", "action", "amount", "child"},
                       {"kind", "player", "action", "amount", "child"}, label)
            player = raw_node["player"]
            action = raw_node["action"]
            child = raw_node["child"]
            if player not in players or not isinstance(action, str) or not ID_RE.fullmatch(action):
                fail(f"{label} must name a declared player and action")
            if not isinstance(child, str) or not ID_RE.fullmatch(child):
                fail(f"{label}.child must be a node ID")
            amount = number_fraction(raw_node["amount"], f"{label}.amount", ZERO)
            nodes[node_id] = {"kind": kind, "player": player, "action": action,
                              "amount": amount, "child": child}
        elif kind == "decision":
            exact_keys(raw_node, {"kind", "player", "infoset", "actions"},
                       {"kind", "player", "infoset", "actions"}, label)
            player = raw_node["player"]
            infoset = raw_node["infoset"]
            if player not in players:
                fail(f"{label}.player must be declared")
            if not isinstance(infoset, str) or not ID_RE.fullmatch(infoset):
                fail(f"{label}.infoset must be an infoset ID")
            raw_actions = raw_node["actions"]
            if not isinstance(raw_actions, list) or not 1 <= len(raw_actions) <= 32:
                fail(f"{label}.actions must contain 1 to 32 entries")
            actions = []
            seen_actions: set[str] = set()
            for action_index, raw_action in enumerate(raw_actions):
                action_label = f"{label}.actions[{action_index}]"
                exact_keys(raw_action, {"id", "voluntary_investment", "child"},
                           {"id", "voluntary_investment", "child"}, action_label)
                action_id = raw_action["id"]
                child = raw_action["child"]
                voluntary = raw_action["voluntary_investment"]
                if (not isinstance(action_id, str) or not ID_RE.fullmatch(action_id) or
                        action_id in seen_actions or not isinstance(child, str) or
                        not ID_RE.fullmatch(child) or not isinstance(voluntary, bool)):
                    fail(f"{action_label} has an invalid identity, child or flag")
                seen_actions.add(action_id)
                actions.append({"id": action_id, "voluntary_investment": voluntary,
                                "child": child})
            nodes[node_id] = {"kind": kind, "player": player, "infoset": infoset,
                              "actions": actions}
        elif kind == "terminal":
            exact_keys(raw_node, {"kind", "payoffs"}, {"kind", "payoffs"}, label)
            raw_payoffs = raw_node["payoffs"]
            if not isinstance(raw_payoffs, dict) or set(raw_payoffs) != set(players):
                fail(f"{label}.payoffs must define every declared player")
            payoffs = {player: number_fraction(raw_payoffs[player], f"{label}.payoffs.{player}")
                       for player in players}
            nodes[node_id] = {"kind": kind, "payoffs": payoffs}
        else:
            fail(f"{label}.kind is unsupported")

    # A bounded tree: every child is declared, every non-root node has one
    # parent, and every node is reachable from the root without cycles.
    parents: dict[str, str] = {}
    for node_id, node in nodes.items():
        children: list[str] = []
        if node["kind"] == "chance":
            children = [outcome["child"] for outcome in node["outcomes"]]
        elif node["kind"] in ("forced", "decision"):
            if node["kind"] == "forced":
                children = [node["child"]]
            else:
                children = [action["child"] for action in node["actions"]]
        for child in children:
            if child not in nodes:
                fail(f"game node {node_id} references unknown child {child}")
            if child in parents:
                fail(f"game node {child} has multiple parents; shared nodes are unsupported")
            if child == root:
                fail("game root must not have a parent")
            parents[child] = node_id
    if len(parents) != len(nodes) - 1:
        fail("game must be a single rooted tree over every declared node")
    visited: set[str] = set()
    stack = [root]
    while stack:
        node_id = stack.pop()
        if node_id in visited:
            fail("game contains a cycle")
        visited.add(node_id)
        node = nodes[node_id]
        if node["kind"] == "chance":
            stack.extend(outcome["child"] for outcome in node["outcomes"])
        elif node["kind"] == "forced":
            stack.append(node["child"])
        elif node["kind"] == "decision":
            stack.extend(action["child"] for action in node["actions"])
    if len(visited) != len(nodes):
        fail("game contains unreachable nodes")
    return {"players": players, "root": root, "nodes": nodes}


def parse_campaign(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read campaign: {error}")
    if not isinstance(value, dict):
        fail("campaign must be an object")
    required = {"schema", "campaign_id", "variant", "optimizer", "game_id",
                "utility_unit", "reach_provenance", "game", "opponent_policy",
                "constraints"}
    allowed = required | {"locks", "limits", "analysis", "board_cards"}
    exact_keys(value, required, allowed, "campaign")
    if value["schema"] != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    campaign_id = value["campaign_id"]
    if (not isinstance(campaign_id, str) or not campaign_id or
            len(campaign_id.encode("utf-8")) > 256 or
            any(ord(character) < 0x20 for character in campaign_id)):
        fail("campaign_id must be a bounded non-empty string")
    variant = value["variant"]
    if variant not in VARIANTS:
        fail(f"variant {variant!r} is unsupported; this adapter supports holdem only")
    if value["reach_provenance"] != "exact_finite_tree_enumeration":
        fail("reach_provenance must be exact_finite_tree_enumeration")
    optimizer = value["optimizer"]
    if not isinstance(optimizer, str) or not ID_RE.fullmatch(optimizer):
        fail("optimizer must be a player ID")
    game_id = value["game_id"]
    if not isinstance(game_id, str) or not ID_RE.fullmatch(game_id):
        fail("game_id must be a valid ID")
    utility_unit = value["utility_unit"]
    if not isinstance(utility_unit, str) or not utility_unit or len(utility_unit) > 64:
        fail("utility_unit must be a bounded non-empty string")
    raw_board_cards = value.get("board_cards", [])
    if (not isinstance(raw_board_cards, list) or
            len(raw_board_cards) not in (0, 3, 4, 5)):
        fail("board_cards must contain 0, 3, 4 or 5 cards")
    board_cards: list[str] = []
    for card in raw_board_cards:
        if (not isinstance(card, str) or len(card) != 2 or
                card[0] not in CARD_RANKS or card[1] not in CARD_SUITS):
            fail("board_cards entries must use two-character rank/suit notation")
        if card in board_cards:
            fail("board_cards must not contain duplicate cards")
        board_cards.append(card)
    limits = parse_limits(value.get("limits"))
    game = parse_game(value["game"], optimizer, limits)
    constraints = parse_constraints(value["constraints"], optimizer, limits)
    analysis = {"action_descriptors": {}}
    raw_analysis = value.get("analysis")
    if raw_analysis is not None:
        exact_keys(raw_analysis, set(), {"action_descriptors"}, "analysis")
        raw_descriptors = raw_analysis.get("action_descriptors", {})
        if not isinstance(raw_descriptors, dict):
            fail("analysis.action_descriptors must be an object")
        optimizer_actions = {
            action["id"]
            for node in game["nodes"].values()
            if node["kind"] == "decision" and node["player"] == optimizer
            for action in node["actions"]
        }
        for action_id, descriptor in raw_descriptors.items():
            if not isinstance(action_id, str) or not ID_RE.fullmatch(action_id):
                fail("analysis.action_descriptors keys must be action IDs")
            if action_id not in optimizer_actions:
                fail(f"analysis.action_descriptors references unknown optimizer action "
                     f"{action_id}")
            if (not isinstance(descriptor, str) or not descriptor or
                    len(descriptor.encode()) >= 64 or
                    any(ord(character) < 0x20 or ord(character) == 0x7f
                        for character in descriptor)):
                fail(f"analysis.action_descriptors.{action_id} must be a bounded descriptor")
            analysis["action_descriptors"][action_id] = descriptor
    raw_opponent = value["opponent_policy"]
    if not isinstance(raw_opponent, dict):
        fail("opponent_policy must be an object")
    opponent_policy: dict[str, dict[str, Fraction]] = {}
    for infoset, distribution in raw_opponent.items():
        if not isinstance(infoset, str) or not ID_RE.fullmatch(infoset):
            fail("opponent_policy keys must be infoset IDs")
        opponent_policy[infoset] = parse_distribution(distribution, None,
                                                      f"opponent_policy.{infoset}")
    raw_locks = value.get("locks", [])
    if not isinstance(raw_locks, list) or len(raw_locks) > limits["max_infosets"]:
        fail("locks must be a bounded list")
    locks: dict[str, dict[str, Fraction]] = {}
    for index, raw_lock in enumerate(raw_locks):
        label = f"locks[{index}]"
        exact_keys(raw_lock, {"infoset", "distribution"},
                   {"infoset", "distribution"}, label)
        infoset = raw_lock["infoset"]
        if not isinstance(infoset, str) or not ID_RE.fullmatch(infoset):
            fail(f"{label}.infoset must be an infoset ID")
        distribution = parse_distribution(raw_lock["distribution"], None,
                                          f"{label}.distribution")
        if infoset in locks:
            if locks[infoset] != distribution:
                fail(f"contradictory locks for optimizer infoset {infoset}")
            fail(f"duplicate lock for optimizer infoset {infoset}")
        locks[infoset] = distribution
    return ({
        "campaign_id": campaign_id,
        "variant": variant,
        "optimizer": optimizer,
        "game_id": game_id,
        "utility_unit": utility_unit,
        "board_cards": board_cards,
        "reach_provenance": value["reach_provenance"],
        "limits": limits,
        "game": game,
        "opponent_policy": opponent_policy,
        "locks": locks,
        "constraints": constraints,
        "analysis": analysis,
    }, value)

@dataclass(frozen=True)
class TerminalRecord:
    node_id: str
    sequence: str
    q: Fraction
    payoff: Fraction
    event_hits: tuple[bool, ...]
    condition_hits: tuple[bool, ...]


def build_model(campaign: dict[str, Any]) -> dict[str, Any]:
    game = campaign["game"]
    nodes = game["nodes"]
    optimizer = campaign["optimizer"]
    constraints = campaign["constraints"]
    limits = campaign["limits"]
    hero_infosets: dict[str, dict[str, Any]] = {}
    hero_infoset_order: list[str] = []
    sequences: list[str] = [""]
    sequence_index: dict[str, int] = {"": 0}
    opponent_infosets: dict[str, tuple[str, ...]] = {}
    opponent_used: set[str] = set()
    terminals: list[TerminalRecord] = []

    def add_sequence(sequence_id: str) -> int:
        if sequence_id not in sequence_index:
            if len(sequences) >= limits["max_sequences"]:
                fail("game exceeds limits.max_sequences")
            sequence_index[sequence_id] = len(sequences)
            sequences.append(sequence_id)
        return sequence_index[sequence_id]

    def walk(node_id: str, hero_sequence: str, q: Fraction, voluntary: bool,
             opportunity: bool, actions_taken: frozenset[str],
             visited: frozenset[str]) -> None:
        node = nodes[node_id]
        kind = node["kind"]
        if kind == "terminal":
            event_hits = []
            for constraint in constraints:
                event = constraint["event"]
                if event["kind"] == "voluntary_investment":
                    hit = voluntary
                else:
                    hit = any(action in actions_taken for action in event["actions"])
                event_hits.append(hit)
            condition_hits = []
            for constraint in constraints:
                conditioning = constraint["conditioning"]
                if conditioning["kind"] == "decision_opportunity":
                    hit = opportunity
                elif conditioning["kind"] == "all_hands":
                    hit = True
                else:
                    hit = conditioning["infoset"] in visited
                condition_hits.append(hit)
            terminals.append(TerminalRecord(
                node_id=node_id,
                sequence=hero_sequence,
                q=q,
                payoff=node["payoffs"][optimizer],
                event_hits=tuple(event_hits),
                condition_hits=tuple(condition_hits),
            ))
            return
        if kind == "chance":
            for outcome in node["outcomes"]:
                walk(outcome["child"], hero_sequence, q * outcome["probability"],
                     voluntary, opportunity, actions_taken, visited)
            return
        if kind == "forced":
            walk(node["child"], hero_sequence, q, voluntary, opportunity,
                 actions_taken, visited)
            return
        player = node["player"]
        infoset = node["infoset"]
        actions = node["actions"]
        action_ids = tuple(action["id"] for action in actions)
        voluntary_map = {action["id"]: action["voluntary_investment"] for action in actions}
        if player == optimizer:
            if infoset not in hero_infosets:
                if len(hero_infosets) >= limits["max_infosets"]:
                    fail("game exceeds limits.max_infosets")
                hero_infosets[infoset] = {
                    "actions": action_ids,
                    "voluntary": voluntary_map,
                    "parent_sequence": hero_sequence,
                    "children": {},
                }
                hero_infoset_order.append(infoset)
            else:
                stored = hero_infosets[infoset]
                if stored["actions"] != action_ids or stored["voluntary"] != voluntary_map:
                    fail(f"optimizer infoset {infoset} has inconsistent actions")
                if stored["parent_sequence"] != hero_sequence:
                    fail(f"optimizer infoset {infoset} violates perfect recall")
            stored = hero_infosets[infoset]
            opportunity_now = opportunity or any(voluntary_map.values())
            visited_now = visited | {infoset}
            for action in actions:
                action_id = action["id"]
                sequence_id = (f"{hero_sequence}|{infoset}:{action_id}" if hero_sequence
                               else f"{infoset}:{action_id}")
                add_sequence(sequence_id)
                stored["children"][action_id] = sequence_id
                walk(action["child"], sequence_id, q,
                     voluntary or action["voluntary_investment"], opportunity_now,
                     actions_taken | {action_id}, visited_now)
            return
        if infoset in opponent_infosets and opponent_infosets[infoset] != action_ids:
            fail(f"opponent infoset {infoset} has inconsistent actions")
        opponent_infosets[infoset] = action_ids
        opponent_used.add(infoset)
        policy = campaign["opponent_policy"].get(infoset)
        if policy is None:
            fail(f"missing opponent policy for infoset {infoset}")
        if set(policy) != set(action_ids):
            fail(f"opponent policy for {infoset} does not match its actions")
        for action in actions:
            action_id = action["id"]
            walk(action["child"], hero_sequence, q * policy[action_id],
                 voluntary, opportunity, actions_taken, visited)

    walk(game["root"], "", ONE, False, False, frozenset(), frozenset())
    if not terminals:
        fail("game has no terminal histories")
    declared_opponent = set(campaign["opponent_policy"])
    if declared_opponent != opponent_used:
        missing = sorted(opponent_used - declared_opponent)
        extra = sorted(declared_opponent - opponent_used)
        fail(f"opponent_policy mismatch: missing {missing}, unexpected {extra}")
    for infoset, distribution in campaign["locks"].items():
        if infoset not in hero_infosets:
            fail(f"lock references unknown optimizer infoset {infoset}")
        if set(distribution) != set(hero_infosets[infoset]["actions"]):
            fail(f"lock for {infoset} does not match its actions")
    optimizer_actions = {
        action for infoset in hero_infosets.values() for action in infoset["actions"]
    }
    for constraint in constraints:
        event = constraint["event"]
        if event["kind"] == "action_taken":
            unknown = [action for action in event["actions"] if action not in optimizer_actions]
            if unknown:
                fail(f"constraint {constraint['id']} references unknown optimizer actions {unknown}")
        conditioning = constraint["conditioning"]
        if conditioning["kind"] == "reached_infoset" and \
                conditioning["infoset"] not in hero_infosets:
            fail(f"constraint {constraint['id']} references unknown optimizer infoset "
                 f"{conditioning['infoset']}")

    sequence_count = len(sequences)
    utility = [ZERO for _ in range(sequence_count)]
    numerator_vectors = [[ZERO for _ in range(sequence_count)] for _ in constraints]
    denominator_vectors = [[ZERO for _ in range(sequence_count)] for _ in constraints]
    for record in terminals:
        index = sequence_index[record.sequence]
        utility[index] += record.q * record.payoff
        for constraint_index in range(len(constraints)):
            if record.event_hits[constraint_index]:
                numerator_vectors[constraint_index][index] += record.q
            if record.condition_hits[constraint_index]:
                denominator_vectors[constraint_index][index] += record.q

    equalities: list[tuple[list[Fraction], Fraction]] = []
    root_row = [ZERO for _ in range(sequence_count)]
    root_row[0] = ONE
    equalities.append((root_row, ONE))
    for infoset in hero_infoset_order:
        stored = hero_infosets[infoset]
        parent_index = sequence_index[stored["parent_sequence"]]
        if infoset in campaign["locks"]:
            distribution = campaign["locks"][infoset]
            for action in stored["actions"]:
                row = [ZERO for _ in range(sequence_count)]
                row[sequence_index[stored["children"][action]]] = ONE
                row[parent_index] -= distribution[action]
                equalities.append((row, ZERO))
        else:
            row = [ZERO for _ in range(sequence_count)]
            for action in stored["actions"]:
                row[sequence_index[stored["children"][action]]] += ONE
            row[parent_index] -= ONE
            equalities.append((row, ZERO))
    return {
        "sequences": sequences,
        "sequence_index": sequence_index,
        "hero_infosets": hero_infosets,
        "hero_infoset_order": hero_infoset_order,
        "opponent_infosets": opponent_infosets,
        "terminals": terminals,
        "utility": utility,
        "numerator_vectors": numerator_vectors,
        "denominator_vectors": denominator_vectors,
        "equalities": equalities,
    }

def dot(left: list[Fraction], right: list[Fraction]) -> Fraction:
    return sum((left[index] * right[index] for index in range(len(left))), ZERO)


def check_conditioning_reach(model: dict[str, Any], campaign: dict[str, Any]) -> None:
    equalities = model["equalities"]
    for constraint_index, constraint in enumerate(campaign["constraints"]):
        denominator = model["denominator_vectors"][constraint_index]
        try:
            maximum_policy = solve_lp_max(denominator, [], equalities)
            minimum_policy = solve_lp_max([-value for value in denominator], [], equalities)
        except InfeasibleLP as error:
            fail(f"declared locks make the game infeasible: {error}")
        maximum = dot(denominator, maximum_policy)
        minimum = dot(denominator, minimum_policy)
        if maximum <= ZERO:
            fail(f"constraint {constraint['id']} has zero conditioning reach (missing reach)")
        if minimum <= ZERO:
            fail(f"constraint {constraint['id']} conditioning reach can be zero under "
                 "a feasible policy; policy-dependent zero reach is unsupported")


def constraint_rows(model: dict[str, Any], campaign: dict[str, Any]) -> list[tuple[list[Fraction], Fraction]]:
    rows: list[tuple[list[Fraction], Fraction]] = []
    sequence_count = len(model["sequences"])
    for constraint_index, constraint in enumerate(campaign["constraints"]):
        numerator = model["numerator_vectors"][constraint_index]
        denominator = model["denominator_vectors"][constraint_index]
        minimum = constraint["min"]
        maximum = constraint["max"]
        if minimum is not None:
            rows.append(([minimum * denominator[i] - numerator[i]
                          for i in range(sequence_count)], ZERO))
        if maximum is not None:
            rows.append(([numerator[i] - maximum * denominator[i]
                          for i in range(sequence_count)], ZERO))
    return rows


def extract_behavioral_policy(model: dict[str, Any], campaign: dict[str, Any],
                              x: list[Fraction]) -> tuple[dict[str, dict[str, Fraction]], list[str]]:
    policy: dict[str, dict[str, Fraction]] = {}
    zero_reach: list[str] = []
    for infoset in model["hero_infoset_order"]:
        stored = model["hero_infosets"][infoset]
        actions = stored["actions"]
        parent_index = model["sequence_index"][stored["parent_sequence"]]
        parent_reach = x[parent_index]
        if parent_reach < ZERO:
            fail(f"LP solution has negative realization reach at infoset {infoset}")
        if infoset in campaign["locks"]:
            distribution = campaign["locks"][infoset]
            probabilities = {action: distribution[action] for action in actions}
            if parent_reach == ZERO:
                zero_reach.append(infoset)
        elif parent_reach > ZERO:
            probabilities = {
                action: x[model["sequence_index"][stored["children"][action]]] / parent_reach
                for action in actions
            }
            if any(probability < ZERO for probability in probabilities.values()):
                fail(f"LP solution has negative action probability at infoset {infoset}")
            if abs(sum(probabilities.values(), ZERO) - ONE) > TOLERANCE:
                fail(f"LP solution does not define a normalized behavioral policy at {infoset}")
        else:
            zero_reach.append(infoset)
            probabilities = {action: (ONE if index == 0 else ZERO)
                             for index, action in enumerate(actions)}
        policy[infoset] = probabilities
    return policy, sorted(zero_reach)


def evaluate_behavioral_policy(campaign: dict[str, Any],
                               policy: dict[str, dict[str, Fraction]]) -> tuple[Fraction, list[Fraction], list[Fraction]]:
    """Forward exact evaluation independent of the sequence-form LP."""
    game = campaign["game"]
    nodes = game["nodes"]
    optimizer = campaign["optimizer"]
    constraints = campaign["constraints"]
    utility = ZERO
    numerators = [ZERO for _ in constraints]
    denominators = [ZERO for _ in constraints]

    def walk(node_id: str, probability: Fraction, voluntary: bool, opportunity: bool,
             actions_taken: frozenset[str], visited: frozenset[str]) -> None:
        nonlocal utility
        node = nodes[node_id]
        kind = node["kind"]
        if kind == "terminal":
            utility += probability * node["payoffs"][optimizer]
            for constraint_index, constraint in enumerate(constraints):
                event = constraint["event"]
                if event["kind"] == "voluntary_investment":
                    event_hit = voluntary
                else:
                    event_hit = any(action in actions_taken for action in event["actions"])
                conditioning = constraint["conditioning"]
                if conditioning["kind"] == "decision_opportunity":
                    condition_hit = opportunity
                elif conditioning["kind"] == "all_hands":
                    condition_hit = True
                else:
                    condition_hit = conditioning["infoset"] in visited
                if event_hit:
                    numerators[constraint_index] += probability
                if condition_hit:
                    denominators[constraint_index] += probability
            return
        if kind == "chance":
            for outcome in node["outcomes"]:
                walk(outcome["child"], probability * outcome["probability"], voluntary,
                     opportunity, actions_taken, visited)
            return
        if kind == "forced":
            walk(node["child"], probability, voluntary, opportunity,
                 actions_taken, visited)
            return
        player = node["player"]
        infoset = node["infoset"]
        actions = node["actions"]
        action_ids = [action["id"] for action in actions]
        if player == optimizer:
            if infoset not in policy or set(policy[infoset]) != set(action_ids):
                fail(f"behavioral policy is missing infoset {infoset}")
            distribution = policy[infoset]
            total = sum(distribution.values(), ZERO)
            if any(probability < ZERO for probability in distribution.values()) or \
                    abs(total - ONE) > TOLERANCE:
                fail(f"behavioral policy at {infoset} is not normalized")
            opportunity_now = opportunity or any(action["voluntary_investment"] for action in actions)
            visited_now = visited | {infoset}
            for action in actions:
                action_id = action["id"]
                walk(action["child"], probability * distribution[action_id],
                     voluntary or action["voluntary_investment"], opportunity_now,
                     actions_taken | {action_id}, visited_now)
            return
        opponent_policy = campaign["opponent_policy"].get(infoset)
        if opponent_policy is None or set(opponent_policy) != set(action_ids):
            fail(f"missing opponent policy for infoset {infoset}")
        for action in actions:
            action_id = action["id"]
            walk(action["child"], probability * opponent_policy[action_id],
                 voluntary, opportunity, actions_taken, visited)

    walk(game["root"], ONE, False, False, frozenset(), frozenset())
    return utility, numerators, denominators


def constraint_residual(constraint: dict[str, Any], value: Fraction) -> Fraction:
    residual = ZERO
    if constraint["min"] is not None and value < constraint["min"]:
        residual += constraint["min"] - value
    if constraint["max"] is not None and value > constraint["max"]:
        residual += value - constraint["max"]
    return residual

def bounds_report(constraint: dict[str, Any]) -> dict[str, float | None]:
    return {
        "min": None if constraint["min"] is None else float(constraint["min"]),
        "max": None if constraint["max"] is None else float(constraint["max"]),
    }


def build_policy_report(policy_id: str, status: str, model: dict[str, Any],
                        campaign: dict[str, Any], x: list[Fraction] | None) -> dict[str, Any]:
    constraints = campaign["constraints"]
    if x is None:
        return {
            "id": policy_id,
            "status": status,
            "feasible": False,
            "utility": None,
            "utility_exact": None,
            "constraints": [
                {
                    "id": constraint["id"],
                    "actor": constraint["actor"],
                    "scope": constraint["scope"],
                    "units": constraint["units"],
                    "bounds": bounds_report(constraint),
                    "reach_weighted_probability": None,
                    "numerator": None,
                    "denominator": None,
                    "constraint_residual": None,
                    "satisfied": False,
                }
                for constraint in constraints
            ],
            "behavioral_policy": {},
            "zero_reach_infosets": [],
            "behavioral_evaluation_matches_sequence_form": False,
        }
    policy, zero_reach = extract_behavioral_policy(model, campaign, x)
    utility, numerators, denominators = evaluate_behavioral_policy(campaign, policy)
    sequence_utility = dot(model["utility"], x)
    matches = sequence_utility == utility
    constraint_rows_report = []
    for constraint_index, constraint in enumerate(constraints):
        sequence_numerator = dot(model["numerator_vectors"][constraint_index], x)
        sequence_denominator = dot(model["denominator_vectors"][constraint_index], x)
        if sequence_numerator != numerators[constraint_index] or \
                sequence_denominator != denominators[constraint_index]:
            matches = False
        denominator = denominators[constraint_index]
        if denominator <= ZERO:
            fail(f"constraint {constraint['id']} evaluated with zero denominator")
        value = numerators[constraint_index] / denominator
        residual = constraint_residual(constraint, value)
        constraint_rows_report.append({
            "id": constraint["id"],
            "actor": constraint["actor"],
            "scope": constraint["scope"],
            "units": constraint["units"],
            "bounds": bounds_report(constraint),
            "reach_weighted_probability": fraction_report(value),
            "numerator": fraction_report(numerators[constraint_index]),
            "denominator": fraction_report(denominator),
            "constraint_residual": fraction_report(residual),
            "satisfied": residual == ZERO,
            "weighted_definition": "sum(reach(h)*I_event(h)) / sum(reach(h)*I_conditioning(h))",
        })
    behavioral_policy = {}
    for infoset in model["hero_infoset_order"]:
        stored = model["hero_infosets"][infoset]
        distribution = policy[infoset]
        behavioral_policy[infoset] = {
            "actions": list(stored["actions"]),
            "probabilities": {action: float(distribution[action])
                              for action in stored["actions"]},
            "exact_probabilities": {action: fraction_text(distribution[action])
                                    for action in stored["actions"]},
            "zero_reach": infoset in zero_reach,
            "locked": infoset in campaign["locks"],
        }
    return {
        "id": policy_id,
        "status": status,
        "feasible": True,
        "utility": float(utility),
        "utility_exact": fraction_text(utility),
        "constraints": constraint_rows_report,
        "behavioral_policy": behavioral_policy,
        "zero_reach_infosets": zero_reach,
        "behavioral_evaluation_matches_sequence_form": matches,
    }


def exact_residual_from_constraint_report(entry: dict[str, Any]) -> Fraction | None:
    if entry["constraint_residual"] is None:
        return None
    return Fraction(entry["constraint_residual"]["exact"])


def run_campaign(path: Path) -> dict[str, Any]:
    campaign, raw = parse_campaign(path)
    model = build_model(campaign)
    check_conditioning_reach(model, campaign)
    equalities = model["equalities"]
    try:
        x_unconstrained = solve_lp_max(model["utility"], [], equalities)
    except InfeasibleLP as error:
        fail(f"declared game and locks are infeasible: {error}")
    unconstrained_report = build_policy_report(
        "unconstrained_br", "optimal", model, campaign, x_unconstrained,
    )
    x_constrained: list[Fraction] | None
    constrained_status = "optimal"
    infeasible_reason = None
    try:
        x_constrained = solve_lp_max(
            model["utility"], constraint_rows(model, campaign), equalities,
        )
    except InfeasibleLP:
        x_constrained = None
        constrained_status = "infeasible"
        infeasible_reason = (
            "aggregate constraints are infeasible under the declared game, "
            "opponent policy, and locks"
        )
    constrained_report = build_policy_report(
        "constrained_optimal", constrained_status, model, campaign, x_constrained,
    )
    if x_constrained is None:
        constrained_report["reason"] = infeasible_reason

    unconstrained_utility = Fraction(unconstrained_report["utility_exact"])
    constrained_utility = (None if x_constrained is None
                           else Fraction(constrained_report["utility_exact"]))
    utility_cost = None
    if constrained_utility is not None:
        if constrained_utility > unconstrained_utility:
            fail("internal error: constrained utility exceeds the unconstrained BR")
        utility_cost = fraction_report(unconstrained_utility - constrained_utility)

    per_constraint = []
    for constraint_index, constraint in enumerate(campaign["constraints"]):
        unconstrained_entry = unconstrained_report["constraints"][constraint_index]
        constrained_entry = constrained_report["constraints"][constraint_index]
        per_constraint.append({
            "id": constraint["id"],
            "actor": constraint["actor"],
            "scope": constraint["scope"],
            "units": constraint["units"],
            "bounds": bounds_report(constraint),
            "unconstrained_reach_weighted_probability":
                unconstrained_entry["reach_weighted_probability"],
            "unconstrained_constraint_residual":
                unconstrained_entry["constraint_residual"],
            "unconstrained_satisfied": unconstrained_entry["satisfied"],
            "constrained_reach_weighted_probability":
                constrained_entry["reach_weighted_probability"],
            "constrained_constraint_residual":
                constrained_entry["constraint_residual"],
            "constrained_satisfied": constrained_entry["satisfied"],
        })

    feasibility = "feasible" if x_constrained is not None else "infeasible"
    report = {
        "schema": REPORT_SCHEMA,
        "campaign_id": campaign["campaign_id"],
        "campaign_sha256": canonical_digest(raw),
        "game_id": campaign["game_id"],
        "game_sha256": canonical_digest(raw["game"]),
        "variant": campaign["variant"],
        "optimizer": campaign["optimizer"],
        "utility_unit": campaign["utility_unit"],
        "board_cards": list(campaign["board_cards"]),
        "reach_provenance": campaign["reach_provenance"],
        "constraint_contract_sha256": canonical_digest(raw["constraints"]),
        "opponent_policy_sha256": canonical_digest(raw["opponent_policy"]),
        "locks_sha256": canonical_digest(raw.get("locks", [])),
        "limits": campaign["limits"],
        "equilibrium_concept": "single_actor_constrained_optimization_against_frozen_opponent_model",
        "status": "optimal" if x_constrained is not None else "infeasible",
        "feasibility": feasibility,
        "reason": infeasible_reason,
        "nash_certificate": False,
        "two_player_nash_claimed": False,
        "unconstrained_two_player_convergence_used": False,
        "policies": {
            "unconstrained_br": unconstrained_report,
            "constrained_optimal": constrained_report,
        },
        "constraint_diagnostics": {
            "per_constraint": per_constraint,
            "unconstrained_utility_upper_bound": fraction_report(unconstrained_utility),
            "utility_cost_of_constraints": utility_cost,
            "br_bound_justification": (
                "constrained feasible set is a subset of the unconstrained lock-feasible set; "
                "no constrained policy can exceed the exact unconstrained BR utility"
            ),
        },
        "oracle": {
            "method": "exact_rational_sequence_form_two_phase_simplex",
            "rational_arithmetic": "fractions.Fraction",
            "behavioral_evaluation_matches_sequence_form": (
                unconstrained_report["behavioral_evaluation_matches_sequence_form"] and
                (constrained_report["behavioral_evaluation_matches_sequence_form"]
                 if x_constrained is not None else True)
            ),
            "sampling_error": "none_exact_finite_fixture",
            "empirical_uncertainty_estimated": False,
            "bounded_resources": campaign["limits"],
        },
        "scope": {
            "finite_fixture_only": True,
            "one_hand_scope_only": True,
            "session_window_constraints_supported": False,
            "position_distribution_scope_supported": False,
            "plo4_supported": False,
            "coupled_multi_actor_constraints_supported": False,
            "hand_conditional_strategy_inferred_from_aggregate": False,
            "new_production_solver_architecture": False,
            "population_validity": False,
            "opponent_model_assumption": "frozen_declared_policy",
        },
        "validation": {
            "unsupported_cases": [
                "session_window and position_distribution scopes are rejected; only one_hand is supported",
                "constraints on multiple actors are rejected; the equilibrium concept is single-actor optimization against a frozen opponent model",
                "no two-player Nash certificate or convergence guarantee is produced",
                "PLO4 fixtures are rejected; only Hold'em fixtures are supported by this adapter",
                "policy-dependent zero conditioning reach is rejected as unsupported",
                "caller-supplied finite payoffs are not derived from a production solver tree",
                "empirical population uncertainty is not estimated",
            ],
            "fixed_locks_are_separate_from_aggregate_constraints": True,
            "original_utility_reported_separately_from_constraint_residuals": True,
        },
    }
    _attach_bridge_contracts(report, campaign)
    return report


def _load_solver_bridge() -> Any:
    if __package__:
        from . import solver_bridge
        return solver_bridge
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    from research.strategic_constraints import solver_bridge
    return solver_bridge


def _attach_bridge_contracts(report: dict[str, Any], campaign: dict[str, Any]) -> None:
    _load_solver_bridge().attach_contracts(report, campaign)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--analysis-jsonl", type=Path)
    parser.add_argument("--analysis-policy",
                        choices=("constrained_optimal", "unconstrained_br"),
                        default="constrained_optimal")
    args = parser.parse_args(argv)
    try:
        campaign_path = args.campaign.resolve()
        report = run_campaign(campaign_path)
        rendered = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        output_path = args.output.resolve() if args.output else None
        analysis_path = args.analysis_jsonl.resolve() if args.analysis_jsonl else None
        if output_path is not None and output_path == campaign_path:
            fail("report output must not overwrite the campaign")
        if analysis_path is not None and analysis_path in (campaign_path, output_path):
            fail("analysis output must not overwrite the campaign or report")
        analysis_bytes = None
        if analysis_path is not None:
            campaign, _ = parse_campaign(campaign_path)
            bridge = _load_solver_bridge()
            rows = bridge.build_analysis_rows(campaign, report, args.analysis_policy)
            analysis_bytes = bridge.rows_jsonl(rows)
        if output_path is not None:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
        if analysis_path is not None and analysis_bytes is not None:
            analysis_path.parent.mkdir(parents=True, exist_ok=True)
            analysis_path.write_bytes(analysis_bytes)
    except CampaignError as error:
        print(f"strategic constraints campaign: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
