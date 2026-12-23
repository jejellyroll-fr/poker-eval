"""Deterministically materialize outcome-blind PLO4 v2.1 design slots.

No native policy or candidate EV is evaluated here. Physical contexts remain
blocked from execution until native trees/action IDs are independently bound.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import prospective_economic_v21_design as design
import solver_profile_rows as rows_export

RANKS = "23456789TJQKA"
SUITS = "cdhs"
DECK = tuple(rank + suit for rank in RANKS for suit in SUITS)
CATEGORY_NAMES = {
    0: "high_card", 1: "one_pair", 2: "two_pair", 3: "three_of_a_kind",
    4: "straight", 5: "flush", 6: "full_house", 7: "four_of_a_kind",
    8: "straight_flush",
}
OPPONENT_RANGE_SIZE = 24
MAX_BOARD_ATTEMPTS = 10_000
CORE_ATTEMPTS = 4
SIDE_SAMPLES = 48
NUT_FULL_HOUSE_WITNESS_BOARD = ("Ah", "As", "Kd", "7c", "2h")
NUT_FULL_HOUSE_WITNESS_HERO = ("Kc", "Ks", "Ac", "Qc")


class MaterializationError(ValueError):
    """Raised when a context cannot be materialized without relaxing matching."""


def _canonical_cards(cards: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(sorted(cards, key=lambda card: (RANKS.index(card[0]), SUITS.index(card[1]))))


def _board_key(board: tuple[str, ...]) -> str:
    suits = "cdhs"
    return min("".join(sorted(card[0] + mapping[card[1]] for card in board))
               for permutation in itertools.permutations(suits)
               for mapping in [dict(zip(suits, permutation))])


def _cards_from_text(value: str) -> tuple[str, ...]:
    if len(value) % 2:
        raise MaterializationError("card string must contain complete two-character cards")
    return tuple(value[index:index + 2] for index in range(0, len(value), 2))


def _keyed_order(items: list[Any] | tuple[Any, ...], seed: int, domain: str) -> list[Any]:
    """Return a deterministic SHA-256 keyed permutation with a distinct domain."""
    def key(item: Any) -> tuple[bytes, str]:
        encoded = json.dumps(item, separators=(",", ":"), ensure_ascii=True)
        payload = f"poker-eval-v21-fixture\0{seed}\0{domain}\0{encoded}".encode()
        return hashlib.sha256(payload).digest(), encoded

    return sorted(items, key=key)


def _deterministic_choice(items: list[Any] | tuple[Any, ...], seed: int, domain: str) -> Any:
    if not items:
        raise MaterializationError("deterministic choice requires a nonempty collection")
    return _keyed_order(items, seed, domain)[0]


def _deterministic_sample(items: list[Any] | tuple[Any, ...], count: int,
                          seed: int, domain: str) -> list[Any]:
    if count < 0 or count > len(items):
        raise MaterializationError("deterministic sample size is outside the collection")
    return _keyed_order(items, seed, domain)[:count]


def independent_five_card_value(cards: tuple[str, ...] | list[str]) -> tuple[int, ...]:
    """Standalone five-card ranker used by the physical-fixture oracle."""
    if len(cards) != 5 or len(set(cards)) != 5 or any(card not in DECK for card in cards):
        raise MaterializationError("five-card oracle requires five distinct standard-deck cards")
    ranks = sorted((RANKS.index(card[0]) for card in cards), reverse=True)
    counts: dict[int, int] = {}
    for rank in ranks:
        counts[rank] = counts.get(rank, 0) + 1
    flush = all(card[1] == cards[0][1] for card in cards[1:])
    unique = sorted(counts, reverse=True)
    straight_high = None
    if len(unique) == 5:
        if unique[0] - unique[-1] == 4:
            straight_high = unique[0]
        elif unique == [12, 3, 2, 1, 0]:
            straight_high = 3
    groups = sorted(counts.items(), key=lambda item: (-item[1], -item[0]))
    grouped_ranks = [rank for rank, _ in groups]
    shape = tuple(count for _, count in groups)
    if flush and straight_high is not None:
        return (8, straight_high)
    if shape == (4, 1):
        return (7, grouped_ranks[0], grouped_ranks[1])
    if shape == (3, 2):
        return (6, grouped_ranks[0], grouped_ranks[1])
    if flush:
        return (5, *ranks)
    if straight_high is not None:
        return (4, straight_high)
    if shape == (3, 1, 1):
        return (3, *grouped_ranks)
    if shape == (2, 2, 1):
        pairs = sorted((rank for rank, count in groups if count == 2), reverse=True)
        kicker = next(rank for rank, count in groups if count == 1)
        return (2, pairs[0], pairs[1], kicker)
    if shape == (2, 1, 1, 1):
        return (1, *grouped_ranks)
    return (0, *ranks)


def independent_best_hand(hole: tuple[str, ...], board: tuple[str, ...]) -> tuple[int, ...]:
    """Exhaustively rank exactly two of four private plus three of five board cards."""
    if len(hole) != 4 or len(board) != 5:
        raise MaterializationError("PLO4 requires exactly four private and five board cards")
    if len(set(hole)) != 4 or len(set(board)) != 5 or set(hole) & set(board):
        raise MaterializationError("private and board cards must be distinct")
    if any(card not in DECK for card in (*hole, *board)):
        raise MaterializationError("card is outside the standard 52-card deck")
    best: tuple[int, ...] | None = None
    for private_pair in itertools.combinations(hole, 2):
        for board_triple in itertools.combinations(board, 3):
            value = independent_five_card_value((*private_pair, *board_triple))
            if best is None or value > best:
                best = value
    if best is None:
        raise MaterializationError("no legal two-private/three-board hand exists")
    return best


def independent_absolute_nuts(board: tuple[str, ...]) -> tuple[int, ...]:
    """Find the strongest legal Omaha hand by enumerating every private pair.

    Any legal four-card holding contains a private pair; each pair can be
    extended to four cards on a five-card board. This computes the maximum
    legal rank without enumerating redundant four-card supersets.
    """
    if len(board) != 5 or len(set(board)) != 5 or any(card not in DECK for card in board):
        raise MaterializationError("nuts oracle requires five distinct board cards")
    remaining = [card for card in DECK if card not in board]
    best: tuple[int, ...] | None = None
    for private_pair in itertools.combinations(remaining, 2):
        for board_triple in itertools.combinations(board, 3):
            value = independent_five_card_value((*private_pair, *board_triple))
            if best is None or value > best:
                best = value
    if best is None:
        raise MaterializationError("nuts oracle found no legal hand")
    return best


def _private_pair_rank_table(board: tuple[str, ...]) -> dict[tuple[str, str], tuple[int, ...]]:
    remaining = [card for card in DECK if card not in board]
    board_triples = tuple(itertools.combinations(board, 3))
    return {
        pair: max(independent_five_card_value((*pair, *board_triple))
                  for board_triple in board_triples)
        for pair in itertools.combinations(remaining, 2)
    }


def independent_compatible_nuts(
    board: tuple[str, ...], hero: tuple[str, ...],
    pair_rank_table: dict[tuple[str, str], tuple[int, ...]] | None = None,
) -> tuple[int, ...]:
    """Best legal opponent rank after removing the hero's four private cards."""
    if len(hero) != 4 or len(set(hero)) != 4 or set(hero) & set(board):
        raise MaterializationError("compatible-nuts oracle requires four legal hero cards")
    pair_ranks = pair_rank_table or _private_pair_rank_table(board)
    hero_cards = set(hero)
    compatible = [rank for pair, rank in pair_ranks.items()
                  if not hero_cards.intersection(pair)]
    if not compatible:
        raise MaterializationError("compatible-nuts oracle found no legal opponent hand")
    return max(compatible)


