#!/usr/bin/env python3
"""Bounded PLO4 river blocker-sensitivity benchmark (issue #558).

The benchmark fixes a heads-up PLO4 river context and constructs a finite set
of legal weighted opponent models with equal aggregate fold rates but different
per-combo fold/call/raise policies. For every hero combo it reports the exact
hero-conditioned compatible fold/call/raise masses, check and bet EVs for each
declared bet size, per-combo fold dispersion and tails, decision flips with a
declared tie tolerance, and the signed weighted policy loss against a named
full-information-feature policy. That policy uses per-combo model features and
exact compatible showdown EVs but never sees the hidden opponent combo.

The blocker-blind aggregate policy is the explicit feature-limited arm: it
uses only the declared aggregate response frequencies and the full opponent
range without hero-blocker filtering. Fixed-model evaluations and bounded
aggregate adaptation are reported separately. All calculations use exact
rational arithmetic over a small declared fixture; this is not a new solver,
equity engine, live tool or population-validity claim.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Any

SCHEMA = "pe-population-plo4-blocker-sensitivity-campaign/v1"
REPORT_SCHEMA = "pe-population-plo4-blocker-sensitivity-report/v1"
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
BET_RE = re.compile(r"^bet:([0-9]+(?:\.[0-9]+)?)chips$")
FRACTION_RE = re.compile(r"^-?(?:[0-9]+(?:\.[0-9]+)?|[0-9]+/[1-9][0-9]*)$")
RANKS = "23456789TJQKA"
SUITS = "cdhs"
ACTIONS_CHECK = "check"
RESPONSE_ACTIONS = ("fold", "call", "raise")
MODEL_SPLITS = {"nominal", "compatible", "held_out", "misspecified"}
MAX_HERO_COMBOS = 32
MAX_OPPONENT_COMBOS = 128
MAX_MODELS = 16
MAX_ACTIONS = 8
ZERO = Fraction(0)
ONE = Fraction(1)
PROBABILITY_TOLERANCE = Fraction(1, 10**9)


class CampaignError(ValueError):
    pass


def fail(message: str) -> None:
    raise CampaignError(message)


def exact_keys(value: Any, required: set[str], allowed: set[str], label: str) -> None:
    if not isinstance(value, dict):
        fail(f"{label} must be an object")
    missing = required - set(value)
    extra = set(value) - allowed
    if missing or extra:
        fail(
            f"{label} has missing keys {sorted(missing)} or unexpected keys "
            f"{sorted(extra)}"
        )


def parse_fraction(value: Any, label: str, *, minimum: Fraction | None = None,
                   maximum: Fraction | None = None,
                   positive: bool = False) -> Fraction:
    if isinstance(value, bool):
        fail(f"{label} must be a finite rational number")
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            fail(f"{label} must be a finite rational number")
        text = str(value)
    elif isinstance(value, str) and FRACTION_RE.fullmatch(value):
        text = value
    else:
        fail(f"{label} must be a finite rational number")
    result = Fraction(text)
    if positive and result <= ZERO:
        fail(f"{label} must be positive")
    if (minimum is not None and result < minimum) or (
            maximum is not None and result > maximum):
        fail(f"{label} is outside its supported range")
    return result


def canonical_digest(value: Any) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def parse_card(text: str, label: str) -> int:
    if not isinstance(text, str) or len(text) != 2 or text[0] not in RANKS or text[1] not in SUITS:
        fail(f"{label} must use two-character rank/suit notation")
    return RANKS.index(text[0]) + 13 * SUITS.index(text[1])


def parse_cards(value: Any, label: str, count: int | None = None) -> tuple[int, ...]:
    if isinstance(value, str):
        text = value.replace(" ", "").replace(",", "")
        if not text and count == 0:
            return ()
        if len(text) % 2 or not text:
            fail(f"{label} must be a compact list of cards")
        cards = tuple(
            parse_card(text[index:index + 2], f"{label}[{index // 2}]")
            for index in range(0, len(text), 2)
        )
    elif isinstance(value, list):
        cards = tuple(
            parse_card(card, f"{label}[{index}]")
            for index, card in enumerate(value)
        )
    else:
        fail(f"{label} must be a card string or list")
    if len(set(cards)) != len(cards):
        fail(f"{label} contains duplicate cards")
    if count is not None and len(cards) != count:
        fail(f"{label} must contain exactly {count} cards")
    return cards


def cards_mask(cards: tuple[int, ...]) -> int:
    mask = 0
    for card in cards:
        mask |= 1 << card
    return mask


def five_card_rank(cards: tuple[int, ...]) -> tuple[int, ...]:
    ranks = sorted((card % 13 for card in cards), reverse=True)
    suits = {card // 13 for card in cards}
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
        return (3, groups[0][0], *(rank for rank in ranks if rank != groups[0][0]))
    if groups[0][1] == 2 and groups[1][1] == 2:
        pairs = sorted((groups[0][0], groups[1][0]), reverse=True)
        kicker = next(rank for rank in ranks if rank not in pairs)
        return (2, *pairs, kicker)
    if groups[0][1] == 2:
        pair = groups[0][0]
        return (1, pair, *(rank for rank in ranks if rank != pair))
    return (0, *ranks)


def omaha_rank(hole: tuple[int, ...], board: tuple[int, ...]) -> tuple[int, ...]:
    best: tuple[int, ...] | None = None
    for two in combinations(hole, 2):
        for three in combinations(board, 3):
            rank = five_card_rank(two + three)
            if best is None or rank > best:
                best = rank
    if best is None:
        fail("an Omaha rank requires at least two hole and three board cards")
    return best


def action_kind(descriptor: str) -> str:
    if descriptor in RESPONSE_ACTIONS:
        return descriptor
    if descriptor == ACTIONS_CHECK:
        return "check"
    if BET_RE.fullmatch(descriptor):
        return "bet"
    return "other"


def parse_actions(value: Any) -> tuple[list[str], list[Fraction]]:
    if (not isinstance(value, list) or not 2 <= len(value) <= MAX_ACTIONS or
            any(not isinstance(item, str) for item in value) or
            len(set(value)) != len(value)):
        fail("actions must be a bounded unique list of check and bet descriptors")
    if value[0] != ACTIONS_CHECK:
        fail("actions must start with check")
    bet_amounts: list[Fraction] = []
    for descriptor in value[1:]:
        match = BET_RE.fullmatch(descriptor)
        if match is None:
            fail(f"unsupported hero action descriptor: {descriptor}")
        amount = parse_fraction(match.group(1), f"action {descriptor}", positive=True)
        bet_amounts.append(amount)
    if len(set(bet_amounts)) != len(bet_amounts):
        fail("bet sizes must be unique")
    if any(bet_amounts[index] >= bet_amounts[index + 1]
           for index in range(len(bet_amounts) - 1)):
        fail("bet sizes must be strictly increasing")
    return list(value), bet_amounts


def parse_policy(value: Any, label: str) -> dict[str, Fraction]:
    if not isinstance(value, dict) or set(value) != set(RESPONSE_ACTIONS):
        fail(f"{label} must provide exactly fold, call and raise probabilities")
    distribution = {
        action: parse_fraction(value[action], f"{label}.{action}",
                               minimum=ZERO, maximum=ONE)
        for action in RESPONSE_ACTIONS
    }
    total = sum(distribution.values(), ZERO)
    if abs(total - ONE) > PROBABILITY_TOLERANCE:
        fail(f"{label} must be a normalized distribution")
    return {action: distribution[action] / total for action in RESPONSE_ACTIONS}


def parse_range(value: Any, label: str, board_mask: int, dead_mask: int,
                *, positive: bool, max_entries: int) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= max_entries:
        fail(f"{label} must contain 1 to {max_entries} combos")
    entries: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_masks: set[int] = set()
    for index, raw in enumerate(value):
        item_label = f"{label}[{index}]"
        exact_keys(raw, {"combo_id", "cards", "weight"},
                   {"combo_id", "cards", "weight"}, item_label)
        combo_id = raw["combo_id"]
        if not isinstance(combo_id, str) or not ID_RE.fullmatch(combo_id):
            fail(f"{item_label}.combo_id must be a bounded identifier")
        if combo_id in seen_ids:
            fail(f"{item_label}.combo_id is duplicated")
        seen_ids.add(combo_id)
        cards = parse_cards(raw["cards"], f"{item_label}.cards", 4)
        mask = cards_mask(cards)
        if mask & (board_mask | dead_mask):
            fail(f"{item_label}.cards overlap the board or dead cards")
        if mask in seen_masks:
            fail(f"{item_label} duplicates another combo with the same cards")
        seen_masks.add(mask)
        weight = parse_fraction(raw["weight"], f"{item_label}.weight",
                                minimum=ZERO, positive=positive)
        entries.append({
            "combo_id": combo_id, "cards": cards, "mask": mask, "weight": weight,
        })
    return entries


def parse_campaign(value: Any, raw: bytes) -> dict[str, Any]:
    if not isinstance(value, dict):
        fail("campaign must be an object")
    required = {
        "schema", "campaign_id", "variant", "hand_card_count", "board", "dead",
        "hero_range", "opponent_range", "actions", "response_actions", "pot",
        "stack", "rake", "hero_reach", "tie_tolerance", "aggregate_tolerance",
        "models",
    }
    exact_keys(value, required, required, "campaign")
    if value["schema"] != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    campaign_id = value["campaign_id"]
    if (not isinstance(campaign_id, str) or not campaign_id or
            len(campaign_id.encode("utf-8")) > 256 or
            any(ord(character) < 0x20 for character in campaign_id)):
        fail("campaign_id must be a bounded non-empty string")
    if value["variant"] != "plo4":
        fail("variant must be plo4")
    if value["hand_card_count"] != 4 or isinstance(value["hand_card_count"], bool):
        fail("hand_card_count must be 4 for PLO4")
    board = parse_cards(value["board"], "board", 5)
    dead = parse_cards(value["dead"] if value["dead"] is not None else "", "dead")
    board_mask = cards_mask(board)
    dead_mask = cards_mask(dead)
    if board_mask & dead_mask:
        fail("dead cards must not overlap the board")
    if value["response_actions"] != list(RESPONSE_ACTIONS):
        fail("response_actions must be exactly fold, call, raise")
    actions, bet_amounts = parse_actions(value["actions"])
    pot = parse_fraction(value["pot"], "pot", positive=True)
    stack = parse_fraction(value["stack"], "stack", positive=True)
    rake = parse_fraction(value["rake"], "rake", minimum=ZERO, maximum=pot)
    if any(amount > stack for amount in bet_amounts):
        fail("bet sizes must not exceed the declared stack")
    hero_reach = parse_fraction(value["hero_reach"], "hero_reach",
                                minimum=ZERO, maximum=ONE, positive=True)
    tie_tolerance = parse_fraction(value["tie_tolerance"], "tie_tolerance",
                                   minimum=ZERO)
    aggregate_tolerance = parse_fraction(
        value["aggregate_tolerance"], "aggregate_tolerance", minimum=ZERO,
    )

    hero_range = parse_range(
        value["hero_range"], "hero_range", board_mask, dead_mask,
        positive=True, max_entries=MAX_HERO_COMBOS,
    )
    hero_total = sum((entry["weight"] for entry in hero_range), ZERO)
    for entry in hero_range:
        entry["normalized_weight"] = entry["weight"] / hero_total
        entry["rank"] = omaha_rank(entry["cards"], board)

    opponent_range = parse_range(
        value["opponent_range"], "opponent_range", board_mask, dead_mask,
        positive=False, max_entries=MAX_OPPONENT_COMBOS,
    )
    positive_opponents = [entry for entry in opponent_range if entry["weight"] > ZERO]
    if not positive_opponents:
        fail("opponent_range needs at least one positive-weight combo")
    opponent_total = sum((entry["weight"] for entry in positive_opponents), ZERO)
    for entry in opponent_range:
        entry["normalized_positive_weight"] = (
            entry["weight"] / opponent_total if entry["weight"] > ZERO else ZERO
        )
        entry["rank"] = omaha_rank(entry["cards"], board)
    positive_ids = {entry["combo_id"] for entry in positive_opponents}

    raw_models = value["models"]
    if not isinstance(raw_models, list) or not 2 <= len(raw_models) <= MAX_MODELS:
        fail(f"models must contain 2 to {MAX_MODELS} declared models")
    models: list[dict[str, Any]] = []
    seen_model_ids: set[str] = set()
    for index, raw_model in enumerate(raw_models):
        label = f"models[{index}]"
        exact_keys(raw_model, {"model_id", "model_split", "policies"},
                   {"model_id", "model_split", "policies"}, label)
        model_id = raw_model["model_id"]
        if not isinstance(model_id, str) or not ID_RE.fullmatch(model_id):
            fail(f"{label}.model_id must be a bounded identifier")
        if model_id in seen_model_ids:
            fail(f"{label}.model_id is duplicated")
        seen_model_ids.add(model_id)
        split = raw_model["model_split"]
        if not isinstance(split, str) or split not in MODEL_SPLITS:
            fail(f"{label}.model_split is unsupported")
        raw_policies = raw_model["policies"]
        if not isinstance(raw_policies, dict):
            fail(f"{label}.policies must be an object")
        unknown_keys = set(raw_policies) - {entry["combo_id"] for entry in opponent_range}
        if unknown_keys:
            fail(f"{label}.policies has unknown combo IDs: {sorted(unknown_keys)}")
        missing = positive_ids - set(raw_policies)
        if missing:
            fail(f"{label}.policies is missing positive-weight combos: {sorted(missing)}")
        policies: dict[str, dict[str, Fraction]] = {}
        for combo_id, raw_policy in raw_policies.items():
            policy = parse_policy(raw_policy, f"{label}.policies.{combo_id}")
            if combo_id in positive_ids:
                policies[combo_id] = policy
        aggregate = {
            action: sum(
                (
                    entry["normalized_positive_weight"] *
                    policies[entry["combo_id"]][action]
                    for entry in positive_opponents
                ),
                ZERO,
            )
            for action in RESPONSE_ACTIONS
        }
        if sum(aggregate.values(), ZERO) != ONE:
            fail(f"{label} aggregate response frequencies must sum to one")
        models.append({
            "model_id": model_id,
            "model_split": split,
            "policies": policies,
            "aggregate_response": aggregate,
        })
    nominal_models = [model for model in models if model["model_split"] == "nominal"]
    if len(nominal_models) != 1:
        fail("models must contain exactly one nominal model")
    compatible_set = [model for model in models
                      if model["model_split"] in {"nominal", "compatible"}]
    nominal_fold = nominal_models[0]["aggregate_response"]["fold"]
    for model in compatible_set:
        if abs(model["aggregate_response"]["fold"] - nominal_fold) > aggregate_tolerance:
            fail(
                "nominal and compatible models must have equal aggregate fold "
                f"frequency within tolerance (model {model['model_id']})"
            )

    context_canonical = {
        "schema": "pe-population-plo4-blocker-sensitivity-context/v1",
        "variant": "plo4",
        "hand_card_count": 4,
        "board": [RANKS[card % 13] + SUITS[card // 13] for card in board],
        "dead": [RANKS[card % 13] + SUITS[card // 13] for card in dead],
        "hero_range": [
            {
                "combo_id": entry["combo_id"],
                "cards": [RANKS[card % 13] + SUITS[card // 13] for card in entry["cards"]],
                "weight": str(entry["weight"]),
            }
            for entry in hero_range
        ],
        "opponent_range": [
            {
                "combo_id": entry["combo_id"],
                "cards": [RANKS[card % 13] + SUITS[card // 13] for card in entry["cards"]],
                "weight": str(entry["weight"]),
            }
            for entry in opponent_range
        ],
        "actions": actions,
        "response_actions": list(RESPONSE_ACTIONS),
        "pot": str(pot),
        "stack": str(stack),
        "rake": str(rake),
        "hero_reach": str(hero_reach),
        "tie_tolerance": str(tie_tolerance),
        "aggregate_tolerance": str(aggregate_tolerance),
    }
    model_set_canonical = {
        "schema": "pe-population-plo4-blocker-sensitivity-models/v1",
        "context_sha256": canonical_digest(context_canonical),
        "models": [
            {
                "model_id": model["model_id"],
                "model_split": model["model_split"],
                "policies": {
                    combo_id: {action: str(probability)
                               for action, probability in policy.items()}
                    for combo_id, policy in sorted(model["policies"].items())
                },
            }
            for model in models
        ],
    }

    return {
        "campaign_id": campaign_id,
        "variant": "plo4",
        "hand_card_count": 4,
        "board": board,
        "dead": dead,
        "hero_range": hero_range,
        "opponent_range": opponent_range,
        "positive_opponents": positive_opponents,
        "actions": actions,
        "bet_amounts": bet_amounts,
        "response_actions": list(RESPONSE_ACTIONS),
        "pot": pot,
        "stack": stack,
        "rake": rake,
        "effective_pot": pot - rake,
        "hero_reach": hero_reach,
        "tie_tolerance": tie_tolerance,
        "aggregate_tolerance": aggregate_tolerance,
        "models": models,
        "nominal_model_id": nominal_models[0]["model_id"],
        "context_sha256": canonical_digest(context_canonical),
        "model_set_sha256": canonical_digest(model_set_canonical),
        "context_canonical": context_canonical,
    }


def read_campaign(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read campaign: {error}")
    return parse_campaign(value, raw), raw


def conditional_masses(hero_cards: tuple[int, ...],
                       opponent_entries: list[dict[str, Any]],
                       response_actions: tuple[str, ...] = RESPONSE_ACTIONS
                       ) -> dict[str, Any]:
    """Exact hero-conditioned compatible action masses and blocker facts."""
    if set(response_actions) != set(RESPONSE_ACTIONS):
        fail("conditional_masses supports fold, call and raise response actions")
    hero_mask = cards_mask(hero_cards)
    reference_mass = ZERO
    compatible_mass = ZERO
    blocked: list[dict[str, Any]] = []
    masses = {action: ZERO for action in RESPONSE_ACTIONS}
    compatible_count = 0
    for entry in opponent_entries:
        weight = entry["weight"]
        if weight <= ZERO:
            continue
        reference_mass += weight
        shared_mask = entry["mask"] & hero_mask
        if shared_mask:
            shared = sum(1 for card in hero_cards if shared_mask & (1 << card))
            blocked.append({
                "combo_id": entry["combo_id"],
                "shared_card_count": shared,
            })
            continue
        compatible_count += 1
        compatible_mass += weight
        policy = entry["policy"]
        for action in RESPONSE_ACTIONS:
            masses[action] += weight * policy[action]
    if reference_mass <= ZERO:
        fail("conditional masses require positive reference range mass")
    classification = "ok" if compatible_mass > ZERO else "zero_compatible_mass"
    probabilities = {
        action: (masses[action] / compatible_mass if compatible_mass > ZERO else None)
        for action in RESPONSE_ACTIONS
    }
    structural_flags = []
    if blocked:
        structural_flags.append("intersects_range")
    if compatible_mass == ZERO:
        structural_flags.append("removes_all_positive_reach")
    return {
        "classification": classification,
        "structural_blocker_flags": structural_flags,
        "blocked_combos": blocked,
        "blocked_positive_combo_count": len(blocked),
        "compatible_positive_combo_count": compatible_count,
        "reference_mass": reference_mass,
        "compatible_mass": compatible_mass,
        "response_mass": masses,
        "response_probability": probabilities,
    }


def outcome_for(hero_rank: tuple[int, ...], opponent_rank: tuple[int, ...]) -> str:
    if hero_rank > opponent_rank:
        return "win"
    if hero_rank < opponent_rank:
        return "lose"
    return "tie"


def choose_action(action_ev: dict[str, Fraction | None], actions: list[str],
                  tolerance: Fraction) -> tuple[str, Fraction, bool]:
    if any(action_ev[action] is None for action in actions):
        fail("cannot choose an action with an unavailable action EV")
    values = [action_ev[action] for action in actions]
    assert all(value is not None for value in values)
    best = max(value for value in values if value is not None)
    tied = [
        action for action in actions
        if action_ev[action] is not None and
        best - action_ev[action] <= tolerance  # type: ignore[operator]
    ]
    return tied[0], best, len(tied) > 1


def nearest_rank_quantile(values: list[Fraction], numerator: int,
                          denominator: int) -> Fraction | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, (numerator * len(ordered) + denominator - 1) // denominator)
    return ordered[min(rank - 1, len(ordered) - 1)]


def to_json(value: Any) -> Any:
    if isinstance(value, Fraction):
        return float(value)
    if isinstance(value, dict):
        return {key: to_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [to_json(item) for item in value]
    if isinstance(value, tuple):
        return [to_json(item) for item in value]
    return value


def evaluate_exact(campaign: dict[str, Any]) -> dict[str, Any]:
    board = campaign["board"]
    hero_range = campaign["hero_range"]
    positive_opponents = campaign["positive_opponents"]
    actions = campaign["actions"]
    bet_amounts = campaign["bet_amounts"]
    pot = campaign["pot"]
    rake = campaign["rake"]
    effective_pot = campaign["effective_pot"]
    hero_reach = campaign["hero_reach"]
    tie_tolerance = campaign["tie_tolerance"]
    models = campaign["models"]
    nominal_id = campaign["nominal_model_id"]

    def check_payoff(outcome: str) -> Fraction:
        if outcome == "win":
            return effective_pot
        if outcome == "tie":
            return effective_pot / 2
        return ZERO

    def call_payoff(outcome: str, bet: Fraction) -> Fraction:
        if outcome == "win":
            return effective_pot + bet
        if outcome == "tie":
            return effective_pot / 2
        return -bet

    pairwise_rows = []
    for hero in hero_range:
        for opponent in positive_opponents:
            outcome = outcome_for(hero["rank"], opponent["rank"])
            shared = len(set(hero["cards"]) & set(opponent["cards"]))
            pairwise_rows.append({
                "hero_combo_id": hero["combo_id"],
                "opponent_combo_id": opponent["combo_id"],
                "shared_card_count": shared,
                "compatible": shared == 0,
                "hero_rank": list(hero["rank"]),
                "opponent_rank": list(opponent["rank"]),
                "outcome": outcome,
                "check_payoff": check_payoff(outcome),
                "call_payoff_by_action": {
                    action: call_payoff(outcome, bet)
                    for action, bet in zip(actions[1:], bet_amounts)
                },
                "fold_payoff": effective_pot,
                "raise_fold_payoff_by_action": {
                    action: -bet for action, bet in zip(actions[1:], bet_amounts)
                },
            })
    pairwise_lookup = {
        (row["hero_combo_id"], row["opponent_combo_id"]): row
        for row in pairwise_rows
    }

    nominal_model = next(model for model in models if model["model_id"] == nominal_id)
    nominal_aggregate = nominal_model["aggregate_response"]

    def blocker_blind_estimates(hero: dict[str, Any],
                                aggregate: dict[str, Fraction]
                                ) -> dict[str, Fraction]:
        check_estimate = ZERO
        call_average = {action: ZERO for action in actions[1:]}
        for opponent in positive_opponents:
            row = pairwise_lookup[(hero["combo_id"], opponent["combo_id"])]
            weight = opponent["normalized_positive_weight"]
            check_estimate += weight * row["check_payoff"]
            for action, bet in zip(actions[1:], bet_amounts):
                call_average[action] += weight * call_payoff_for_pair(
                    row["outcome"], bet,
                )
        estimates = {actions[0]: check_estimate}
        for action, bet in zip(actions[1:], bet_amounts):
            estimates[action] = (
                aggregate["fold"] * effective_pot +
                aggregate["call"] * call_average[action] +
                aggregate["raise"] * (-bet)
            )
        return estimates

    def call_payoff_for_pair(outcome: str, bet: Fraction) -> Fraction:
        if outcome == "win":
            return effective_pot + bet
        if outcome == "tie":
            return effective_pot / 2
        return -bet

    models_report_internal: list[dict[str, Any]] = []
    for model in models:
        aggregate = model["aggregate_response"]
        policies = model["policies"]
        fold_entries = []
        fold_values = []
        fold_weights = []
        for entry in positive_opponents:
            fold_probability = policies[entry["combo_id"]]["fold"]
            fold_entries.append({
                "combo_id": entry["combo_id"],
                "range_weight": entry["weight"],
                "normalized_weight": entry["normalized_positive_weight"],
                "fold_probability": fold_probability,
            })
            fold_values.append(fold_probability)
            fold_weights.append(entry["normalized_positive_weight"])
        weighted_mean = sum(
            (weight * value for weight, value in zip(fold_weights, fold_values)),
            ZERO,
        )
        mean_abs_deviation = sum(
            (weight * abs(value - weighted_mean)
             for weight, value in zip(fold_weights, fold_values)),
            ZERO,
        )
        zero_count = sum(value == ZERO for value in fold_values)
        one_count = sum(value == ONE for value in fold_values)
        low_tail_count = sum(value <= Fraction(1, 10) for value in fold_values)
        high_tail_count = sum(value >= Fraction(9, 10) for value in fold_values)
        low_tail_weight = sum(
            (weight for weight, value in zip(fold_weights, fold_values)
             if value <= Fraction(1, 10)), ZERO,
        )
        high_tail_weight = sum(
            (weight for weight, value in zip(fold_weights, fold_values)
             if value >= Fraction(9, 10)), ZERO,
        )
        dispersion = {
            "fold_probabilities": fold_entries,
            "fold_min": min(fold_values),
            "fold_max": max(fold_values),
            "fold_range": max(fold_values) - min(fold_values),
            "fold_weighted_mean": weighted_mean,
            "fold_unweighted_mean": sum(fold_values, ZERO) / len(fold_values),
            "fold_weighted_mean_absolute_deviation": mean_abs_deviation,
            "fold_q10": nearest_rank_quantile(fold_values, 1, 10),
            "fold_q90": nearest_rank_quantile(fold_values, 9, 10),
            "fold_zero_count": zero_count,
            "fold_one_count": one_count,
            "fold_tail_le_0_1_count": low_tail_count,
            "fold_tail_ge_0_9_count": high_tail_count,
            "fold_tail_le_0_1_weighted_mass": low_tail_weight,
            "fold_tail_ge_0_9_weighted_mass": high_tail_weight,
        }

        hero_rows_internal: list[dict[str, Any]] = []
        for hero in hero_range:
            entries = []
            for opponent in positive_opponents:
                entries.append({
                    **opponent,
                    "policy": policies[opponent["combo_id"]],
                })
            blocker_facts = conditional_masses(hero["cards"], entries)
            compatible_entries = [
                entry for entry in entries
                if not (entry["mask"] & cards_mask(hero["cards"]))
            ]
            compatible_mass = blocker_facts["compatible_mass"]
            action_ev: dict[str, Fraction | None] = {action: None for action in actions}
            if compatible_mass > ZERO:
                check_value = ZERO
                bet_values = {action: ZERO for action in actions[1:]}
                for entry in compatible_entries:
                    weight = entry["weight"]
                    row = pairwise_lookup[(hero["combo_id"], entry["combo_id"])]
                    outcome = row["outcome"]
                    check_value += weight * check_payoff(outcome)
                    policy = entry["policy"]
                    for action, bet in zip(actions[1:], bet_amounts):
                        bet_values[action] += weight * (
                            policy["fold"] * effective_pot +
                            policy["call"] * call_payoff(outcome, bet) +
                            policy["raise"] * (-bet)
                        )
                action_ev[actions[0]] = check_value / compatible_mass
                for action in actions[1:]:
                    action_ev[action] = bet_values[action] / compatible_mass
            estimates = blocker_blind_estimates(hero, aggregate)
            fixed_estimates = blocker_blind_estimates(hero, nominal_aggregate)
            row: dict[str, Any] = {
                "row_id": hero["combo_id"],
                "cards": hero["cards"],
                "hero_normalized_weight": hero["normalized_weight"],
                "hero_reach": hero_reach,
                "row_weight": hero["normalized_weight"] * hero_reach,
                "classification": blocker_facts["classification"],
                "structural_blocker_flags": blocker_facts["structural_blocker_flags"],
                "blocked_combos": blocker_facts["blocked_combos"],
                "reference_mass": blocker_facts["reference_mass"],
                "compatible_mass": compatible_mass,
                "response_mass": blocker_facts["response_mass"],
                "response_probability": blocker_facts["response_probability"],
                "action_ev": action_ev,
                "blocker_blind_estimates": estimates,
                "fixed_nominal_blocker_blind_estimates": fixed_estimates,
            }
            if compatible_mass == ZERO:
                row.update({
                    "full_info_choice": None,
                    "full_info_ev": None,
                    "full_info_tied": None,
                    "candidate_choice": None,
                    "candidate_ev_actual": None,
                    "candidate_estimated_choice": None,
                    "candidate_estimated_ev": None,
                    "fixed_nominal_choice": None,
                    "fixed_nominal_candidate_ev": None,
                    "signed_candidate_minus_full_info_ev": None,
                    "policy_loss": None,
                    "policy_loss_within_tie_tolerance": None,
                    "decision_flip": None,
                    "fixed_policy_loss": None,
                    "fixed_decision_flip": None,
                    "full_info_flip_vs_nominal": None,
                    "action_ev_change_vs_nominal": {
                        action: None for action in actions
                    },
                })
                hero_rows_internal.append(row)
                continue
            full_choice, full_ev, full_tied = choose_action(
                action_ev, actions, tie_tolerance,
            )
            candidate_choice, candidate_estimated_ev, _ = choose_action(
                estimates, actions, tie_tolerance,
            )
            fixed_choice, _, _ = choose_action(
                fixed_estimates, actions, tie_tolerance,
            )
            candidate_actual = action_ev[candidate_choice]
            fixed_actual = action_ev[fixed_choice]
            assert candidate_actual is not None and fixed_actual is not None
            policy_loss = full_ev - candidate_actual
            if policy_loss < ZERO:
                fail("exact policy loss must not be negative")
            fixed_loss = full_ev - fixed_actual
            if fixed_loss < ZERO:
                fail("exact fixed-policy loss must not be negative")
            row.update({
                "full_info_choice": full_choice,
                "full_info_ev": full_ev,
                "full_info_tied": full_tied,
                "candidate_choice": candidate_choice,
                "candidate_ev_actual": candidate_actual,
                "candidate_estimated_choice": candidate_choice,
                "candidate_estimated_ev": candidate_estimated_ev,
                "fixed_nominal_choice": fixed_choice,
                "fixed_nominal_candidate_ev": fixed_actual,
                "signed_candidate_minus_full_info_ev": candidate_actual - full_ev,
                "policy_loss": policy_loss,
                "policy_loss_within_tie_tolerance": policy_loss <= tie_tolerance,
                "decision_flip": (
                    candidate_choice != full_choice and
                    policy_loss > tie_tolerance
                ),
                "fixed_policy_loss": fixed_loss,
                "fixed_decision_flip": (
                    fixed_choice != full_choice and fixed_loss > tie_tolerance
                ),
                "action_ev_change_vs_nominal": None,
            })
            hero_rows_internal.append(row)

        covered_rows = [
            row for row in hero_rows_internal if row["classification"] == "ok"
        ]
        total_weight = sum((row["row_weight"] for row in hero_rows_internal), ZERO)
        covered_weight = sum((row["row_weight"] for row in covered_rows), ZERO)

        def weighted_mean(rows: list[dict[str, Any]],
                          getter: Any) -> Fraction | None:
            if not rows:
                return None
            total = sum((row["row_weight"] for row in rows), ZERO)
            if total <= ZERO:
                return None
            return sum((row["row_weight"] * getter(row) for row in rows), ZERO) / total

        candidate_ev = weighted_mean(covered_rows, lambda row: row["candidate_ev_actual"])
        full_info_ev = weighted_mean(covered_rows, lambda row: row["full_info_ev"])
        fixed_ev = weighted_mean(covered_rows, lambda row: row["fixed_nominal_candidate_ev"])
        policy_loss = (
            full_info_ev - candidate_ev
            if full_info_ev is not None and candidate_ev is not None else None
        )
        fixed_loss = (
            full_info_ev - fixed_ev
            if full_info_ev is not None and fixed_ev is not None else None
        )
        relative_loss: Fraction | None
        if policy_loss is None:
            relative_loss = None
        elif policy_loss == ZERO:
            relative_loss = ZERO
        elif full_info_ev is not None and abs(full_info_ev) > tie_tolerance:
            relative_loss = policy_loss / abs(full_info_ev)
        else:
            relative_loss = None
        flip_rate = weighted_mean(
            covered_rows, lambda row: ONE if row["decision_flip"] else ZERO,
        )
        fixed_flip_rate = weighted_mean(
            covered_rows, lambda row: ONE if row["fixed_decision_flip"] else ZERO,
        )
        summary = {
            "coverage_weight": covered_weight / total_weight if total_weight > ZERO else None,
            "covered_hero_count": len(covered_rows),
            "total_hero_count": len(hero_rows_internal),
            "weighted_candidate_ev": candidate_ev,
            "weighted_full_info_ev": full_info_ev,
            "weighted_signed_candidate_minus_full_info_ev": (
                candidate_ev - full_info_ev
                if candidate_ev is not None and full_info_ev is not None else None
            ),
            "weighted_policy_loss": policy_loss,
            "weighted_relative_policy_loss": relative_loss,
            "weighted_fixed_nominal_candidate_ev": fixed_ev,
            "weighted_fixed_nominal_policy_loss": fixed_loss,
            "decision_flip_count": sum(
                1 for row in covered_rows if row["decision_flip"]
            ),
            "weighted_decision_flip_rate": flip_rate,
            "full_info_tie_count": sum(
                1 for row in covered_rows if row["full_info_tied"]
            ),
            "fixed_nominal_decision_flip_count": sum(
                1 for row in covered_rows if row["fixed_decision_flip"]
            ),
            "weighted_fixed_nominal_decision_flip_rate": fixed_flip_rate,
        }
        models_report_internal.append({
            "model_id": model["model_id"],
            "model_split": model["model_split"],
            "aggregate_response_frequencies": aggregate,
            "aggregate_fold_frequency": aggregate["fold"],
            "per_combo_fold_dispersion": dispersion,
            "hero_rows": hero_rows_internal,
            "policy_summary": summary,
        })

    # Fill action-EV changes against the nominal model for the same hero combo.
    nominal_model_report = next(
        model for model in models_report_internal if model["model_id"] == nominal_id
    )
    nominal_rows_by_id = {
        row["row_id"]: row for row in nominal_model_report["hero_rows"]
    }
    for model_report in models_report_internal:
        for row in model_report["hero_rows"]:
            nominal_row = nominal_rows_by_id[row["row_id"]]
            if row["classification"] != "ok" or nominal_row["classification"] != "ok":
                row["action_ev_change_vs_nominal"] = {
                    action: None for action in actions
                }
            else:
                row["action_ev_change_vs_nominal"] = {
                    action: (
                        row["action_ev"][action] - nominal_row["action_ev"][action]
                        if row["action_ev"][action] is not None and
                        nominal_row["action_ev"][action] is not None else None
                    )
                    for action in actions
                }

    # Full-info decision flips against the nominal model, with tie tolerance.
    for model_report in models_report_internal:
        flip_rows = []
        for row in model_report["hero_rows"]:
            nominal_row = nominal_rows_by_id[row["row_id"]]
            nominal_choice = nominal_row["full_info_choice"]
            if (row["classification"] != "ok" or nominal_choice is None or
                    row["full_info_choice"] is None):
                row["full_info_flip_vs_nominal"] = None
                continue
            nominal_choice_ev = row["action_ev"].get(nominal_choice)
            if nominal_choice_ev is None or row["full_info_ev"] is None:
                row["full_info_flip_vs_nominal"] = None
                continue
            flip = (
                row["full_info_choice"] != nominal_choice and
                row["full_info_ev"] - nominal_choice_ev > tie_tolerance
            )
            row["full_info_flip_vs_nominal"] = flip
            if flip:
                flip_rows.append(row)
        covered = [
            row for row in model_report["hero_rows"]
            if row["full_info_flip_vs_nominal"] is not None
        ]
        total = sum((row["row_weight"] for row in covered), ZERO)
        weighted = (
            sum((row["row_weight"] for row in flip_rows), ZERO) / total
            if total > ZERO else None
        )
        model_report["policy_summary"].update({
            "full_info_flip_vs_nominal_count": len(flip_rows),
            "weighted_full_info_flip_vs_nominal_rate": weighted,
        })

    compatible_model_reports = [
        model for model in models_report_internal
        if model["model_split"] in {"nominal", "compatible"}
    ]
    nominal_report = next(
        model for model in compatible_model_reports
        if model["model_id"] == nominal_id
    )

    def worst_case(metric: str, choose_max: bool) -> dict[str, Any]:
        candidates = [
            (model["model_id"], model["policy_summary"][metric])
            for model in compatible_model_reports
            if model["policy_summary"][metric] is not None
        ]
        if not candidates:
            return {"model_id": None, "value": None}
        key = (lambda item: item[1])
        selected = max(candidates, key=key) if choose_max else min(candidates, key=key)
        return {"model_id": selected[0], "value": selected[1]}

    relative_candidates = [
        (model["model_id"], model["policy_summary"]["weighted_relative_policy_loss"])
        for model in compatible_model_reports
        if model["policy_summary"]["weighted_relative_policy_loss"] is not None
    ]
    if relative_candidates:
        worst_relative = max(relative_candidates, key=lambda item: item[1])
    else:
        worst_relative = (None, None)

    fixed_evaluations = {
        model["model_id"]: {
            "weighted_fixed_nominal_candidate_ev":
                model["policy_summary"]["weighted_fixed_nominal_candidate_ev"],
            "weighted_fixed_nominal_policy_loss":
                model["policy_summary"]["weighted_fixed_nominal_policy_loss"],
            "weighted_fixed_nominal_decision_flip_rate":
                model["policy_summary"]["weighted_fixed_nominal_decision_flip_rate"],
        }
        for model in compatible_model_reports
    }
    choices_by_model = {
        model["model_id"]: {
            row["row_id"]: row["candidate_choice"]
            for row in model["hero_rows"]
        }
        for model in compatible_model_reports
    }
    fixed_nominal_choices = {
        row["row_id"]: row["fixed_nominal_choice"]
        for row in nominal_report["hero_rows"]
    }
    # All numeric fields are converted exactly once at the report boundary.

    # Public hero rows expose only card text and numbers; convert internal cards.
    for model_report in models_report_internal:
        for row in model_report["hero_rows"]:
            row["cards"] = "".join(
                RANKS[card % 13] + SUITS[card // 13] for card in row["cards"]
            )

    report = {
        "schema": REPORT_SCHEMA,
        "campaign_id": campaign["campaign_id"],
        "campaign_sha256": None,
        "variant": "plo4",
        "hand_card_count": 4,
        "board": "".join(RANKS[card % 13] + SUITS[card // 13] for card in board),
        "dead": "".join(RANKS[card % 13] + SUITS[card // 13] for card in campaign["dead"]),
        "pot": pot,
        "stack": campaign["stack"],
        "rake": rake,
        "effective_pot": effective_pot,
        "hero_reach": hero_reach,
        "actions": actions,
        "response_actions": campaign["response_actions"],
        "tie_tolerance": tie_tolerance,
        "aggregate_tolerance": campaign["aggregate_tolerance"],
        "context_sha256": campaign["context_sha256"],
        "model_set_sha256": campaign["model_set_sha256"],
        "hero_range": [
            {
                "combo_id": entry["combo_id"],
                "cards": "".join(
                    RANKS[card % 13] + SUITS[card // 13] for card in entry["cards"]
                ),
                "weight": entry["weight"],
                "normalized_weight": entry["normalized_weight"],
            }
            for entry in hero_range
        ],
        "opponent_range": [
            {
                "combo_id": entry["combo_id"],
                "cards": "".join(
                    RANKS[card % 13] + SUITS[card // 13] for card in entry["cards"]
                ),
                "weight": entry["weight"],
                "normalized_positive_weight": entry["normalized_positive_weight"],
            }
            for entry in campaign["opponent_range"]
        ],
        "pairwise_showdown_oracle": pairwise_rows,
        "models": models_report_internal,
        "model_comparison": {
            "nominal_model_id": nominal_id,
            "declared_compatible_model_ids": [
                model["model_id"] for model in compatible_model_reports
            ],
            "aggregate_fold_frequency_by_model": {
                model["model_id"]: model["aggregate_fold_frequency"]
                for model in compatible_model_reports
            },
            "aggregate_fold_frequency_equal": True,
            "nominal": {
                "model_id": nominal_id,
                "weighted_candidate_ev":
                    nominal_report["policy_summary"]["weighted_candidate_ev"],
                "weighted_full_info_ev":
                    nominal_report["policy_summary"]["weighted_full_info_ev"],
                "weighted_policy_loss":
                    nominal_report["policy_summary"]["weighted_policy_loss"],
                "weighted_relative_policy_loss":
                    nominal_report["policy_summary"]["weighted_relative_policy_loss"],
                "weighted_decision_flip_rate":
                    nominal_report["policy_summary"]["weighted_decision_flip_rate"],
            },
            "worst_case": {
                "candidate_ev": worst_case("weighted_candidate_ev", False),
                "full_info_ev": worst_case("weighted_full_info_ev", False),
                "policy_loss": worst_case("weighted_policy_loss", True),
                "relative_policy_loss": {
                    "model_id": worst_relative[0],
                    "value": worst_relative[1],
                },
            },
            "fixed_models_separately_from_adaptation": True,
            "fixed_nominal_candidate_choices": fixed_nominal_choices,
            "fixed_nominal_evaluations_by_model": fixed_evaluations,
            "bounded_adaptation": {
                "description": (
                    "candidate actions use each model's declared aggregate "
                    "response frequencies and the full blocker-blind opponent range"
                ),
                "uses_aggregate_response_frequencies": True,
                "uses_per_combo_response_policies": False,
                "uses_hero_blocker_removal": False,
                "uses_hidden_opponent_combo": False,
                "feature_exclusions": [
                    "per-combo fold/call/raise policies",
                    "hero-conditioned compatible range removal",
                    "fold-conditioned blockers",
                ],
                "candidate_choices_by_model": choices_by_model,
            },
        },
        "validation": {
            "aggregate_fold_frequency_equal": True,
            "aggregate_fold_frequency_tolerance": campaign["aggregate_tolerance"],
            "zero_compatible_mass_rows": sum(
                1 for model in models_report_internal
                for row in model["hero_rows"]
                if row["classification"] == "zero_compatible_mass"
            ),
            "unsupported_cases": [
                (
                    "all payoffs use the declared fixed PLO4 river board, pot, "
                    "simple initial-pot rake deduction, stack bet cap and fixed "
                    "hero-fold response to an opponent raise"
                ),
                (
                    "full-information-feature policy uses declared per-combo model "
                    "features and compatible showdown EVs, not the actual hidden "
                    "opponent combo"
                ),
                (
                    "aggregate fold frequency does not identify unique per-combo "
                    "response policies; compatible models are declared fixtures"
                ),
                (
                    "fixed models are evaluated separately from bounded aggregate "
                    "adaptation; no online update, tracker, ML or live assistance"
                ),
            ],
        },
        "scope": {
            "fixed_declared_plo4_river_context": True,
            "exact_rational_oracle": True,
            "per_combo_blocker_conditioned_masses": True,
            "equal_aggregate_fold_frequency_models": True,
            "per_combo_policies_not_identified": True,
            "fixed_models_and_bounded_adaptation_separate": True,
            "full_information_feature_policy_not_clairvoyant": True,
            "new_cfr_engine": False,
            "population_validity": False,
            "live_assistance": False,
            "global_strategy_improvement": False,
            "odd_chip_rounding": False,
            "simple_initial_pot_rake": True,
            "hero_folds_to_raise": True,
        },
    }
    return report


def evaluate(campaign: dict[str, Any]) -> dict[str, Any]:
    return to_json(evaluate_exact(campaign))


def run_campaign(path: Path) -> dict[str, Any]:
    campaign, raw = read_campaign(path)
    report = evaluate(campaign)
    report["campaign_sha256"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = run_campaign(args.campaign.resolve())
        rendered = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            if output == args.campaign.resolve():
                fail("report output must not overwrite the campaign")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except CampaignError as error:
        print(f"plo4 blocker sensitivity: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
