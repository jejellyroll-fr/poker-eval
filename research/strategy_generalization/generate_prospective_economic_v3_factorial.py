"""Generate a frozen, outcome-free matched quads blocker factorial v3."""

from __future__ import annotations

import hashlib
import inspect
import itertools
import json
from collections import Counter
from pathlib import Path
from typing import Any

import freeze_prospective_economic as freeze
from solver_profile_rows import omaha_best_value

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v3.json"
PROTOCOL_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-protocol-v3.json"
RANKS = "23456789TJQKA"
SUITS = "cdhs"
DECK = tuple(rank + suit for rank in RANKS for suit in SUITS)

# Each positive board has a paired made-hand rank and at most one T. The two
# remaining T cards are used as hero side-card blockers in one matched arm.
POSITIVE_BOARDS = {
    "development": (
        ("development-board-a", "KdKsTd8h3d", "K"),
        ("development-board-b", "QcQd7s4h2c", "Q"),
    ),
    "validation": (
        ("validation-board-a", "JhJdTh9c5s", "J"),
        ("validation-board-b", "AsAhTd8c2h", "A"),
    ),
    "final_test": (
        ("final-board-a", "9c9hTs6d2s", "9"),
        ("final-board-b", "KcKhTd7h4s", "K"),
    ),
}
NEGATIVE_BOARDS = {
    "development": ("development-negative", "3c7d9hQsKd"),
    "validation": ("validation-negative", "4c8dJcQhAs"),
    "final_test": ("final-negative", "2c5d8sJhQd"),
}
RANGE_FAMILIES = {
    "development": {"side_support_rank": "2", "neutral_pair_ranks": ("A", "K", "Q", "J")},
    "validation": {"side_support_rank": "3", "neutral_pair_ranks": ("9", "8", "7", "6")},
    "final_test": {"side_support_rank": "6", "neutral_pair_ranks": ("5", "4", "3", "2")},
}


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def canonical_sha256(value: Any) -> str:
    return sha256_bytes(json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8"))


def cards(board: str) -> list[str]:
    if len(board) != 10:
        raise ValueError(f"river board must contain five cards: {board}")
    result = [board[index:index + 2] for index in range(0, 10, 2)]
    if len(set(result)) != 5 or any(card not in DECK for card in result):
        raise ValueError(f"invalid or repeated board card in {board}")
    return result


def hand_text(hand: tuple[str, ...]) -> str:
    return "".join(hand)


def range_text(hands: list[tuple[str, ...]]) -> str:
    return ",".join(f"{hand_text(hand)}:1" for hand in hands)


def _available_rank_cards(rank: str, used: set[str]) -> list[str]:
    return [card for card in DECK if card[0] == rank and card not in used]


def _target_pair_hands(
    board_cards: set[str], target_rank: str, side_support_rank: str,
) -> list[tuple[str, ...]]:
    remaining = _available_rank_cards(target_rank, board_cards)
    if len(remaining) < 2:
        raise ValueError("board leaves fewer than two target-rank cards")
    available = _available_rank_cards(side_support_rank, board_cards | {"4c", "5c"})
    if len(available) < 2:
        raise ValueError("could not find disjoint target-call side cards")
    side_support = (available[0], available[1])
    return [(*pair, *side_support)
            for pair in itertools.combinations(remaining, 2)]


def _neutral_opponent_hands(
    board_cards: set[str], target_rank: str, *, reserved_cards: set[str] | None = None,
    pair_ranks: tuple[str, ...],
) -> list[tuple[str, ...]]:
    excluded = board_cards | {"4c", "5c"} | (reserved_cards or set())
    result: list[tuple[str, ...]] = []
    used_pair_ranks: set[str] = {target_rank}
    for pair_rank in pair_ranks:
        if pair_rank in used_pair_ranks:
            continue
        pair = _available_rank_cards(pair_rank, excluded)
        if len(pair) < 2:
            continue
        pair_cards = tuple(pair[:2])
        forbidden = excluded | set(pair_cards)
        side: list[str] = []
        seen_ranks: set[str] = set()
        for card in DECK:
            if card in forbidden or card[0] == target_rank or card[0] in seen_ranks:
                continue
            side.append(card)
            seen_ranks.add(card[0])
            if len(side) == 2:
                break
        if len(side) != 2:
            continue
        result.append((*pair_cards, *side))
        used_pair_ranks.add(pair_rank)
        if len(result) == 3:
            return result
    raise ValueError("could not construct three neutral opponent controls")


def _eligible_hand(board_cards: list[str], hole: tuple[str, ...]) -> bool:
    if len(hole) != 4 or len(set(hole)) != 4 or set(hole) & set(board_cards):
        return False
    return omaha_best_value(hole, board_cards)[0] >= 7


def _independent_five_card_category(hand: tuple[str, ...]) -> int:
    """Independent category-only evaluator used to cross-check fixture hands."""
    if len(hand) != 5 or len(set(hand)) != 5 or any(card not in DECK for card in hand):
        raise ValueError("independent evaluator requires five distinct deck cards")
    rank_values = {rank: value for value, rank in enumerate(RANKS, start=2)}
    values = sorted((rank_values[card[0]] for card in hand), reverse=True)
    counts = sorted(Counter(values).values(), reverse=True)
    flush = len({card[1] for card in hand}) == 1
    distinct = sorted(set(values))
    straight = len(distinct) == 5 and distinct[-1] - distinct[0] == 4
    wheel = distinct == [2, 3, 4, 5, 14]
    if flush and (straight or wheel):
        return 8
    if counts == [4, 1]:
        return 7
    if counts == [3, 2]:
        return 6
    if flush:
        return 5
    if straight or wheel:
        return 4
    if counts == [3, 1, 1]:
        return 3
    if counts == [2, 2, 1]:
        return 2
    if counts == [2, 1, 1, 1]:
        return 1
    return 0


def independent_omaha_category(hole: tuple[str, ...], board_cards: list[str]) -> int:
    """Enumerate exactly two private and three board cards independently."""
    if len(hole) != 4 or len(board_cards) != 5 or len(set(hole + tuple(board_cards))) != 9:
        raise ValueError("independent Omaha category input is invalid")
    return max(
        _independent_five_card_category(tuple(hole_pair + board_triple))
        for hole_pair in itertools.combinations(hole, 2)
        for board_triple in itertools.combinations(board_cards, 3)
    )


def _cross_check_omaha_hand(hole: tuple[str, ...], board_cards: list[str], context: str) -> int:
    independent = independent_omaha_category(hole, board_cards)
    project_category = omaha_best_value(hole, board_cards)[0]
    if independent != project_category:
        raise ValueError(f"independent Omaha category mismatch for {context}")
    return independent


def _negative_hand(board_cards: list[str], opponent_hands: list[tuple[str, ...]]) -> tuple[str, ...]:
    forbidden = set(board_cards).union(*(set(hand) for hand in opponent_hands))
    for first_rank, second_rank in itertools.combinations(reversed(RANKS), 2):
        first = [card for card in _available_rank_cards(first_rank, forbidden)]
        second = [card for card in _available_rank_cards(second_rank, forbidden)]
        for first_pair in itertools.combinations(first, 2):
            for second_pair in itertools.combinations(second, 2):
                hole = (*first_pair, *second_pair)
                if omaha_best_value(hole, board_cards)[0] < 7:
                    return hole
    raise ValueError("could not construct a legal non-quads negative control")


def _range_preflight(
    board_cards: list[str], hero_hands: list[tuple[str, ...]],
    opponent_hands: list[tuple[str, ...]],
) -> dict[str, Any]:
    structural = [hand for hand in hero_hands if _eligible_hand(board_cards, hand)]
    compatible_pairs = [
        (hero, opponent)
        for hero in hero_hands
        for opponent in opponent_hands
        if not (set(hero) & set(opponent))
    ]
    eligible_pairs = [
        (hero, opponent)
        for hero in structural
        for opponent in opponent_hands
        if not (set(hero) & set(opponent))
    ]
    return {
        "structural_eligible_hero_hands": len(structural),
        "positive_weight_eligible_hero_hands": len(structural),
        "compatible_positive_weight_eligible_pairs": len(eligible_pairs),
        "eligible_joint_mass": str(len(eligible_pairs)),
        "total_compatible_joint_mass": str(len(compatible_pairs)),
        "normalized_eligible_joint_mass": (
            str(len(eligible_pairs) / len(compatible_pairs)) if compatible_pairs else "0"
        ),
        "realized_intervention_coverage": "NOT EXECUTED",
    }


def _make_context(
    *, context_id: str, family_id: str, split: str, board: str,
    hero: tuple[str, ...], opponent: list[tuple[str, ...]],
    expectation: str, target_rank: str | None,
) -> dict[str, Any]:
    board_cards = cards(board)
    if any(set(hand) & set(board_cards) for hand in [hero, *opponent]):
        raise ValueError(f"private hand collides with board in {context_id}")
    if any(len(hand) != 4 or len(set(hand)) != 4 for hand in [hero, *opponent]):
        raise ValueError(f"private hand is not four distinct cards in {context_id}")
    hero_category = _cross_check_omaha_hand(tuple(hero), board_cards, context_id + ":hero")
    opponent_categories = [
        _cross_check_omaha_hand(tuple(hand), board_cards,
                                context_id + f":opponent-{index}")
        for index, hand in enumerate(opponent)
    ]
    if (hero_category >= 7) != (expectation == "positive"):
        raise ValueError(f"Omaha category disagrees with selector expectation in {context_id}")
    coverage = _range_preflight(board_cards, [hero], opponent)
    if expectation == "positive" and coverage["compatible_positive_weight_eligible_pairs"] < 1:
        raise ValueError(f"positive context has no compatible eligible pair: {context_id}")
    if expectation == "negative_control" and coverage["structural_eligible_hero_hands"] != 0:
        raise ValueError(f"negative control unexpectedly activates selector: {context_id}")
    return {
        "context_id": context_id,
        "family_id": family_id,
        "split": split,
        "coverage_expectation": expectation,
        "board": board,
        "hero_seat": 0,
        "opponent_seat": 1,
        "first_to_act": 0,
        "hero_hand": hand_text(hero),
        "opponent_range": range_text(opponent),
        "range0": range_text([hero]),
        "range1": range_text(opponent),
        "target_blocker_rank": target_rank,
        "action_history_identity": "river_root_unopened_hero_to_act",
        "semantic_decision_scope": "river_root_check_or_legal_bet_size",
        "action_mapping": {
            "check": "check",
            "bet_50": "bet:0.5",
            "bet_100": "bet:1",
        },
        "eligible_action_mapping": {
            "check": "check",
            "bet_50_percent": "bet:0.5",
            "bet_100_percent": "bet:1",
        },
        "pot": 100,
        "stack": 150,
        "invested": [0, 0],
        "big_blind": 2,
        "min_raise": 2,
        "bet_fractions": [0.5, 1.0],
        "raise_fractions": [],
        "seed": 6200 + sum(board.encode("ascii")),
        "selector": "exact Omaha made-hand category quads or better",
        "exact_omaha_category": hero_category,
        "opponent_omaha_categories": opponent_categories,
        "coverage_preflight": coverage,
    }


def build_fixture() -> dict[str, Any]:
    contexts: list[dict[str, Any]] = []
    matched_pairs: list[dict[str, Any]] = []
    all_boards: set[str] = set()
    for split, families in POSITIVE_BOARDS.items():
        for family_id, board, quads_rank in families:
            board_cards = cards(board)
            board_key = freeze.board_key(board)
            if board_key in all_boards:
                raise ValueError(f"suit-isomorphic board leakage: {board}")
            all_boards.add(board_key)
            used = set(board_cards)
            quads_cards = _available_rank_cards(quads_rank, used)
            target_cards = _available_rank_cards("T", used)
            if len(quads_cards) != 2 or len(target_cards) < 2:
                raise ValueError(f"board does not provide intended matched pair: {board}")
            high_side = tuple(target_cards[:2])
            low_side = ("4c", "5c")
            if set(low_side) & used or set(low_side) & set(high_side):
                raise ValueError(f"fixed low-removal controls collide on {board}")
            high_hero = (*quads_cards, *high_side)
            low_hero = (*quads_cards, *low_side)
            range_family = RANGE_FAMILIES[split]
            opponent = _target_pair_hands(
                used, "T", range_family["side_support_rank"]
            ) + _neutral_opponent_hands(
                used, "T", reserved_cards=set(high_hero) | set(low_hero),
                pair_ranks=range_family["neutral_pair_ranks"],
            )
            high_id = f"{family_id}-high-removal"
            low_id = f"{family_id}-low-removal"
            for context_id, hero, rank in (
                (high_id, high_hero, "T"), (low_id, low_hero, "T"),
            ):
                contexts.append(_make_context(
                    context_id=context_id, family_id=family_id, split=split,
                    board=board, hero=hero, opponent=opponent,
                    expectation="positive", target_rank=rank,
                ))
            high_mass = int(contexts[-2]["coverage_preflight"]["eligible_joint_mass"])
            low_mass = int(contexts[-1]["coverage_preflight"]["eligible_joint_mass"])
            if high_mass >= low_mass:
                raise ValueError(f"target blockers failed to remove opponent pair mass: {family_id}")
            matched_pairs.append({
                "family_id": family_id,
                "split": split,
                "board": board,
                "high_removal_context_id": high_id,
                "low_removal_context_id": low_id,
                "held_constant": [
                    "board", "opponent weighted range", "pot", "stack", "position",
                    "action history", "action sizes", "solver settings",
                ],
                "varied": "two non-made-hand hero side cards; T-pair removal from the opponent range",
                "eligible_joint_mass_high_removal": high_mass,
                "eligible_joint_mass_low_removal": low_mass,
            })

        negative_id, negative_board = NEGATIVE_BOARDS[split]
        key = freeze.board_key(negative_board)
        if key in all_boards:
            raise ValueError(f"suit-isomorphic negative-control leakage: {negative_board}")
        all_boards.add(key)
        negative_cards = cards(negative_board)
        range_family = RANGE_FAMILIES[split]
        opponent = _target_pair_hands(
            set(negative_cards), "T", range_family["side_support_rank"]
        ) + _neutral_opponent_hands(
            set(negative_cards), "T", pair_ranks=range_family["neutral_pair_ranks"]
        )
        negative_hero = _negative_hand(negative_cards, opponent)
        contexts.append(_make_context(
            context_id=negative_id, family_id=negative_id, split=split,
            board=negative_board, hero=negative_hero, opponent=opponent,
            expectation="negative_control", target_rank="T",
        ))

    return {
        "schema": "pe-555-prospective-economic-factorial-fixture/v3",
        "fixture_id": "plo4-matched-quads-sidecard-blocker-v3",
        "selector": "exact Omaha made-hand category quads or better",
        "contexts": contexts,
        "matched_pairs": matched_pairs,
        "outcomes_inspected_before_freeze": False,
        "execution_status": "NOT EXECUTED",
    }


def build_protocol(fixture: dict[str, Any]) -> dict[str, Any]:
    fixture_bytes = (json.dumps(fixture, indent=2, sort_keys=True) + "\n").encode()
    source_path = Path(__file__)
    evaluator_path = ROOT / "research/strategy_generalization/solver_profile_rows.py"
    independent_source = {
        "five_card_category": inspect.getsource(_independent_five_card_category),
        "omaha_category": inspect.getsource(independent_omaha_category),
        "rank_order": RANKS,
        "deck": DECK,
    }
    split_summary: dict[str, dict[str, Any]] = {}
    for split in ("development", "validation", "final_test"):
        rows = [row for row in fixture["contexts"] if row["split"] == split]
        positive = [row for row in rows if row["coverage_expectation"] == "positive"]
        negative = [row for row in rows if row["coverage_expectation"] == "negative_control"]
        if len(positive) != 4 or len(negative) != 1:
            raise ValueError(f"unexpected v3 split size/coverage: {split}")
        if any(row["coverage_preflight"]["compatible_positive_weight_eligible_pairs"] < 1 for row in positive):
            raise ValueError(f"positive context lacks compatible eligible pair in {split}")
        if any(row["coverage_preflight"]["structural_eligible_hero_hands"] != 0 for row in negative):
            raise ValueError(f"negative control activates selector in {split}")
        split_summary[split] = {
            "context_count": len(rows),
            "positive_context_count": len(positive),
            "negative_control_count": len(negative),
            "independent_board_family_count": len({row["family_id"] for row in rows}),
            "context_manifest_sha256": canonical_sha256(rows),
        }
    return {
        "schema": "pe-555-prospective-economic-factorial-protocol/v3",
        "protocol_id": "plo4-matched-quads-sidecard-blocker-v3",
        "fixture_sha256": sha256_bytes(fixture_bytes),
        "fixture_path": str(FIXTURE_PATH.relative_to(ROOT)),
        "source_hashes": {
            "generator_sha256": sha256_bytes(source_path.read_bytes()),
            "exact_omaha_evaluator_sha256": sha256_bytes(evaluator_path.read_bytes()),
            "independent_omaha_evaluator_sha256": canonical_sha256(independent_source),
        },
        "hypotheses": {
            "H2": "Removing opponent two-T call-combinations reduces their compatible joint mass.",
            "H3": "Within these matched quads pairs, unblocking two-T opponent calls changes conditional call mass and may change betting EV.",
            "H6_bounded": "At fixed quads strength, a side-card blocker-aware selector can be compared with a strength-only selector on independent board families.",
        },
        "estimands": [
            "exact compatible opponent joint mass by matched hero holding",
            "per-combo opponent call/fold distribution under each frozen response model",
            "fixed-opponent root EV by policy and legal bet size",
            "within-board high-removal minus low-removal EV contrast",
        ],
        "action_mapping": {
            "check": "check",
            "bet_50": "bet:0.5",
            "bet_100": "bet:1",
        },
        "candidate_policy_procedure": {
            "selector": "exact Omaha quads-or-better made-hand category",
            "blocker_feature": "count of target-rank T cards in the two hero side-card slots",
            "strength_only_baseline": "bet 0.5 pot for every eligible combo; check otherwise",
            "blocker_aware_policy": "bet 0.5 pot for eligible combos holding at least one target-rank T side card; check otherwise",
            "blocker_blind_policy": "bet 0.5 pot for every eligible combo; check otherwise",
            "size_sensitivity": "evaluate check, 0.5-pot bet, and 1.0-pot bet as separate frozen pure actions",
            "tuning_budget": 0,
        },
        "decision_rules": {
            "report_all_preregistered_root_actions": ["check", "bet:0.5", "bet:1"],
            "primary_metric": "exact fixed-opponent hero policy_value.chips",
            "paired_contrast": "high-removal EV minus low-removal EV within each board family and action",
            "opponent_response_metric": "compatible-mass-weighted call/fold probabilities per hero combo",
            "minimum_eligible_joint_mass": 1,
            "minimum_positive_contexts_per_split": 4,
            "winner_selection_threshold": "none; report estimates without selecting a winner",
            "mixture_weights": {"check": 1.0, "bet:0.5": 0.0, "bet:1": 0.0},
            "mixture_policy": "no mixtures are fit; each root action is evaluated as a separate pure policy",
            "multiple_testing": "no confirmatory significance testing; all contrasts are descriptive",
        },
        "opponent_policy_identity": {
            "response_policy": "native target profile frozen per context before candidate execution",
            "revision_hashes": "native target profile byte hashes in native_artifacts; no later revisions accepted",
            "donor_policy": "not applicable; no donor policy is used",
            "fallback_policy": "not applicable; no hybrid candidate is selected in this bounded action comparison",
            "policy_revisions_after_freeze": 0,
        },
        "solver_lineage": {
            "checkpoint": "not applicable; native profiles are generated from source, seed and frozen game inputs",
            "identity_rule": "runner source hash, lane binary hash, context seed and native profile byte hash",
            "context_seeds": {row["context_id"]: row["seed"] for row in fixture["contexts"]},
        },
        "opponent_model_status": "constructed policy profiles and tree-bound hashes are not yet generated; candidate economic execution is gated",
        "split_design": split_summary,
        "sample_design": {
            "independent_unit": "board family",
            "matched_positive_pairs_per_split": 2,
            "negative_controls_per_split": 1,
            "independent_positive_board_families_total": 6,
            "negative_control_board_families_total": 3,
            "rationale": "two matched positive board families per split permit within-board blocker contrasts; one negative board per split checks selector specificity; this is a bounded deterministic synthetic design, not population sampling",
            "inference_limit": "small descriptive synthetic finite set; no population inference or profitability claim",
        },
        "final_test_gate": "do not execute final_test until candidate profiles, opponent response profiles, EV oracle, and policy hashes are frozen and independently reviewed",
        "execution_status": "NOT EXECUTED",
    }


def main() -> None:
    fixture = build_fixture()
    protocol = build_protocol(fixture)
    FIXTURE_PATH.write_text(json.dumps(fixture, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    PROTOCOL_PATH.write_text(json.dumps(protocol, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