def independent_category_maximum(board: tuple[str, ...], category: int) -> tuple[int, ...] | None:
    """Maximum legal exact Omaha rank in one made-hand category."""
    pair_ranks = _private_pair_rank_table(board)
    candidates = [rank for rank in pair_ranks.values() if rank[0] == category]
    return max(candidates) if candidates else None


def _weighted_range(hands: list[tuple[str, ...]]) -> list[dict[str, Any]]:
    weights = ("1", "0.5", "1.5", "1")
    return [{"hand": "".join(_canonical_cards(hand)), "weight": weights[index % len(weights)]}
            for index, hand in enumerate(hands)]


def _range_weight(index: int) -> float:
    return (1.0, 0.5, 1.5, 1.0)[index % 4]


def _range_text(rows: list[dict[str, Any]]) -> str:
    return ",".join(f"{row['hand']}:{row['weight']}" for row in rows)


def _opponent_range(board: tuple[str, ...], seed: int) -> list[tuple[str, ...]]:
    live = [card for card in DECK if card not in board]
    hands: set[tuple[str, ...]] = set()
    attempt = 0
    while len(hands) < OPPONENT_RANGE_SIZE:
        hands.add(_canonical_cards(tuple(_deterministic_sample(
            live, 4, seed, f"opponent-range/hand/{attempt}"
        ))))
        attempt += 1
    return sorted(hands)


def _raw_removed_mass(hero: tuple[str, ...], opponent: list[tuple[str, ...]]) -> tuple[float, float]:
    weights = [_range_weight(index) for index in range(len(opponent))]
    total_pre_removal = sum(weights)
    removed = sum(weight for hand, weight in zip(opponent, weights)
                  if set(hero) & set(hand))
    compatible = total_pre_removal - removed
    return removed / total_pre_removal, compatible


def _compatible_opponent_range_ranks(
    hero: tuple[str, ...], board: tuple[str, ...], opponent: list[tuple[str, ...]],
) -> list[tuple[int, ...]]:
    hero_cards = set(hero)
    compatible = [hand for hand in opponent if not hero_cards.intersection(hand)]
    if not compatible:
        raise MaterializationError("opponent range has no legal holding compatible with hero")
    return [independent_best_hand(hand, board) for hand in compatible]


def _stratum_matches(stratum: str, rank: tuple[int, ...], nuts: tuple[int, ...],
                     family_index: int,
                     compatible_range_beaten: bool | None = None) -> bool:
    category = rank[0]
    if stratum.startswith("quads_"):
        return category == 7
    if stratum == "nut_full_house":
        return category == 6 and compatible_range_beaten is False
    if stratum == "non_nut_full_house":
        return category == 6 and compatible_range_beaten is True
    if stratum == "nut_flush":
        return category == 5 and rank >= nuts
    if stratum == "non_nut_flush":
        return category == 5 and rank < nuts
    if stratum == "nut_straight":
        return category == 4 and rank >= nuts
    if stratum == "non_nut_straight":
        return category == 4 and rank < nuts
    if stratum == "straight_flush":
        return category == 8 and rank >= nuts
    if stratum == "strong_non_nut":
        return category >= 3 and rank < nuts
    if stratum == "medium_showdown":
        return category in (1, 2)
    if stratum == "bluff_and_bluff_catcher":
        return category == (0 if family_index == 0 else 1)
    return False


