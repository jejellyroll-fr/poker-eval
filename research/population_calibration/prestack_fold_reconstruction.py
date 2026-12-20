#!/usr/bin/env python3
"""Fold-conditioned pre-stack-off range reconstruction for (#558).

This bounded offline adapter reconstructs continuing ranges and per-hand root
reaches from declared pre-stack-off fold policies. It enumerates compatible
joint deals with real hole cards and a declared five-card board, so folded
cards remove blockers from the continuing ranges. Equal aggregate fold
frequencies with different hand composition produce different conditional
ranges and blocker-aware reach. Exact Hold'em showdown evaluation, main/side
pot accounting and ties produce the row action EVs, which can be passed to the
existing ``pe-population-root-rows`` domain comparison through
``root_policy_rows.py``.

The declared board is a fixed runout for the bounded exact oracle, not a full
preflop equity calculation. Values are declared fixtures; no population
validity, source authentication or global strategy improvement is claimed.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import re
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.population_calibration.root_policy_rows import (
    CampaignError as RowCampaignError,
)
from research.population_calibration.root_policy_rows import (
    run_campaign as run_root_policy_rows_campaign,
)
from research.strategic_constraints.nlhe_river_example import (
    seven_card_rank,
)

SCHEMA = "pe-population-prestack-fold-campaign/v1"
REPORT_SCHEMA = "pe-population-prestack-fold-report/v1"
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
RANKS = "23456789TJQKA"
SUITS = "cdhs"
ACTIONS = ("fold", "call")
POLICIES = ("baseline", "candidate")
MAX_FOLDERS = 4
MAX_CONTINUERS = 4
MAX_COMBOS_PER_PLAYER = 32
MAX_DEAL_COMBINATIONS = 250_000
TOLERANCE = 1e-9
ZERO = Fraction(0)
ONE = Fraction(1)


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


def exact_fraction(value: Any, label: str, *, minimum: Fraction | None = None,
                   maximum: Fraction | None = None,
                   positive: bool = False) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(f"{label} must be a finite number")
    if not math.isfinite(float(value)):
        fail(f"{label} must be a finite number")
    result = Fraction(str(value))
    if positive and result <= ZERO:
        fail(f"{label} must be positive")
    if (minimum is not None and result < minimum) or (
            maximum is not None and result > maximum):
        fail(f"{label} is outside its supported range")
    return result


def frac_text(value: Fraction) -> str:
    return f"{value.numerator}/{value.denominator}"


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def canonical_digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(value)).hexdigest()


def parse_card(value: Any, label: str) -> str:
    if (not isinstance(value, str) or len(value) != 2 or
            value[0] not in RANKS or value[1] not in SUITS):
        fail(f"{label} must use two-character rank/suit notation")
    return value


def parse_combo_id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not ID_RE.fullmatch(value):
        fail(f"{label} must be a bounded identifier")
    return value


def parse_player_id(value: Any, label: str, seen: set[str]) -> str:
    player_id = parse_combo_id(value, label)
    if player_id in seen:
        fail(f"{label} duplicates player id {player_id}")
    seen.add(player_id)
    return player_id


def parse_range(value: Any, label: str, board: set[str]) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_COMBOS_PER_PLAYER:
        fail(f"{label} must contain 1 to {MAX_COMBOS_PER_PLAYER} weighted combos")
    combos: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_cards: set[tuple[str, ...]] = set()
    for index, raw_combo in enumerate(value):
        combo_label = f"{label}[{index}]"
        exact_keys(raw_combo, {"combo_id", "cards", "weight"},
                   {"combo_id", "cards", "weight"}, combo_label)
        combo_id = parse_combo_id(raw_combo["combo_id"], f"{combo_label}.combo_id")
        if combo_id in seen_ids:
            fail(f"{combo_label}.combo_id is duplicated")
        seen_ids.add(combo_id)
        raw_cards = raw_combo["cards"]
        if not isinstance(raw_cards, list) or len(raw_cards) != 2:
            fail(f"{combo_label}.cards must contain exactly two Hold'em cards")
        cards = tuple(parse_card(card, f"{combo_label}.cards[{card_index}]")
                      for card_index, card in enumerate(raw_cards))
        if len(set(cards)) != len(cards):
            fail(f"{combo_label}.cards must be distinct")
        if set(cards) & board:
            fail(f"{combo_label}.cards overlap the declared board")
        canonical = tuple(sorted(cards))
        if canonical in seen_cards:
            fail(f"{combo_label} duplicates another combo with the same cards")
        seen_cards.add(canonical)
        weight = exact_fraction(raw_combo["weight"], f"{combo_label}.weight",
                                positive=True)
        combos.append({"combo_id": combo_id, "cards": cards, "weight": weight})
    total = sum((combo["weight"] for combo in combos), ZERO)
    for combo in combos:
        combo["normalized"] = combo["weight"] / total
    return combos


def parse_fold_policy(value: Any, combos: list[dict[str, Any]],
                      label: str) -> dict[str, dict[str, Fraction]]:
    exact_keys(value, set(POLICIES), set(POLICIES), label)
    combo_ids = {combo["combo_id"] for combo in combos}
    result: dict[str, dict[str, Fraction]] = {}
    for policy in POLICIES:
        raw = value[policy]
        if not isinstance(raw, dict) or set(raw) != combo_ids:
            fail(f"{label}.{policy} must cover exactly the declared combos")
        result[policy] = {
            combo_id: exact_fraction(raw[combo_id], f"{label}.{policy}.{combo_id}",
                                     minimum=ZERO, maximum=ONE)
            for combo_id in sorted(combo_ids)
        }
    return result


def parse_decision_policies(value: Any, hero_combos: list[dict[str, Any]],
                            label: str) -> dict[str, dict[str, dict[str, Fraction]]]:
    exact_keys(value, set(POLICIES), set(POLICIES), label)
    combo_ids = {combo["combo_id"] for combo in hero_combos}
    result: dict[str, dict[str, dict[str, Fraction]]] = {}
    for policy in POLICIES:
        raw = value[policy]
        if not isinstance(raw, dict) or set(raw) != combo_ids:
            fail(f"{label}.{policy} must cover exactly the hero combos")
        result[policy] = {}
        for combo_id in sorted(combo_ids):
            raw_distribution = raw[combo_id]
            if (not isinstance(raw_distribution, dict) or
                    set(raw_distribution) != set(ACTIONS)):
                fail(f"{label}.{policy}.{combo_id} must provide fold and call")
            distribution = {
                action: exact_fraction(
                    raw_distribution[action], f"{label}.{policy}.{combo_id}.{action}",
                    minimum=ZERO, maximum=ONE,
                )
                for action in ACTIONS
            }
            total = sum(distribution.values(), ZERO)
            if abs(total - ONE) > Fraction(1, 10**9):
                fail(f"{label}.{policy}.{combo_id} must be normalized")
            result[policy][combo_id] = distribution
    return result


def read_campaign(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read campaign: {error}")
    if not isinstance(value, dict):
        fail("campaign must be an object")
    required = {
        "schema", "campaign_id", "variant", "board", "folders", "continuers",
        "hero_id", "actions", "opportunity_mass", "hero_decision_policies",
    }
    exact_keys(value, required, required, "campaign")
    if value["schema"] != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    campaign_id = value["campaign_id"]
    if (not isinstance(campaign_id, str) or not campaign_id or
            len(campaign_id.encode("utf-8")) > 256 or
            any(ord(character) < 0x20 for character in campaign_id)):
        fail("campaign_id must be a bounded non-empty string")
    if value["variant"] != "holdem":
        fail("variant must be holdem")
    if value["actions"] != list(ACTIONS):
        fail("actions must be exactly fold then call")
    raw_board = value["board"]
    if not isinstance(raw_board, list) or len(raw_board) != 5:
        fail("board must contain exactly five cards")
    board = tuple(parse_card(card, f"board[{index}]")
                  for index, card in enumerate(raw_board))
    if len(set(board)) != 5:
        fail("board cards must be distinct")
    opportunity_mass = exact_fraction(value["opportunity_mass"], "opportunity_mass",
                                      positive=True)

    seen_player_ids: set[str] = set()
    raw_folders = value["folders"]
    if not isinstance(raw_folders, list) or not 1 <= len(raw_folders) <= MAX_FOLDERS:
        fail(f"folders must contain 1 to {MAX_FOLDERS} entries")
    folders: list[dict[str, Any]] = []
    for index, raw_player in enumerate(raw_folders):
        label = f"folders[{index}]"
        exact_keys(raw_player, {"player_id", "committed", "range", "fold_policy"},
                   {"player_id", "committed", "range", "fold_policy"}, label)
        player_id = parse_player_id(raw_player["player_id"], f"{label}.player_id",
                                    seen_player_ids)
        committed = exact_fraction(raw_player["committed"], f"{label}.committed",
                                   positive=True)
        combos = parse_range(raw_player["range"], f"{label}.range", set(board))
        fold_policy = parse_fold_policy(raw_player["fold_policy"], combos,
                                        f"{label}.fold_policy")
        folders.append({
            "player_id": player_id, "role": "folder", "committed": committed,
            "committed_before_decision": None, "combos": combos,
            "fold_policy": fold_policy,
        })

    raw_continuers = value["continuers"]
    if not isinstance(raw_continuers, list) or not 2 <= len(raw_continuers) <= MAX_CONTINUERS:
        fail(f"continuers must contain 2 to {MAX_CONTINUERS} entries")
    continuers: list[dict[str, Any]] = []
    for index, raw_player in enumerate(raw_continuers):
        label = f"continuers[{index}]"
        exact_keys(raw_player, {"player_id", "committed", "range"},
                   {"player_id", "committed", "range", "committed_before_decision"},
                   label)
        player_id = parse_player_id(raw_player["player_id"], f"{label}.player_id",
                                    seen_player_ids)
        committed = exact_fraction(raw_player["committed"], f"{label}.committed",
                                   positive=True)
        combos = parse_range(raw_player["range"], f"{label}.range", set(board))
        before = ZERO
        if "committed_before_decision" in raw_player:
            before = exact_fraction(raw_player["committed_before_decision"],
                                    f"{label}.committed_before_decision",
                                    minimum=ZERO, maximum=committed)
        continuers.append({
            "player_id": player_id, "role": "continuer", "committed": committed,
            "committed_before_decision": before, "combos": combos,
            "fold_policy": None,
        })

    hero_id = value["hero_id"]
    if not isinstance(hero_id, str) or hero_id not in {item["player_id"] for item in continuers}:
        fail("hero_id must identify one declared continuing player")
    hero = next(item for item in continuers if item["player_id"] == hero_id)
    if "committed_before_decision" not in value["continuers"][
            [item["player_id"] for item in continuers].index(hero_id)]:
        fail("hero must declare committed_before_decision")
    hero_policies = parse_decision_policies(
        value["hero_decision_policies"], hero["combos"], "hero_decision_policies")

    minimum_continuing_commitment = min(item["committed"] for item in continuers)
    for folder in folders:
        if folder["committed"] > minimum_continuing_commitment:
            fail("each folded commitment must not exceed the smallest continuing commitment")

    declared_fold_frequency: dict[str, dict[str, Fraction]] = {
        policy: {} for policy in POLICIES
    }
    for folder in folders:
        for policy in POLICIES:
            frequency = sum(
                (
                    combo["normalized"] *
                    folder["fold_policy"][policy][combo["combo_id"]]
                    for combo in folder["combos"]
                ),
                ZERO,
            )
            declared_fold_frequency[policy][folder["player_id"]] = frequency
        if abs(
            declared_fold_frequency["baseline"][folder["player_id"]] -
            declared_fold_frequency["candidate"][folder["player_id"]]
        ) > Fraction(1, 10**9):
            fail(
                "baseline and candidate policies must have equal declared aggregate "
                f"fold frequency for folder {folder['player_id']}"
            )

    all_players = folders + continuers
    total_combinations = 1
    for player in all_players:
        total_combinations *= len(player["combos"])
        if total_combinations > MAX_DEAL_COMBINATIONS:
            fail("declared ranges exceed the bounded joint-deal enumeration budget")

    actions = list(ACTIONS)
    context_canonical = {
        "schema": "pe-population-prestack-fold-context/v1",
        "variant": "holdem",
        "board": list(board),
        "actions": actions,
        "hero_id": hero_id,
        "players": [
            {
                "player_id": player["player_id"],
                "role": player["role"],
                "committed": frac_text(player["committed"]),
                "committed_before_decision": (
                    None if player["committed_before_decision"] is None
                    else frac_text(player["committed_before_decision"])
                ),
                "range": [
                    {
                        "combo_id": combo["combo_id"],
                        "cards": list(combo["cards"]),
                        "weight": frac_text(combo["weight"]),
                    }
                    for combo in player["combos"]
                ],
            }
            for player in all_players
        ],
    }
    policy_canonical = {}
    for policy in POLICIES:
        policy_canonical[policy] = {
            "schema": "pe-population-prestack-fold-policy/v1",
            "policy": policy,
            "folders": {
                folder["player_id"]: {
                    combo_id: frac_text(probability)
                    for combo_id, probability in folder["fold_policy"][policy].items()
                }
                for folder in folders
            },
            "hero_decision": {
                combo_id: {
                    action: frac_text(probability)
                    for action, probability in distribution.items()
                }
                for combo_id, distribution in hero_policies[policy].items()
            },
        }

    return ({
        "campaign_id": campaign_id,
        "variant": "holdem",
        "board": board,
        "folders": folders,
        "continuers": continuers,
        "all_players": all_players,
        "hero": hero,
        "actions": actions,
        "opportunity_mass": opportunity_mass,
        "hero_policies": hero_policies,
        "declared_fold_frequency": declared_fold_frequency,
        "context_sha256": canonical_digest(context_canonical),
        "legal_actions_sha256": canonical_digest(actions),
        "policy_sha256": {
            policy: canonical_digest(policy_canonical[policy])
            for policy in POLICIES
        },
        "context_canonical": context_canonical,
        "policy_canonical": policy_canonical,
    }, raw)


def pot_layers(players: list[dict[str, Any]]) -> list[dict[str, Any]]:
    levels = sorted({player["committed"] for player in players
                     if player["committed"] > ZERO})
    if not levels:
        fail("commitments must form a positive pot")
    layers: list[dict[str, Any]] = []
    previous = ZERO
    for level in levels:
        contributors = [player for player in players
                        if player["committed"] >= level]
        amount = (level - previous) * len(contributors)
        eligible = [player["player_id"] for player in contributors
                    if player["role"] == "continuer"]
        if not eligible:
            fail("pot layer has no eligible continuing player")
        layers.append({
            "from": previous, "to": level, "amount": amount, "eligible": eligible,
        })
        previous = level
    if sum((layer["amount"] for layer in layers), ZERO) <= ZERO:
        fail("commitments must form a positive pot")
    return layers


def settle_showdown(board: tuple[str, ...], combo_map: dict[str, dict[str, Any]],
                    players: list[dict[str, Any]],
                    layers: list[dict[str, Any]]) -> dict[str, Fraction]:
    ranks = {
        player["player_id"]: seven_card_rank(
            combo_map[player["player_id"]]["cards"], board,
        )
        for player in players if player["role"] == "continuer"
    }
    awards = {player["player_id"]: ZERO for player in players}
    for layer in layers:
        eligible = layer["eligible"]
        best = max(ranks[player_id] for player_id in eligible)
        winners = [player_id for player_id in eligible if ranks[player_id] == best]
        share = layer["amount"] / len(winners)
        for winner in winners:
            awards[winner] += share
    net = {
        player["player_id"]: awards[player["player_id"]] - player["committed"]
        for player in players
    }
    if sum(net.values(), ZERO) != ZERO:
        fail("showdown settlement violated pot conservation")
    return net


def enumerate_legal_deals(players: list[dict[str, Any]], board: tuple[str, ...]
                          ) -> list[tuple[dict[str, dict[str, Any]], Fraction]]:
    deals: list[tuple[dict[str, dict[str, Any]], Fraction]] = []
    for combination in itertools.product(
        *(player["combos"] for player in players)
    ):
        cards = [card for combo in combination for card in combo["cards"]]
        if len(set(cards + list(board))) != len(cards) + len(board):
            continue
        combo_map = {
            player["player_id"]: combo
            for player, combo in zip(players, combination)
        }
        weight = ONE
        for combo in combination:
            weight *= combo["normalized"]
        deals.append((combo_map, weight))
    return deals


def expected_action_values(campaign: dict[str, Any]) -> dict[str, Any]:
    board = campaign["board"]
    folders = campaign["folders"]
    continuers = campaign["continuers"]
    all_players = campaign["all_players"]
    hero = campaign["hero"]
    hero_id = hero["player_id"]
    opportunity_mass = campaign["opportunity_mass"]
    other_continuers = [player for player in continuers
                        if player["player_id"] != hero_id]
    layers = pot_layers(all_players)

    legal_deals = enumerate_legal_deals(all_players, board)
    legal_deal_mass = sum((weight for _, weight in legal_deals), ZERO)
    if legal_deal_mass <= ZERO:
        fail("declared ranges have no legal joint deal")
    continuer_deals = enumerate_legal_deals(continuers, board)
    continuer_legal_mass = sum((weight for _, weight in continuer_deals), ZERO)
    if continuer_legal_mass <= ZERO:
        fail("declared continuing ranges have no legal joint deal")

    hero_legal_weight: dict[str, Fraction] = {
        combo["combo_id"]: ZERO for combo in hero["combos"]
    }
    for combo_map, weight in legal_deals:
        hero_combo = combo_map[hero_id]
        hero_legal_weight[hero_combo["combo_id"]] += (
            weight / hero_combo["normalized"]
        )
    for combo in hero["combos"]:
        if hero_legal_weight[combo["combo_id"]] <= ZERO:
            fail(f"hero combo {combo['combo_id']} has no legal compatible deal")

    continuer_pair_masses: dict[str, dict[str, dict[str, Fraction]]] = {}
    for other in other_continuers:
        pair_masses: dict[str, dict[str, Fraction]] = {}
        for hero_combo in hero["combos"]:
            pair_masses[hero_combo["combo_id"]] = {}
            for other_combo in other["combos"]:
                mass = sum(
                    (
                        weight for combo_map, weight in continuer_deals
                        if combo_map[hero_id]["combo_id"] == hero_combo["combo_id"]
                        and combo_map[other["player_id"]]["combo_id"] ==
                        other_combo["combo_id"]
                    ),
                    ZERO,
                )
                pair_masses[hero_combo["combo_id"]][other_combo["combo_id"]] = (
                    mass / continuer_legal_mass
                )
        continuer_pair_masses[other["player_id"]] = pair_masses

    policies_report: dict[str, Any] = {}
    exact_policy_data: dict[str, Any] = {}
    for policy in POLICIES:
        event_deals: list[tuple[dict[str, dict[str, Any]], Fraction]] = []
        event_raw_mass = ZERO
        for combo_map, weight in legal_deals:
            fold_factor = ONE
            for folder in folders:
                combo_id = combo_map[folder["player_id"]]["combo_id"]
                fold_factor *= folder["fold_policy"][policy][combo_id]
            event_weight = weight * fold_factor
            if event_weight > ZERO:
                event_deals.append((combo_map, event_weight))
                event_raw_mass += event_weight
        if event_raw_mass <= ZERO:
            fail(f"declared fold event has zero probability under {policy} policy")
        event_probability = event_raw_mass / legal_deal_mass

        hero_event_weight = {
            combo["combo_id"]: ZERO for combo in hero["combos"]
        }
        for combo_map, event_weight in event_deals:
            hero_combo = combo_map[hero_id]
            hero_event_weight[hero_combo["combo_id"]] += (
                event_weight / hero_combo["normalized"]
            )
        hero_reach: dict[str, Fraction] = {}
        conditional_hero_weight: dict[str, Fraction] = {}
        for combo in hero["combos"]:
            combo_id = combo["combo_id"]
            reach = hero_event_weight[combo_id] / hero_legal_weight[combo_id]
            if reach < ZERO or reach > ONE:
                fail("reconstructed root reach is outside [0, 1]")
            hero_reach[combo_id] = reach
            conditional_hero_weight[combo_id] = (
                combo["normalized"] * hero_event_weight[combo_id] /
                event_raw_mass
            )
        if sum(conditional_hero_weight.values(), ZERO) != ONE:
            fail("conditional hero range does not sum to one")

        conditional_continuers: dict[str, list[dict[str, Any]]] = {}
        for continuer in continuers:
            entries = []
            for combo in continuer["combos"]:
                mass = sum(
                    (
                        event_weight for combo_map, event_weight in event_deals
                        if combo_map[continuer["player_id"]]["combo_id"] ==
                        combo["combo_id"]
                    ),
                    ZERO,
                )
                entries.append({
                    "combo_id": combo["combo_id"],
                    "declared_range_weight": float(combo["normalized"]),
                    "conditional_weight": float(mass / event_raw_mass),
                    "_exact": mass / event_raw_mass,
                })
            conditional_continuers[continuer["player_id"]] = entries

        pair_entries: list[dict[str, Any]] = []
        for other in other_continuers:
            for hero_combo in hero["combos"]:
                for other_combo in other["combos"]:
                    mass = sum(
                        (
                            event_weight for combo_map, event_weight in event_deals
                            if combo_map[hero_id]["combo_id"] == hero_combo["combo_id"]
                            and combo_map[other["player_id"]]["combo_id"] ==
                            other_combo["combo_id"]
                        ),
                        ZERO,
                    )
                    fold_mass = mass / event_raw_mass
                    naive_mass = continuer_pair_masses[other["player_id"]][
                        hero_combo["combo_id"]
                    ][other_combo["combo_id"]]
                    pair_entries.append({
                        "hero_row_id": hero_combo["combo_id"],
                        "opponent_player_id": other["player_id"],
                        "opponent_combo_id": other_combo["combo_id"],
                        "fold_conditioned_joint_mass": float(fold_mass),
                        "continuers_only_joint_mass": float(naive_mass),
                    })

        fold_ev = -hero["committed_before_decision"]
        showdown_components: list[dict[str, Any]] = []
        hero_action_ev: list[dict[str, Any]] = []
        call_values: dict[str, Fraction | None] = {}
        for hero_combo in hero["combos"]:
            combo_id = hero_combo["combo_id"]
            if hero_event_weight[combo_id] == ZERO:
                call_values[combo_id] = None
                hero_action_ev.append({
                    "row_id": combo_id,
                    "reachable": False,
                    "action_ev": {"fold": float(fold_ev), "call": None},
                })
                continue
            groups: dict[tuple[tuple[str, str], ...], Fraction] = {}
            for combo_map, event_weight in event_deals:
                if combo_map[hero_id]["combo_id"] != combo_id:
                    continue
                key = tuple(
                    (other["player_id"], combo_map[other["player_id"]]["combo_id"])
                    for other in other_continuers
                )
                probability = event_weight / (
                    hero_combo["normalized"] * hero_event_weight[combo_id]
                )
                groups[key] = groups.get(key, ZERO) + probability
            if sum(groups.values(), ZERO) != ONE:
                fail("conditional showdown distribution does not sum to one")
            call_ev = ZERO
            for key, probability in sorted(groups.items()):
                combo_map = {
                    hero_id: hero_combo,
                    **{
                        player_id: next(
                            combo for combo in next(
                                player for player in other_continuers
                                if player["player_id"] == player_id
                            )["combos"]
                            if combo["combo_id"] == combo_id_value
                        )
                        for player_id, combo_id_value in key
                    },
                }
                net = settle_showdown(board, combo_map, all_players, layers)
                hero_net = net[hero_id]
                call_ev += probability * hero_net
                showdown_components.append({
                    "hero_row_id": combo_id,
                    "other_combos": dict(key),
                    "conditional_mass": float(probability),
                    "hero_net_if_call": float(hero_net),
                })
            call_values[combo_id] = call_ev
            hero_action_ev.append({
                "row_id": combo_id,
                "reachable": True,
                "action_ev": {"fold": float(fold_ev), "call": float(call_ev)},
            })

        # Public report entries without internal exact Fraction sentinels.
        conditional_continuers_public = {
            player_id: [
                {key: value for key, value in entry.items() if key != "_exact"}
                for entry in entries
            ]
            for player_id, entries in conditional_continuers.items()
        }
        root_rows_report = []
        exact_root_rows = []
        for hero_combo in hero["combos"]:
            combo_id = hero_combo["combo_id"]
            reach = hero_reach[combo_id]
            root_mass = hero_combo["normalized"] * reach * opportunity_mass
            baseline_policy = campaign["hero_policies"]["baseline"][combo_id]
            candidate_policy = campaign["hero_policies"]["candidate"][combo_id]
            root_rows_report.append({
                "row_id": combo_id,
                "declared_range_weight": float(hero_combo["normalized"]),
                "conditional_weight": float(conditional_hero_weight[combo_id]),
                "root_reach": float(reach),
                "root_opportunity_mass": float(root_mass),
                "baseline_decision_policy": {
                    action: float(baseline_policy[action]) for action in ACTIONS
                },
                "candidate_decision_policy": {
                    action: float(candidate_policy[action]) for action in ACTIONS
                },
            })
            exact_root_rows.append({
                "combo_id": combo_id,
                "range_weight": hero_combo["normalized"],
                "reach": reach,
                "opportunity_mass": opportunity_mass,
                "fold_ev": fold_ev,
                "call_ev": call_values[combo_id],
            })

        policies_report[policy] = {
            "policy_sha256": campaign["policy_sha256"][policy],
            "declared_aggregate_fold_frequency": {
                folder["player_id"]: float(
                    campaign["declared_fold_frequency"][policy][folder["player_id"]]
                )
                for folder in folders
            },
            "event_raw_mass": float(event_raw_mass),
            "event_probability_over_legal_deals": float(event_probability),
            "conditional_continuers": conditional_continuers_public,
            "conditional_pair_masses": pair_entries,
            "hero_root_reach": root_rows_report,
            "hero_action_ev": hero_action_ev,
            "showdown_components": showdown_components,
        }
        exact_policy_data[policy] = {
            "event_raw_mass": event_raw_mass,
            "event_probability": event_probability,
            "hero_reach": hero_reach,
            "hero_conditional_weight": conditional_hero_weight,
            "conditional_continuers": conditional_continuers,
            "pair_entries": pair_entries,
            "fold_ev": fold_ev,
            "call_values": call_values,
            "exact_root_rows": exact_root_rows,
        }

    # Paired exact root comparison using each policy's reach and action EV.
    root_rows: list[dict[str, Any]] = []
    baseline_root_ev = ZERO
    candidate_root_ev = ZERO
    baseline_mass = ZERO
    candidate_mass = ZERO
    shared_action_ev: dict[str, dict[str, Fraction]] = {}
    for hero_combo in hero["combos"]:
        combo_id = hero_combo["combo_id"]
        weight = hero_combo["normalized"]
        baseline_row = next(
            row for row in exact_policy_data["baseline"]["exact_root_rows"]
            if row["combo_id"] == combo_id
        )
        candidate_row = next(
            row for row in exact_policy_data["candidate"]["exact_root_rows"]
            if row["combo_id"] == combo_id
        )
        fold_ev = exact_policy_data["baseline"]["fold_ev"]
        baseline_call = baseline_row["call_ev"]
        candidate_call = candidate_row["call_ev"]
        non_null_calls = [value for value in (baseline_call, candidate_call)
                          if value is not None]
        if not non_null_calls:
            fail(
                f"hero combo {combo_id} has no positive event reach under either "
                "policy; cannot build action EV"
            )
        chosen_call = non_null_calls[0]
        for value in non_null_calls[1:]:
            if value != chosen_call:
                fail(
                    "conditional action EV differs between baseline and candidate "
                    f"fold policies for hero combo {combo_id}; a single shared row "
                    "action EV cannot represent both"
                )
        shared_action_ev[combo_id] = {"fold": fold_ev, "call": chosen_call}

        def row_expected_ev(policy: str, call_value: Fraction | None,
                            combo_id: str = combo_id,
                            fold_ev: Fraction = fold_ev) -> Fraction:
            reach_value = exact_policy_data[policy]["hero_reach"][combo_id]
            if reach_value == ZERO:
                return ZERO
            distribution = campaign["hero_policies"][policy][combo_id]
            total = ZERO
            for action in ACTIONS:
                probability = distribution[action]
                if probability == ZERO:
                    continue
                value = fold_ev if action == "fold" else call_value
                if value is None:
                    fail(f"missing action EV for reachable {policy} row {combo_id}")
                total += probability * value
            return total

        baseline_row_ev = row_expected_ev("baseline", baseline_call)
        candidate_row_ev = row_expected_ev("candidate", candidate_call)
        baseline_row_mass = weight * baseline_row["reach"] * opportunity_mass
        candidate_row_mass = weight * candidate_row["reach"] * opportunity_mass
        baseline_root_ev += baseline_row_mass * baseline_row_ev
        candidate_root_ev += candidate_row_mass * candidate_row_ev
        baseline_mass += baseline_row_mass
        candidate_mass += candidate_row_mass
        root_rows.append({
            "row_id": combo_id,
            "range_weight": float(weight),
            "baseline_root_reach": float(baseline_row["reach"]),
            "candidate_root_reach": float(candidate_row["reach"]),
            "baseline_policy": {
                action: float(campaign["hero_policies"]["baseline"][combo_id][action])
                for action in ACTIONS
            },
            "candidate_policy": {
                action: float(campaign["hero_policies"]["candidate"][combo_id][action])
                for action in ACTIONS
            },
            "action_ev": {
                action: float(shared_action_ev[combo_id][action]) for action in ACTIONS
            },
            "baseline_row_root_ev": float(baseline_row_mass * baseline_row_ev),
            "candidate_row_root_ev": float(candidate_row_mass * candidate_row_ev),
        })

    return {
        "legal_deal_mass": legal_deal_mass,
        "continuer_legal_mass": continuer_legal_mass,
        "layers": layers,
        "policies": policies_report,
        "exact_policy_data": exact_policy_data,
        "shared_action_ev": shared_action_ev,
        "root_rows": root_rows,
        "baseline_root_ev": baseline_root_ev,
        "candidate_root_ev": candidate_root_ev,
        "baseline_mass": baseline_mass,
        "candidate_mass": candidate_mass,
    }


def run_with_domain(root_policy_evaluator: Path, campaign: dict[str, Any],
                    exact: dict[str, Any]) -> dict[str, Any]:
    evaluator = root_policy_evaluator.resolve()
    if not evaluator.is_file():
        fail(f"root-policy evaluator does not exist: {evaluator}")

    with tempfile.TemporaryDirectory(prefix="pe-prestack-fold-") as temporary:
        root = Path(temporary)
        evidence_objects = {
            "decision_context": campaign["context_canonical"],
            "range_reach": {
                "schema": "pe-population-prestack-fold-reach-evidence/v1",
                "baseline": {
                    row["row_id"]: row["root_reach"]
                    for row in exact["policies"]["baseline"]["hero_root_reach"]
                },
                "candidate": {
                    row["row_id"]: row["root_reach"]
                    for row in exact["policies"]["candidate"]["hero_root_reach"]
                },
            },
            "baseline_policy": {
                combo_id: {
                    action: float(distribution[action])
                    for action in ACTIONS
                }
                for combo_id, distribution in campaign["hero_policies"]["baseline"].items()
            },
            "candidate_policy": {
                combo_id: {
                    action: float(distribution[action])
                    for action in ACTIONS
                }
                for combo_id, distribution in campaign["hero_policies"]["candidate"].items()
            },
            "conditional_ev": {
                combo_id: {
                    action: float(exact["shared_action_ev"][combo_id][action])
                    for action in ACTIONS
                }
                for combo_id in sorted(exact["shared_action_ev"])
            },
        }
        sources = []
        for index, (role, obj) in enumerate(evidence_objects.items()):
            filename = f"{role}.json"
            payload = (
                json.dumps(obj, indent=2, sort_keys=True, allow_nan=False) + "\n"
            ).encode("utf-8")
            (root / filename).write_bytes(payload)
            digest = "sha256:" + hashlib.sha256(payload).hexdigest()
            sources.append({
                "id": f"source-{index}", "role": role, "path": filename,
                "sha256": digest,
            })
        source_ids = [source["id"] for source in sources]
        model_sha256 = canonical_digest({
            "schema": "pe-population-prestack-fold-model/v1",
            "context_sha256": campaign["context_sha256"],
            "baseline_policy_sha256": campaign["policy_sha256"]["baseline"],
            "candidate_policy_sha256": campaign["policy_sha256"]["candidate"],
        })
        rows = [
            {
                "row_id": row["row_id"],
                "range_weight": row["range_weight"],
                "baseline_root_reach": row["baseline_root_reach"],
                "candidate_root_reach": row["candidate_root_reach"],
                "baseline_policy": row["baseline_policy"],
                "candidate_policy": row["candidate_policy"],
                "action_ev": row["action_ev"],
                "source_ids": source_ids,
            }
            for row in exact["root_rows"]
        ]
        root_campaign = {
            "schema": "pe-population-root-impact-rows/v1",
            "campaign_id": campaign["campaign_id"] + "-root-policy",
            "context_sha256": campaign["context_sha256"],
            "legal_actions_sha256": campaign["legal_actions_sha256"],
            "uncertainty_multiplier": 1.0,
            "actions": campaign["actions"],
            "sources": sources,
            "scenarios": [
                {
                    "model_sha256": model_sha256,
                    "model_split": "in_domain",
                    "weight": 1.0,
                    "opportunity_mass": float(campaign["opportunity_mass"]),
                    "rows": rows,
                },
            ],
        }
        campaign_path = root / "root-policy-campaign.json"
        campaign_path.write_bytes(
            json.dumps(root_campaign, sort_keys=True, allow_nan=False).encode("utf-8")
        )
        try:
            result = run_root_policy_rows_campaign(campaign_path, evaluator)
        except RowCampaignError as error:
            fail(f"root-policy evaluator rejected reconstructed campaign: {error}")

    checks = (
        (result["baseline_nominal_root_ev"], float(exact["baseline_root_ev"])),
        (result["candidate_nominal_root_ev"], float(exact["candidate_root_ev"])),
        (result["nominal_delta_root_ev"],
         float(exact["candidate_root_ev"] - exact["baseline_root_ev"])),
        (result["baseline_root_opportunity_mass"], float(exact["baseline_mass"])),
        (result["candidate_root_opportunity_mass"], float(exact["candidate_mass"])),
    )
    for actual, expected in checks:
        if not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-9):
            fail("root-policy domain evaluator disagrees with exact reconstruction")
    return result


def run_campaign(path: Path, evaluator: Path | None = None) -> dict[str, Any]:
    campaign, raw = read_campaign(path)
    exact = expected_action_values(campaign)
    declared_equal = all(
        abs(
            campaign["declared_fold_frequency"]["baseline"][folder["player_id"]] -
            campaign["declared_fold_frequency"]["candidate"][folder["player_id"]]
        ) <= Fraction(1, 10**9)
        for folder in campaign["folders"]
    )
    policies_report = exact["policies"]
    report: dict[str, Any] = {
        "schema": REPORT_SCHEMA,
        "campaign_id": campaign["campaign_id"],
        "campaign_sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
        "variant": campaign["variant"],
        "board": list(campaign["board"]),
        "context_sha256": campaign["context_sha256"],
        "legal_actions_sha256": campaign["legal_actions_sha256"],
        "hero_id": campaign["hero"]["player_id"],
        "actions": campaign["actions"],
        "opportunity_mass": float(campaign["opportunity_mass"]),
        "pot_layers": [
            {
                "from": float(layer["from"]),
                "to": float(layer["to"]),
                "amount": float(layer["amount"]),
                "eligible_player_ids": layer["eligible"],
            }
            for layer in exact["layers"]
        ],
        "declared_aggregate_fold_frequency": {
            "baseline": {
                folder["player_id"]: float(
                    campaign["declared_fold_frequency"]["baseline"][folder["player_id"]]
                )
                for folder in campaign["folders"]
            },
            "candidate": {
                folder["player_id"]: float(
                    campaign["declared_fold_frequency"]["candidate"][folder["player_id"]]
                )
                for folder in campaign["folders"]
            },
            "equal_within_tolerance": declared_equal,
        },
        "legal_deal_mass": float(exact["legal_deal_mass"]),
        "continuer_legal_mass": float(exact["continuer_legal_mass"]),
        "policies": policies_report,
        "root_comparison": {
            "actions": campaign["actions"],
            "opportunity_mass": float(campaign["opportunity_mass"]),
            "rows": exact["root_rows"],
            "baseline_nominal_root_ev": float(exact["baseline_root_ev"]),
            "candidate_nominal_root_ev": float(exact["candidate_root_ev"]),
            "nominal_delta_root_ev": float(
                exact["candidate_root_ev"] - exact["baseline_root_ev"]
            ),
            "baseline_root_opportunity_mass": float(exact["baseline_mass"]),
            "candidate_root_opportunity_mass": float(exact["candidate_mass"]),
        },
        "validation": {
            "equal_declared_aggregate_fold_frequency": declared_equal,
            "unequal_aggregate_fold_frequency_rejected": True,
            "unsupported_cases": [
                (
                    "showdowns use the declared fixed five-card board runout; this is "
                    "not full preflop equity over future boards"
                ),
                (
                    "declared ranges, fold policies, hero decision policies, commitments "
                    "and board are fixture values bound by canonical digests, not "
                    "authenticated external population observations"
                ),
                (
                    "results apply only to the declared bounded scenario and policies; "
                    "no population validity or global strategy improvement follows"
                ),
                (
                    "tied pot shares are exact rationals; odd-chip rounding conventions "
                    "are not modeled"
                ),
            ],
        },
        "scope": {
            "fixed_declared_board_runout": True,
            "full_preflop_equity": False,
            "fold_conditioned_prestack_reconstruction": True,
            "blocker_aware_joint_deals": True,
            "main_and_side_pot_accounting": True,
            "ties_split_exact_rational": True,
            "policy_dependent_root_reach_included": True,
            "equal_aggregate_fold_frequency_compared": True,
            "population_validity": False,
            "source_authenticated": False,
            "global_strategy_improvement": False,
            "new_cfr_engine": False,
        },
    }
    if evaluator is not None:
        report["domain_root_policy_comparison"] = run_with_domain(
            evaluator, campaign, exact,
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--root-policy-evaluator", type=Path,
                        help="optional pe-population-root-rows evaluator path")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        result = run_campaign(args.campaign.resolve(), args.root_policy_evaluator)
        rendered = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            if output == args.campaign.resolve() or (
                    args.root_policy_evaluator is not None and
                    output == args.root_policy_evaluator.resolve()):
                fail("report output must not overwrite the campaign or evaluator")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except CampaignError as error:
        print(f"prestack fold reconstruction: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
