"""Build a deterministic, outcome-free PLO4 economic fixture generation v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import freeze_prospective_economic as freeze

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-heldout-v2.json"
PROTOCOL_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-protocol-v2.json"
DONOR_SOURCE = ROOT / "research/strategy_generalization/results/fixed-opponent-plo4-v1/fixed-opponent-root-ev-plo4-v2.json"
TRANSFER_SOURCE = ROOT / "research/strategy_generalization/decision_signature_mapping.py"
OPPONENT_SOURCE = ROOT / "research/strategy_generalization/fixed_opponent_profile_eval.py"
RANKS = "23456789TJQKA"
SUITS = "cdhs"


def _card_key(card: str) -> tuple[int, int]:
    return RANKS.index(card[0]), SUITS.index(card[1])


def _canonical_cards(cards: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(sorted(cards, key=_card_key))


def _ranked(items: list[str], seed: str) -> list[str]:
    return sorted(items, key=lambda item: hashlib.sha256(f"{seed}|{item}".encode()).digest())


def _fresh_hand(cards: list[str], seed: str, used: set[tuple[str, ...]]) -> tuple[str, ...]:
    for offset in range(1000):
        candidate = tuple(_canonical_cards(_ranked(cards, f"{seed}:{offset}")[:4]))
        if candidate not in used:
            used.add(candidate)
            return candidate
    raise RuntimeError(f"could not choose a unique hand for {seed}")


def _range_text(hands: list[tuple[str, ...]]) -> str:
    weights = ("1", "0.5", "1", "0.25")
    return ",".join("".join(hand) + ":" + weights[index] for index, hand in enumerate(hands))


def _candidate_board(seed: str, used_boards: set[str], positive_rank: str | None) -> tuple[str, tuple[str, ...] | None]:
    deck = [rank + suit for rank in RANKS for suit in SUITS]
    if positive_rank:
        pair = _ranked([positive_rank + suit for suit in SUITS], seed + ":pair")[:2]
        side_pool = [card for card in deck if card[0] != positive_rank]
        side: list[str] = []
        side_ranks: set[str] = set()
        for card in _ranked(side_pool, seed + ":side"):
            if card[0] in side_ranks:
                continue
            side.append(card)
            side_ranks.add(card[0])
            if len(side) == 3:
                break
        board_cards = tuple(_canonical_cards(pair + side))
        eligible_pool = [card for card in deck
                         if card not in board_cards and card[0] == positive_rank]
        remaining_pair = _canonical_cards(eligible_pool)
        if len(remaining_pair) != 2:
            raise RuntimeError("expected exactly two unused cards of paired rank")
        side_hands = [card for card in deck
                      if card not in board_cards and card not in remaining_pair]
        for card in _ranked(side_hands, seed + ":hero-side"):
            if card[0] not in {positive_rank} and len({card[0]}) == 1:
                eligible_hand = tuple(_canonical_cards((*remaining_pair, card)))
                # Add a second side card of another rank on the next loop.
                for other in _ranked(side_hands, seed + ":hero-side-2"):
                    if other != card and other[0] != card[0]:
                        eligible_hand = tuple(_canonical_cards((*remaining_pair, card, other)))
                        if len(eligible_hand) == 4:
                            key = freeze.board_key("".join(board_cards))
                            if key not in used_boards:
                                used_boards.add(key)
                                return "".join(board_cards), eligible_hand
        raise RuntimeError(f"could not make positive selector context {seed}")

    attempt = 0
    while True:
        shuffled = _ranked(deck, f"{seed}:negative:{attempt}")
        board_cards = tuple(_canonical_cards(shuffled[:5]))
        ranks = [card[0] for card in board_cards]
        suits = [card[1] for card in board_cards]
        key = freeze.board_key("".join(board_cards))
        if len(set(ranks)) == 5 and max(suits.count(suit) for suit in SUITS) <= 2 and key not in used_boards:
            used_boards.add(key)
            return "".join(board_cards), None
        attempt += 1


def _context(
    *, context_id: str, split: str, seed: int, positive_rank: str | None,
    hero_seat: int, used_boards: set[str], used_hands: set[tuple[str, ...]],
) -> dict[str, Any]:
    board_text, eligible_hand = _candidate_board(
        context_id, used_boards, positive_rank)
    board = list(_canonical_cards(_cards(board_text)))
    live = [rank + suit for rank in RANKS for suit in SUITS if rank + suit not in board]
    hero_hands: list[tuple[str, ...]] = []
    if eligible_hand:
        hero_hands.append(eligible_hand)
        used_hands.add(eligible_hand)
    while len(hero_hands) < 4:
        hand = _fresh_hand(live, f"{context_id}:hero:{len(hero_hands)}", used_hands)
        if not set(hand) & set(board):
            hero_hands.append(hand)
    opponent_hands: list[tuple[str, ...]] = []
    disallow = set(board) | (set(eligible_hand) if eligible_hand else set())
    opponent_pool = [card for card in live if card not in disallow]
    while len(opponent_hands) < 4:
        hand = _fresh_hand(opponent_pool,
                           f"{context_id}:opponent:{len(opponent_hands)}", used_hands)
        if not set(hand) & set(board) and (not eligible_hand or not set(hand) & set(eligible_hand)):
            opponent_hands.append(hand)
    range0, range1 = ((_range_text(hero_hands), _range_text(opponent_hands))
                      if hero_seat == 0 else
                      (_range_text(opponent_hands), _range_text(hero_hands)))
    return {
        "context_id": context_id,
        "split": split,
        "coverage_expectation": "positive" if positive_rank else "negative_control",
        "board": board_text,
        "range0": range0,
        "range1": range1,
        "hero_seat": hero_seat,
        "opponent_seat": 1 - hero_seat,
        "first_to_act": hero_seat,
        "action_history_identity": "river_root_unopened_hero_to_act",
        "semantic_decision_scope": "river_root_check_or_50_percent_pot_bet",
        "eligible_action_mapping": {"check": "check", "bet": "bet:0.5"},
        "pot": 52 + seed % 21,
        "stack": 96 + seed % 49,
        "invested": [0, 0],
        "big_blind": 2,
        "bet_fractions": [0.5],
        "raise_fractions": [],
        "min_raise": 2,
        "seed": seed,
        "checkpoint_ancestry_id": f"plo4-econ-v2-{context_id}-seed-{seed}",
        "solver": {
            "algorithm": "dcfr",
            "iterations": 100,
            "exploitability_interval": 100,
            "certify_max_iterations": 64,
        },
    }


def build_fixture() -> dict[str, Any]:
    used_boards, _ = freeze._known_fixture_keys(FIXTURE_PATH)
    used_hands: set[tuple[str, ...]] = set()
    contexts: list[dict[str, Any]] = []
    positive_ranks = iter("KQJT98")
    seed = 5100
    for split in ("development", "validation", "final_test"):
        for index in range(4):
            is_positive = index < 2
            rank = next(positive_ranks) if is_positive else None
            context_id = f"{split}-{'positive' if is_positive else 'negative'}-{index % 2 + 1}"
            context = _context(
                context_id=context_id,
                split=split,
                seed=seed,
                positive_rank=rank,
                hero_seat=(index + seed) % 2,
                used_boards=used_boards,
                used_hands=used_hands,
            )
            contexts.append(context)
            seed += 1

    donor = json.loads(DONOR_SOURCE.read_text(encoding="utf-8"))
    fallback_hash = donor["complete_profile_certificates"][
        "target_fit_category_argmax"]["policy_hash"]
    donor_hash = donor["certified_transfer_policy_hash"]
    return {
        "schema": "pe-555-prospective-economic-fixture/v2",
        "fixture_id": "plo4-semantic-hybrid-heldout-v2",
        "fixture_path": "research/strategy_generalization/fixtures/prospective-economic-heldout-v2.json",
        "contexts": contexts,
        "candidate_generation": {
            "procedure_id": "frozen-semantic-hybrid-v2",
            "procedure_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "semantic_mapper_source": str(TRANSFER_SOURCE.relative_to(ROOT)),
            "semantic_mapper_source_sha256": hashlib.sha256(TRANSFER_SOURCE.read_bytes()).hexdigest(),
            "arms": [
                "native_solver_reference", "constant_legal_action_baselines",
                "made_hand_strength_only", "target_category_argmax_in_sample_control",
                "full_certified_transfer", "historical_a_only_semantic_hybrid",
                "blocker_blind_matched_heuristic", "nuts_blocker_only",
                "conditional_blocker_aware", "compact_integer_scorecard",
                "selective_hybrid", "frozen_mixed_minimax",
            ],
            "donor_policy_id": "certified-transfer-historical-v1",
            "donor_policy_sha256": donor_hash,
            "fallback_policy_id": "weighted-made-category-argmax-v1",
            "fallback_policy_sha256": fallback_hash,
            "donor_source_artifact": str(DONOR_SOURCE.relative_to(ROOT)),
            "donor_source_artifact_sha256": hashlib.sha256(DONOR_SOURCE.read_bytes()).hexdigest(),
            "tuning_budget": 0,
            "checkpoint_selection": "fixed per context by seed and checkpoint ancestry before execution",
            "training_on_validation_or_final_test": False,
        },
        "opponent_models": {
            "families": [
                "native_solver_policy", "passive_check_call", "overfold_stress",
                "underfold_stress", "aggressive_raise_sensitive_stress",
            ],
            "source": "constructed deterministic policies; not population observations",
            "prior": "uniform distinct behavioral policy family",
            "source_artifact": str(OPPONENT_SOURCE.relative_to(ROOT)),
            "source_artifact_sha256": hashlib.sha256(OPPONENT_SOURCE.read_bytes()).hexdigest(),
            "policy_specs_frozen_in_fixture": True,
            "policy_revisions": {
                "passive_check_call": "checks when legal; calls bets; no voluntary raise",
                "overfold_stress": "folds to a bet when fold is legal; otherwise takes the lowest-commitment legal action",
                "underfold_stress": "calls bets when call is legal; otherwise checks or folds by legality",
                "aggressive_raise_sensitive_stress": "uses the largest legal raise when available; otherwise the largest legal bet",
                "native_solver_policy": "context-specific native solver average policy, hashed after deterministic generation",
            },
        },
        "sample_design": {
            "independent_board_families": 12,
            "per_split": 4,
            "positive_contexts_per_split": 2,
            "negative_abstention_controls_per_split": 2,
            "uncertainty_unit": "board family, not correlated private-card combo",
            "rationale": "two positive and two negative contexts in each split support eligibility and abstention checks; outcomes are descriptive synthetic finite-population results and do not support population inference",
        },
        "mixture_selection": {
            "development_only": True,
            "procedure": "construct fixed-opponent EV matrix over development contexts and frozen opponent revisions; solve the declared minimax regret problem with the independent verifier",
            "weights": "selected only on development and frozen with an exact policy-mix hash before validation outcomes",
            "validation_tuning_budget": 0,
            "final_test_tuning_budget": 0,
            "freeze_before_validation_and_final_test": True,
        },
        "outcomes_inspected_before_freeze": False,
        "execution_status": "NOT EXECUTED",
    }


def _cards(board: str) -> list[str]:
    return [board[index:index + 2] for index in range(0, len(board), 2)]


def main() -> None:
    fixture = build_fixture()
    protocol = freeze.build_protocol(fixture)
    FIXTURE_PATH.write_text(json.dumps(fixture, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
    PROTOCOL_PATH.write_text(json.dumps(protocol, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")


if __name__ == "__main__":
    main()