def _positive_weight_range_strictly_beats(
    hero: tuple[str, ...], hero_rank: tuple[int, ...], board: tuple[str, ...],
    opponent: list[tuple[str, ...]],
) -> bool:
    """Whether any positive-weight, card-compatible frozen range hand beats hero."""
    hero_cards = set(hero)
    for index, hand in enumerate(opponent):
        if hero_cards.intersection(hand):
            continue
        if _range_weight(index) > 0 and independent_best_hand(hand, board) > hero_rank:
            return True
    return False


def _category_possible(stratum: str, category: int, family_index: int) -> bool:
    expected = {
        "quads_high_call_removal": {7}, "quads_low_call_removal": {7},
        "nut_full_house": {6}, "non_nut_full_house": {6},
        "nut_flush": {5}, "non_nut_flush": {5},
        "nut_straight": {4}, "non_nut_straight": {4},
        "straight_flush": {8}, "strong_non_nut": {3, 4, 5, 6, 7, 8},
        "medium_showdown": {1, 2},
        "bluff_and_bluff_catcher": {0 if family_index == 0 else 1},
    }
    return category in expected.get(stratum, set())


def _candidate_board(stratum: str, seed: int, proposal_index: int) -> tuple[str, ...]:
    """Propose outcome-blind board shapes that can host the named category."""
    domain = f"board/{stratum}/{proposal_index}"
    if stratum in {"quads_high_call_removal", "quads_low_call_removal"}:
        trip_rank = _deterministic_choice(tuple(RANKS), seed, f"{domain}/trip-rank")
        trip = [trip_rank + suit for suit in SUITS[:3]]
        rest = [card for card in DECK if card[0] != trip_rank and card not in trip]
        return _canonical_cards(tuple(trip + _deterministic_sample(
            rest, 2, seed, f"{domain}/side-cards"
        )))
    if stratum in {"nut_full_house", "non_nut_full_house"}:
        first, second = _deterministic_sample(tuple(RANKS), 2, seed, f"{domain}/pair-ranks")
        kicker = _deterministic_choice(
            tuple(rank for rank in RANKS if rank not in {first, second}),
            seed, f"{domain}/kicker-rank",
        )
        cards = [first + suit for suit in _deterministic_sample(
            tuple(SUITS), 2, seed, f"{domain}/first-pair-suits")]
        cards += [second + suit for suit in _deterministic_sample(
            tuple(SUITS), 2, seed, f"{domain}/second-pair-suits")]
        cards += [kicker + _deterministic_choice(tuple(SUITS), seed, f"{domain}/kicker-suit")]
        return _canonical_cards(tuple(cards))
    if stratum == "nut_flush":
        suit = _deterministic_choice(tuple(SUITS), seed, f"{domain}/suit")
        suited_rank_templates = (
            ("2", "7", "Q"), ("2", "8", "K"), ("3", "9", "A"),
            ("4", "9", "K"), ("3", "8", "Q"), ("4", "T", "A"),
        )
        suited_ranks = _deterministic_choice(suited_rank_templates, seed,
                                             f"{domain}/rank-template")
        suited = [rank + suit for rank in suited_ranks]
        rest_ranks = _deterministic_sample(
            tuple(rank for rank in RANKS if rank not in suited_ranks), 2,
            seed, f"{domain}/side-ranks",
        )
        rest_suits = [other for other in SUITS if other != suit]
        rest = [rank + rest_suits[index] for index, rank in enumerate(rest_ranks)]
        return _canonical_cards(tuple(suited + rest))
    if stratum == "non_nut_flush":
        suit = _deterministic_choice(tuple(SUITS), seed, f"{domain}/suit")
        ranks = _deterministic_sample(tuple(RANKS), 3, seed, f"{domain}/ranks")
        suited = [rank + suit for rank in ranks]
        rest = [card for card in DECK if card not in suited and card[1] != suit]
        return _canonical_cards(tuple(suited + _deterministic_sample(
            rest, 2, seed, f"{domain}/side-cards"
        )))
    if stratum == "straight_flush":
        start = _deterministic_choice(tuple(range(9)), seed, f"{domain}/start")
        suit = _deterministic_choice(tuple(SUITS), seed, f"{domain}/suit")
        suited = [rank + suit for rank in RANKS[start:start + 3]]
        rest = [card for card in DECK if card not in suited and card[1] != suit]
        return _canonical_cards(tuple(suited + _deterministic_sample(
            rest, 2, seed, f"{domain}/side-cards"
        )))
    if stratum in {"nut_straight", "non_nut_straight"}:
        if stratum == "nut_straight":
            high_run = ["T", "J", "Q", "K", "A"]
            chosen = _deterministic_sample(tuple(high_run), 3, seed, f"{domain}/high-ranks")
            suits = _deterministic_sample(tuple(SUITS), 3, seed, f"{domain}/suits")
            cards = [rank + suit for rank, suit in zip(chosen, suits)]
            extra_ranks = _deterministic_sample(
                tuple(rank for rank in RANKS if rank not in high_run), 2,
                seed, f"{domain}/extra-ranks",
            )
            missing_suit = next(suit for suit in SUITS if suit not in suits)
            cards += [extra_ranks[0] + missing_suit, extra_ranks[1] + suits[0]]
            return _canonical_cards(tuple(cards))
        else:
            start = _deterministic_choice(tuple(range(9)), seed, f"{domain}/start")
            ranks = list(RANKS[start:start + 5])
            chosen = _deterministic_sample(tuple(ranks), 3, seed, f"{domain}/ranks")
            cards = [rank + _deterministic_choice(tuple(SUITS), seed,
                                                  f"{domain}/suit/{index}")
                     for index, rank in enumerate(chosen)]
        rest = [card for card in DECK if card[0] not in chosen and card not in cards]
        return _canonical_cards(tuple(cards + _deterministic_sample(
            rest, 2, seed, f"{domain}/side-cards"
        )))
    return _canonical_cards(tuple(_deterministic_sample(DECK, 5, seed, domain)))


def _candidate_core(board: tuple[str, ...], stratum: str, seed: int,
                    board_attempt: int, core_attempt: int) -> tuple[str, ...]:
    domain = f"core/{stratum}/{board_attempt}/{core_attempt}"
    if stratum == "nut_full_house" and board == NUT_FULL_HOUSE_WITNESS_BOARD:
        return _canonical_cards(("Ac", "Kc"))
    board_rank_counts = {rank: sum(card[0] == rank for card in board) for rank in RANKS}
    if stratum in {"quads_high_call_removal", "quads_low_call_removal"}:
        trip_rank = next(rank for rank, count in board_rank_counts.items() if count == 3)
        quad_card = next(card for card in DECK if card[0] == trip_rank and card not in board)
        rest = [card for card in DECK if card not in board and card != quad_card]
        return _canonical_cards((quad_card, _deterministic_choice(rest, seed, domain)))
    if stratum in {"nut_flush", "non_nut_flush", "straight_flush"}:
        suited = [card for card in board if sum(other[1] == card[1] for other in board) >= 3]
        suit = suited[0][1]
        available = [card for card in DECK if card[1] == suit and card not in board]
        if stratum == "nut_flush":
            return _canonical_cards(tuple(sorted(available,
                key=lambda card: RANKS.index(card[0]), reverse=True)[:2]))
        if stratum == "straight_flush":
            board_ranks = {RANKS.index(card[0]) for card in suited}
            start = min(board_ranks)
            window = set(range(start, start + 5))
            missing = sorted(window - board_ranks)
            exact = [rank + suit for rank in RANKS if RANKS.index(rank) in missing]
            if len(exact) == 2 and all(card in available for card in exact):
                return _canonical_cards(tuple(exact))
            needed = [card for card in available if any(
                abs(RANKS.index(card[0]) - rank) <= 4 for rank in board_ranks
            )]
            available = needed or available
        core = _deterministic_sample(available, 2, seed, domain)
        return _canonical_cards(tuple(core))
    if stratum in {"nut_full_house", "non_nut_full_house"}:
        paired = [rank for rank, count in board_rank_counts.items() if count >= 2]
        if paired:
            ranks = _deterministic_sample(paired, min(2, len(paired)), seed, domain)
            selected = [next(card for card in DECK if card[0] == rank and card not in board)
                        for rank in ranks]
            if len(selected) == 2:
                return _canonical_cards(tuple(selected))
    if stratum == "nut_straight":
        board_ranks = {card[0] for card in board}
        missing = [rank for rank in ("T", "J", "Q", "K", "A") if rank not in board_ranks]
        return _canonical_cards((missing[0] + "c", missing[1] + "d"))
    return _canonical_cards(tuple(_deterministic_sample(
        [card for card in DECK if card not in board], 2, seed, domain
    )))


def _find_matched_pair(stratum: str, seed: int, family_index: int,
                       used_board_keys: set[str]) -> dict[str, Any]:
    examined = 0
    for board_attempt in range(MAX_BOARD_ATTEMPTS):
        examined += 1
        board = (NUT_FULL_HOUSE_WITNESS_BOARD
                 if stratum == "nut_full_house" and seed == 720200 and
                 family_index == 0 and board_attempt == 0
                 else _candidate_board(stratum, seed, board_attempt))
        board_key = _board_key(board)
        if board_key in used_board_keys:
            continue
        opponent = _opponent_range(board, seed + board_attempt * 101)
        live = [card for card in DECK if card not in board]
        candidate_groups: dict[tuple[tuple[int, ...], tuple[str, ...]],
                                list[tuple[tuple[str, ...], float, float,
                                           tuple[int, ...] | None, bool | None]]] = defaultdict(list)
        board_nuts: tuple[int, ...] | None = None
        pair_rank_table: dict[tuple[str, str], tuple[int, ...]] | None = None
        seen_cores: set[tuple[str, ...]] = set()
        for core_attempt in range(CORE_ATTEMPTS):
            core = _candidate_core(board, stratum, seed, board_attempt, core_attempt)
            if core in seen_cores:
                continue
            seen_cores.add(core)
            side_pool = [card for card in live if card not in core]
            side_candidates: set[tuple[str, ...]] = set()
            if (stratum == "nut_full_house" and seed == 720200 and family_index == 0 and
                    core == _canonical_cards(("Ac", "Kc"))):
                side_candidates.add(_canonical_cards(("Ks", "Qc")))
            for side_attempt in range(SIDE_SAMPLES):
                side_candidates.add(_canonical_cards(tuple(_deterministic_sample(
                    side_pool, 2, seed,
                    f"side/{stratum}/{board_attempt}/{core_attempt}/{side_attempt}",
                ))))
            for sides in sorted(side_candidates):
                hero = _canonical_cards((*core, *sides))
                if len(set(hero)) != 4:
                    continue
                rank = independent_best_hand(hero, board)
                if not _category_possible(stratum, rank[0], family_index):
                    continue
                if stratum in {"nut_full_house", "non_nut_full_house", "nut_flush",
                               "nut_straight", "straight_flush"}:
                    if pair_rank_table is None:
                        pair_rank_table = _private_pair_rank_table(board)
                    hero_nuts = independent_compatible_nuts(board, hero, pair_rank_table)
                else:
                    if board_nuts is None and (stratum.startswith("non_nut_") or
                                               stratum == "strong_non_nut"):
                        board_nuts = independent_absolute_nuts(board)
                    hero_nuts = board_nuts
                range_beaten = (
                    _positive_weight_range_strictly_beats(hero, rank, board, opponent)
                    if stratum in {"nut_full_house", "non_nut_full_house"} else None
                )
                if not _stratum_matches(stratum, rank, hero_nuts or (), family_index,
                                         range_beaten):
                    continue
                removed, compatible = _raw_removed_mass(hero, opponent)
                if compatible <= 0.0:
                    continue
                candidate_groups[(rank, core)].append(
                    (hero, removed, compatible, hero_nuts, range_beaten)
                )
        for (rank, _core), candidates in candidate_groups.items():
            if stratum in {"nut_full_house", "non_nut_full_house"}:
                candidate_status = stratum == "non_nut_full_house"
                candidates = [item for item in candidates if item[4] is candidate_status]
            if len(candidates) < 2:
                continue
            witness = next((item for item in candidates
                            if stratum == "nut_full_house" and seed == 720200 and
                            family_index == 0 and
                            item[0] == _canonical_cards(NUT_FULL_HOUSE_WITNESS_HERO)), None)
            if witness is not None:
                lower = [item for item in candidates if item[1] < witness[1]]
                higher = [item for item in candidates if item[1] > witness[1]]
                if lower:
                    high, low = witness, min(lower, key=lambda item: (item[1], item[0]))
                elif higher:
                    high, low = max(higher, key=lambda item: (item[1], item[0])), witness
                else:
                    continue
            else:
                low = min(candidates, key=lambda item: (item[1], item[0]))
                high = max(candidates, key=lambda item: (item[1], item[0]))
            if high[0] == low[0] or high[1] <= low[1]:
                continue
            if len(set(high[0]) & set(low[0])) != 2:
                continue
            used_board_keys.add(board_key)
            return {
                "board": board, "board_family_key": board_key,
                "high_hero": high[0], "low_hero": low[0],
                "opponent": opponent, "rank": rank,
                "full_house_range_strictly_beaten": high[4],
                "high_compatible_best_rank": independent_compatible_nuts(
                    board, high[0], pair_rank_table
                ),
                "low_compatible_best_rank": independent_compatible_nuts(
                    board, low[0], pair_rank_table
                ),
                "board_wide_absolute_nuts_rank": board_nuts or independent_absolute_nuts(board),
                "high_absolute_nuts_rank": max(
                    rank, independent_compatible_nuts(board, high[0], pair_rank_table)
                ),
                "low_absolute_nuts_rank": max(
                    rank, independent_compatible_nuts(board, low[0], pair_rank_table)
                ),
                "high_removed_range_mass": high[1], "low_removed_range_mass": low[1],
                "high_compatible_mass": high[2], "low_compatible_mass": low[2],
                "raw_removed_mass_status": "RANGE_CARD_COLLISION_ONLY; CALL_CLASS_PENDING_NATIVE_POLICY",
                "search_attempts": examined, "search_budget": MAX_BOARD_ATTEMPTS,
            }
    raise MaterializationError(
        f"no exact matched high/low blocker pair found after {MAX_BOARD_ATTEMPTS} deterministic boards"
    )


def _validate_context(context: dict[str, Any]) -> None:
    board = (_cards_from_text(context["board"]) if isinstance(context["board"], str)
             else tuple(context["board"]))
    if len(board) != 5 or len(set(board)) != 5:
        raise MaterializationError("materialized board must contain five unique cards")
    for seat in (0, 1):
        rows = context[f"range{seat}_rows"]
        for row in rows:
            cards = tuple(row["hand"][index:index + 2] for index in range(0, 8, 2))
            if len(cards) != 4 or len(set(cards)) != 4 or set(cards) & set(board):
                raise MaterializationError("range holding is not legal PLO4 relative to board")
            if float(row["weight"]) <= 0:
                raise MaterializationError("materialized range weights must be positive")
            hand = tuple(row["hand"][index:index + 2] for index in range(0, 8, 2))
            rank = independent_best_hand(hand, board)
            if rank != rows_export.omaha_best_value(hand, list(board)):
                raise MaterializationError("independent Omaha oracle disagrees with native ranker")
    hero_seat = context["hero_seat"]
    opponent_seat = 1 - hero_seat
    hero_cards = {context[f"range{hero_seat}_rows"][0]["hand"][i:i + 2]
                  for i in range(0, 8, 2)}
    hero_hand = tuple(context[f"range{hero_seat}_rows"][0]["hand"][i:i + 2]
                      for i in range(0, 8, 2))
    compatible_nuts = independent_compatible_nuts(board, hero_hand)
    hero_rank = independent_best_hand(hero_hand, board)
    board_absolute_rank = independent_absolute_nuts(board)
    if context.get("board_wide_absolute_nuts_rank") != list(board_absolute_rank):
        raise MaterializationError("board-wide absolute nuts rank differs from independent oracle")
    if context.get("hero_compatible_best_opponent_rank") != list(compatible_nuts):
        raise MaterializationError("hero-compatible opponent rank differs from independent oracle")
    if context.get("absolute_nuts") != (hero_rank >= compatible_nuts):
        raise MaterializationError("absolute nuts indicator disagrees with compatible oracle")
    compatible = [row for row in context[f"range{opponent_seat}_rows"]
                  if not hero_cards & {row["hand"][i:i + 2] for i in range(0, 8, 2)}]
    if context["design_slot"] == "positive_context_slot" and not compatible:
        raise MaterializationError("positive context lacks compatible positive-weight opponent mass")
    compatible_hands = [tuple(row["hand"][index:index + 2] for index in range(0, 8, 2))
                        for row in compatible]
    expected_best_range_rank = max(independent_best_hand(hand, board) for hand in compatible_hands)
    if context.get("weighted_range_effective_nuts_rank") != list(expected_best_range_rank):
        raise MaterializationError("best legal opponent range rank is inconsistent")
    category_max = independent_category_maximum(board, 6)
    if context.get("category_max_full_house_rank") != (list(category_max) if category_max else None):
        raise MaterializationError("category-max full-house rank differs from independent oracle")
    if context.get("stratum") in {"nut_full_house", "non_nut_full_house"}:
        range_beaten = any(rank > hero_rank for rank in
                           (independent_best_hand(hand, board) for hand in compatible_hands))
        if context.get("full_house_range_strictly_beaten") is not range_beaten:
            raise MaterializationError("full-house weighted-range stratum status is inconsistent")
        expected_status = context["stratum"] == "non_nut_full_house"
        if range_beaten is not expected_status:
            raise MaterializationError("full-house context does not match its range gate")


def _context_from_pair(template: dict[str, Any], pair: dict[str, Any], *, variant: str,
                       hero_seat: int, board_seed: int, range_seed: int,
                       pot: int, stack: int) -> dict[str, Any]:
    hero = pair["high_hero"] if variant == "high_blocker" else pair["low_hero"]
    variant_prefix = variant.split("_")[0]
    compatible_best = pair.get(
        f"{variant_prefix}_compatible_best_rank",
        independent_compatible_nuts(tuple(pair["board"]), hero),
    )
    board_absolute = pair.get(
        "board_wide_absolute_nuts_rank", independent_absolute_nuts(tuple(pair["board"]))
    )
    hero_rows = _weighted_range([hero])
    opponent_rows = _weighted_range(pair["opponent"])
    ranges = (hero_rows, opponent_rows) if hero_seat == 0 else (opponent_rows, hero_rows)
    context = dict(template)
    context.update({
        "board": "".join(pair["board"]),
        "range0_rows": ranges[0], "range1_rows": ranges[1],
        "range0": _range_text(ranges[0]), "range1": _range_text(ranges[1]),
        "hero_hand": "".join(hero),
        "hero_rank": list(pair["rank"]),
        "hero_category": CATEGORY_NAMES[pair["rank"][0]],
        "full_house_range_strictly_beaten": pair.get("full_house_range_strictly_beaten"),
        "board_wide_absolute_nuts_rank": list(board_absolute),
        "hero_compatible_best_opponent_rank": list(compatible_best),
        "absolute_nuts_rank": list(board_absolute),
        "absolute_nuts": pair["rank"] >= compatible_best,
        "category_max_full_house_rank": (
            list(independent_category_maximum(tuple(pair["board"]), 6))
            if independent_category_maximum(tuple(pair["board"]), 6) else None
        ),
        "board_family_key": pair["board_family_key"],
        "board_seed": board_seed, "range_seed": range_seed,
        "blocker_variant_seed": board_seed + (0 if variant == "high_blocker" else 1),
        "raw_removed_range_mass": pair[f"{variant.split('_')[0]}_removed_range_mass"],
        "compatible_opponent_mass": pair[f"{variant.split('_')[0]}_compatible_mass"],
        "raw_removed_mass_status": pair["raw_removed_mass_status"],
        "action_history_identity": "unopened_river_root_hero_to_act",
        "semantic_action_scope": "hero_root_only",
        "hero_seat": hero_seat, "opponent_seat": 1 - hero_seat,
        "best_legal_opponent_range_rank": list(max(
            _compatible_opponent_range_ranks(hero, tuple(pair["board"]), pair["opponent"])
        )),
        "weighted_range_effective_nuts_rank": list(max(
            _compatible_opponent_range_ranks(hero, tuple(pair["board"]), pair["opponent"])
        )),
        "first_to_act": hero_seat,
        "pot": pot, "stack": stack, "invested": [0, 0], "big_blind": 2,
        "raise_fractions": [], "min_raise": 2,
        "action_support": {label: {"status": "PENDING_NATIVE_TREE"}
                           for label in design.ACTION_LABELS},
        "native_tree_sha256": None,
        "per_arm_coverage": {},
        "materialization_status": "MATERIALIZED_OUTCOME_BLIND",
    })
    return context


def build_fixture(progress_path: Path | None = None) -> dict[str, Any]:
    abstract = design.build_abstract_design()
    used_board_keys: set[str] = set()
    pairs: dict[str, dict[str, Any]] = {}
    unsupported: dict[str, str] = {}
    family_search: dict[str, dict[str, Any]] = {}
    for template in abstract["contexts"]:
        if template["design_slot"] != "positive_context_slot":
            continue
        pair_id = template["matched_pair_id"]
        if pair_id in pairs:
            continue
        if template["stratum"] in unsupported:
            family_search[pair_id] = {
                "status": "UNSUPPORTED_BY_STRUCTURAL_PREFLIGHT", "attempts": 0,
                "budget": MAX_BOARD_ATTEMPTS,
                "reason": unsupported[template["stratum"]],
            }
            if progress_path is not None:
                progress = {
                    "generation": "physical-v2.1-generation-6",
                    "protocol_sha256": abstract["design_sha256"],
                    "completed_family_search_records": family_search,
                    "matched_pairs": pairs,
                    "matched_family_count": len(pairs),
                    "unsupported_strata_so_far": unsupported,
                    "candidate_outcomes_read": False,
                }
                progress_path.write_bytes(fixture_bytes(progress))
            continue
        try:
            stratum = template["stratum"]
            family_index = int(pair_id.rsplit("family-", 1)[1]) - 1
            pairs[pair_id] = _find_matched_pair(
                stratum, template["board_seed"], family_index, used_board_keys
            )
            family_search[pair_id] = {
                "status": "MATCHED", "attempts": pairs[pair_id]["search_attempts"],
                "budget": MAX_BOARD_ATTEMPTS,
            }
        except MaterializationError as error:
            unsupported.setdefault(template["stratum"], str(error))
            family_search[pair_id] = {
                "status": "UNSUPPORTED", "attempts": MAX_BOARD_ATTEMPTS,
                "budget": MAX_BOARD_ATTEMPTS, "reason": str(error),
            }
        if progress_path is not None:
            progress = {
                "generation": "physical-v2.1-generation-6",
                "protocol_sha256": abstract["design_sha256"],
                "completed_family_search_records": family_search,
                "matched_pairs": pairs,
                "matched_family_count": len(pairs),
                "unsupported_strata_so_far": unsupported,
                "candidate_outcomes_read": False,
            }
            progress_path.write_bytes(fixture_bytes(progress))
        state = family_search[pair_id]["status"]
        print(f"{pair_id}: {state} after {family_search[pair_id]['attempts']} board proposals",
              file=sys.stderr, flush=True)

    # A failed family makes its entire stratum unsupported; do not retain an
    # earlier family from that stratum as a silently incomplete sample.
    pairs = {pair_id: pair for pair_id, pair in pairs.items()
             if not any(f"-{stratum}-family-" in pair_id for stratum in unsupported)}

    contexts: list[dict[str, Any]] = []
    for template in abstract["contexts"]:
        if template["design_slot"] == "positive_context_slot":
            pair = pairs.get(template["matched_pair_id"])
            if pair is None:
                row = dict(template)
                row.update({"materialization_status": "UNSUPPORTED",
                            "unsupported_reason": unsupported.get(
                                template["stratum"], "matched pair was not generated"),
                            "per_arm_coverage": {},
                            "range0": None, "range1": None, "board": None})
                contexts.append(row)
                continue
            hero_seat = template["board_seed"] % 2
            context = _context_from_pair(
                template, pair, variant=template["blocker_variant"],
                hero_seat=hero_seat, board_seed=template["board_seed"],
                range_seed=template["range_seed"], pot=52 + template["board_seed"] % 21,
                stack=96 + template["board_seed"] % 49,
            )
            _validate_context(context)
            for arm, in_scope in template["designed_arm_scope"].items():
                context["per_arm_coverage"][arm] = {
                    "semantic_selector_scope": in_scope,
                    "selector_eligible_hero_mass": "1" if in_scope else "0",
                    "compatible_opponent_mass": str(context["compatible_opponent_mass"]),
                    "semantic_eligible_joint_mass": str(context["compatible_opponent_mass"])
                    if in_scope else "0",
                    "exact_action_mapping_status": "PENDING_NATIVE_TREE",
                    "structural_eligibility_status": "PENDING_ACTION_MAPPING" if in_scope else "OUT_OF_SCOPE",
                    "realized_intervention_coverage": "NOT EXECUTED",
                }
            contexts.append(context)
        else:
            seed = template["range_seed"]
            board = _canonical_cards(tuple(_deterministic_sample(
                DECK, 5, seed, "negative-control/board"
            )))
            live = [card for card in DECK if card not in board]
            hero = _canonical_cards(tuple(_deterministic_sample(
                live, 4, seed, "negative-control/hero"
            )))
            opponent = _opponent_range(board, template["range_seed"] + 17)
            hero_rows = _weighted_range([hero])
            opponent_rows = _weighted_range(opponent)
            hero_seat = template["board_seed"] % 2
            ranges = (hero_rows, opponent_rows) if hero_seat == 0 else (opponent_rows, hero_rows)
            _, compatible_opponent_mass = _raw_removed_mass(hero, opponent)
            row = dict(template)
            row.update({
                "board": "".join(board), "board_family_key": _board_key(board),
                "range0_rows": ranges[0], "range1_rows": ranges[1],
                "range0": _range_text(ranges[0]), "range1": _range_text(ranges[1]),
                "hero_hand": "".join(hero), "hero_rank": list(independent_best_hand(hero, board)),
                "hero_category": CATEGORY_NAMES[independent_best_hand(hero, board)[0]],
                "board_wide_absolute_nuts_rank": list(independent_absolute_nuts(board)),
                "hero_compatible_best_opponent_rank": list(
                    independent_compatible_nuts(board, hero)
                ),
                "absolute_nuts_rank": list(independent_absolute_nuts(board)),
                "absolute_nuts": (independent_best_hand(hero, board) >=
                                  independent_compatible_nuts(board, hero)),
                "category_max_full_house_rank": (
                    list(independent_category_maximum(board, 6))
                    if independent_category_maximum(board, 6) else None
                ),
                "best_legal_opponent_range_rank": list(max(
                    _compatible_opponent_range_ranks(hero, board, opponent)
                )),
                "weighted_range_effective_nuts_rank": list(max(
                    _compatible_opponent_range_ranks(hero, board, opponent)
                )),
                "compatible_opponent_mass": compatible_opponent_mass,
                "hero_seat": hero_seat, "opponent_seat": 1 - hero_seat,
                "first_to_act": hero_seat, "action_history_identity": "unopened_river_root_hero_to_act",
                "semantic_action_scope": "negative_control_outside_all_registered_strata",
                "pot": 52 + template["board_seed"] % 21,
                "stack": 96 + template["board_seed"] % 49,
                "invested": [0, 0], "big_blind": 2, "raise_fractions": [], "min_raise": 2,
                "action_support": {label: {"status": "PENDING_NATIVE_TREE"}
                                   for label in design.ACTION_LABELS},
                "native_tree_sha256": None, "materialization_status": "MATERIALIZED_OUTCOME_BLIND",
                "per_arm_coverage": {
                    arm: {"semantic_selector_scope": False,
                          "selector_eligible_hero_mass": "0",
                          "compatible_opponent_mass": str(compatible_opponent_mass),
                          "semantic_eligible_joint_mass": "0",
                          "exact_action_mapping_status": "PENDING_NATIVE_TREE",
                      "structural_eligibility_status": "CONTROL_DESIGN_SCOPE_FALSE; PHYSICAL_SELECTOR_VERIFICATION_PENDING",
                          "realized_intervention_coverage": "NOT EXECUTED"}
                    for arm in design.SELECTIVE_ARMS
                },
            })
            _validate_context(row)
            contexts.append(row)

    statuses = {
        stratum: ("UNSUPPORTED" if stratum in unsupported else
                  "MATERIALIZED_RAW_BLOCKER_PAIR; CALL_CLASS_PENDING_NATIVE_POLICY")
        for stratum in design.STRATA
    }
    history_path = (Path(__file__).resolve().parents[2] /
        "research/strategy_generalization/fixtures/"
        "prospective-economic-factorial-v21-physical-generation-history.json")
    history = json.loads(history_path.read_text(encoding="utf-8"))
    superseded_fixture_id = "prospective-economic-factorial-v21-physical-generation-5.json"
    superseded_fixture_sha256 = next(
        item["artifact_sha256"] for item in history["generations"]
        if item["artifact_id"] == superseded_fixture_id
    )
    return {
        "schema": "pe-555-prospective-economic-factorial-fixture/v2.1",
        "materialization_generation": "physical-v2.1-generation-6",
        "supersedes_fixture": superseded_fixture_id,
        "supersedes_fixture_sha256": superseded_fixture_sha256,
        "protocol_sha256": abstract["design_sha256"],
        "parent_lineage": abstract["parent_lineage"],
        "materializer_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "independent_oracle_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "ranker_source_sha256": hashlib.sha256(Path(rows_export.__file__).read_bytes()).hexdigest(),
        "board_search": {
            "candidate_board_cap_per_family": MAX_BOARD_ATTEMPTS,
            "candidate_board_cap_is_new_outcome_blind_assumption": True,
            "proposal_method": "stratum-targeted deterministic board-shape proposals; SHA-256 domain-separated keyed card ordering within each shape",
            "proposal_seed": "abstract board_seed domain-separates each family; proposal/core/side indexes form independent SHA-256 domains",
            "candidate_order": "attempt indices 0..9999; canonical duplicate boards and boards already used by earlier families are rejected",
            "shape_constraints": {
                "quads": "three board cards share a rank",
                "full_house": "two board pairs of distinct ranks",
                "flush": "three board cards share a suit",
                "straight_flush": "three consecutive board ranks share a suit",
                "straight": "three board ranks sampled from one five-rank run",
                "other_strata": "uniform five-card board proposal",
                "nut_full_house_development_family_1": {
                    "board": list(NUT_FULL_HOUSE_WITNESS_BOARD),
                    "hero_witness": list(NUT_FULL_HOUSE_WITNESS_HERO),
                    "reason": "outcome-blind constructive witness independently verified against every legal hero-compatible opponent holding",
                },
            },
            "acceptance": "exact PLO4 two-private/three-board rank gate, exact named stratum gate, same-core equal-rank hero pair, positive compatible opponent mass, and strictly different raw card-collision mass",
            "family_search_records": family_search,
        },
        "execution_status": "NOT EXECUTABLE: NATIVE TREES AND ACTION IDS NOT BOUND",
        "independent_oracle": {
            "implementation": "standalone independent_five_card_value, independent_best_hand, and compatible/range gates",
            "rule": "enumerate exactly two private cards and three board cards",
            "crosscheck": "generated hero/opponent ranks are cross-checked against solver_profile_rows.omaha_best_value; no evaluator code is shared",
        },
        "stratum_status": statuses,
        "unsupported_reasons": unsupported,
        "counts": {
            "planned_board_family_units": len({row.get("board_family_id") for row in contexts
                                                if row.get("design_slot") == "positive_context_slot"}),
            "materialized_board_family_units": len(pairs),
            "positive_context_slots": sum(row.get("design_slot") == "positive_context_slot"
                                          for row in contexts),
            "negative_control_slots": sum(row.get("design_slot") == "negative_abstention_control_slot"
                                           for row in contexts),
            "materialized_contexts": sum(row.get("materialization_status") ==
                                         "MATERIALIZED_OUTCOME_BLIND" for row in contexts),
        },
        "scope_shortfall": {
            "unresolved_board_families": 72 - len(pairs),
            "unresolved_positive_context_slots": 144 - 2 * len(pairs),
            "fraction_of_board_families_unresolved": (72 - len(pairs)) / 72,
            "unresolved_strata": sorted(unsupported),
        },
        "candidate_outcomes_read": False,
        "oracle_witnesses": {
            "nut_full_house": {
                "board": list(NUT_FULL_HOUSE_WITNESS_BOARD),
                "hero": list(NUT_FULL_HOUSE_WITNESS_HERO),
                "hero_rank": list(independent_best_hand(
                    NUT_FULL_HOUSE_WITNESS_HERO, NUT_FULL_HOUSE_WITNESS_BOARD
                )),
                "best_compatible_opponent_rank": list(independent_compatible_nuts(
                    NUT_FULL_HOUSE_WITNESS_BOARD, NUT_FULL_HOUSE_WITNESS_HERO
                )),
                "compatible_opponent_private_card_count": 43,
                "exhaustive_two_private_pair_count": 903,
                "board_triple_count_per_private_pair": 10,
                "rank_tie_four_card_holdings_independent_audit": 820,
            },
        },
        "contexts": contexts,
    }


def fixture_bytes(document: dict[str, Any]) -> bytes:
    return (json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False,
                       allow_nan=False) + "\n").encode("utf-8")


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()
