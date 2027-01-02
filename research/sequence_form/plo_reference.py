"""Independent weighted Omaha-high deal and showdown reference.

This module deliberately lives in the research oracle. It does not call the
production evaluator or OpenSpiel's Hold'em-only subgame reach encoding.
"""

from collections import Counter
import hashlib
import itertools
import json
import math
from pathlib import Path


RANKS = "23456789TJQKA"
SUITS = "cdhs"
DECK = tuple(rank + suit for rank in RANKS for suit in SUITS)


def _card(card):
    if not isinstance(card, str) or len(card) != 2:
        raise ValueError("cards must use two-character rank/suit notation")
    rank, suit = card[0].upper(), card[1].lower()
    if rank not in RANKS or suit not in SUITS:
        raise ValueError("invalid card: " + card)
    return rank + suit


def _rank_five(cards):
    ranks = sorted((RANKS.index(card[0]) + 2 for card in cards), reverse=True)
    suits = [card[1] for card in cards]
    counts = Counter(ranks)
    groups = sorted(((count, rank) for rank, count in counts.items()), reverse=True)
    unique = sorted(counts, reverse=True)
    straight_high = 0
    if len(unique) == 5:
        straight_ranks = unique + ([1] if unique[0] == 14 else [])
        for start in range(len(straight_ranks) - 4):
            window = straight_ranks[start:start + 5]
            if window[0] - window[-1] == 4:
                straight_high = window[0]
                break
    flush = len(set(suits)) == 1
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
        return (3, groups[0][1], *sorted(
            (rank for rank in ranks if rank != groups[0][1]), reverse=True))
    if groups[0][0] == 2 and groups[1][0] == 2:
        pairs = sorted((groups[0][1], groups[1][1]), reverse=True)
        kicker = next(rank for rank in ranks if rank not in pairs)
        return (2, *pairs, kicker)
    if groups[0][0] == 2:
        pair = groups[0][1]
        return (1, pair, *sorted(
            (rank for rank in ranks if rank != pair), reverse=True))
    return (0, *ranks)


def omaha_high_rank(hole_cards, board_cards):
    """Return the exact Omaha-high rank, using exactly two hole and three board cards."""
    hole = tuple(_card(card) for card in hole_cards)
    board = tuple(_card(card) for card in board_cards)
    if len(hole) not in (4, 5, 6):
        raise ValueError("Omaha ranges require four, five, or six hole cards")
    if len(board) != 5:
        raise ValueError("Omaha showdown evaluation requires a five-card board")
    if len(set(hole + board)) != len(hole) + len(board):
        raise ValueError("a showdown cannot contain duplicate cards")
    return max(_rank_five(hole_pair + board_triple)
               for hole_pair in itertools.combinations(hole, 2)
               for board_triple in itertools.combinations(board, 3))


def enumerate_weighted_plo_showdowns(board_cards, weighted_ranges):
    """Enumerate legal weighted PLO4/5/6 river or turn outcomes independently.

    Compatible range weights are combined and normalized in log space. On a turn board,
    each remaining river is conditionally uniform for each compatible private
    hand pair. The returned probabilities sum to one.
    """
    board = tuple(_card(card) for card in board_cards)
    if len(board) not in (4, 5):
        raise ValueError("weighted PLO fixtures require a four- or five-card board")
    if len(set(board)) != len(board):
        raise ValueError("board contains duplicate cards")
    if not isinstance(weighted_ranges, list) or len(weighted_ranges) != 2:
        raise ValueError("weighted PLO fixtures require exactly two player ranges")

    parsed = []
    hole_count = None
    for player_range in weighted_ranges:
        if not isinstance(player_range, list) or not player_range:
            raise ValueError("each weighted range must be a nonempty array")
        player_hands = []
        seen = set()
        for entry in player_range:
            if not isinstance(entry, dict) or not isinstance(entry.get("cards"), list):
                raise ValueError("each range entry must define a cards array")
            hand = tuple(_card(card) for card in entry["cards"])
            if len(hand) not in (4, 5, 6):
                raise ValueError("PLO range entries require four, five, or six cards")
            if hole_count is None:
                hole_count = len(hand)
            if len(hand) != hole_count:
                raise ValueError("both players must use the same number of hole cards")
            if len(set(hand)) != len(hand):
                raise ValueError("a private hand cannot contain duplicate cards")
            canonical = tuple(sorted(hand))
            if canonical in seen:
                raise ValueError("weighted range contains a duplicate hand")
            seen.add(canonical)
            weight = entry.get("weight")
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise ValueError("hand weights must be finite and nonnegative")
            try:
                weight = float(weight)
            except OverflowError as error:
                raise ValueError("hand weights must be finite and nonnegative") from error
            if not math.isfinite(weight) or weight < 0.0:
                raise ValueError("hand weights must be finite and nonnegative")
            if set(hand).intersection(board):
                raise ValueError("a private hand cannot contain a board card")
            player_hands.append((hand, weight))
        if not any(weight > 0.0 for _, weight in player_hands):
            raise ValueError("each weighted range must contain positive mass")
        parsed.append(player_hands)

    compatible = []
    for hand0, weight0 in parsed[0]:
        for hand1, weight1 in parsed[1]:
            if weight0 == 0.0 or weight1 == 0.0:
                continue
            if set(hand0).intersection(hand1):
                continue
            compatible.append((hand0, hand1, math.log(weight0) + math.log(weight1)))
    if not compatible:
        raise ValueError("weighted ranges have no compatible positive-mass hand pair")
    # Normalize in log space so finite positive inputs cannot overflow or
    # underflow merely because the unnormalized range products are extreme.
    max_log_weight = max(log_weight for _, _, log_weight in compatible)
    scaled_pair_weights = [math.exp(log_weight - max_log_weight)
                           for _, _, log_weight in compatible]
    total_scaled_weight = math.fsum(scaled_pair_weights)
    if not math.isfinite(total_scaled_weight) or total_scaled_weight <= 0.0:
        raise ValueError("weighted ranges have no compatible positive-mass hand pair")
    compatible = [
        (hand0, hand1, scaled_weight / total_scaled_weight)
        for (hand0, hand1, _), scaled_weight in zip(compatible, scaled_pair_weights)
    ]

    outcomes = []
    for hand0, hand1, pair_probability in compatible:
        dead = set(board + hand0 + hand1)
        rivers = tuple(card for card in DECK if card not in dead) if len(board) == 4 else (None,)
        deal_probability = pair_probability / len(rivers)
        for river in rivers:
            final_board = board + (() if river is None else (river,))
            rank0 = omaha_high_rank(hand0, final_board)
            rank1 = omaha_high_rank(hand1, final_board)
            payoff0 = (1.0 if rank0 > rank1 else -1.0 if rank0 < rank1 else 0.0)
            outcomes.append({
                "player_0_cards": hand0,
                "player_1_cards": hand1,
                "river": river,
                "probability": deal_probability,
                "player_0_rank": rank0,
                "player_1_rank": rank1,
                "player_0_payoff": payoff0,
            })

    probability_sum = sum(outcome["probability"] for outcome in outcomes)
    if not math.isfinite(probability_sum) or abs(probability_sum - 1.0) > 1e-12:
        raise RuntimeError("independent weighted deal probabilities do not sum to one")
    expected_payoff = sum(outcome["probability"] * outcome["player_0_payoff"]
                          for outcome in outcomes)
    return {
        "hole_card_count": hole_count,
        "compatible_hand_pairs": len(compatible),
        "terminal_deals": len(outcomes),
        "probability_sum": probability_sum,
        "expected_player_0_payoff": expected_payoff,
        "outcomes": outcomes,
    }


def load_weighted_plo_fixture(fixture_path, max_hand_pairs=None):
    """Load a versioned PLO manifest and evaluate its turn/river scenarios."""
    path = Path(fixture_path)
    raw = path.read_bytes()
    try:
        manifest = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid PLO fixture manifest: {}".format(error)) from error
    if not isinstance(manifest, dict):
        raise ValueError("PLO fixture manifest root must be an object")
    fixture_id = manifest.get("fixture_id")
    game = manifest.get("game")
    parameters = manifest.get("parameters")
    scenarios = manifest.get("scenarios")
    if not isinstance(fixture_id, str) or not fixture_id:
        raise ValueError("PLO fixture must define a nonempty fixture_id")
    if not isinstance(game, dict) or not isinstance(parameters, dict):
        raise ValueError("PLO fixture must define game and parameters objects")
    if (game.get("variant") != "pot-limit omaha high"
            or game.get("players") != 2
            or game.get("dynamics") != "sequential"
            or game.get("utility") != "zero_sum"):
        raise ValueError("PLO fixture must describe a two-player sequential zero-sum game")
    hole_count = parameters.get("numHoleCards")
    if hole_count not in (4, 5, 6):
        raise ValueError("PLO fixture numHoleCards must be four, five, or six")
    if parameters.get("deck") != "standard_52_card":
        raise ValueError("PLO fixture deck must be standard_52_card")
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("PLO fixture must define at least one scenario")
    if max_hand_pairs is not None:
        # Bound showdown enumeration before expanding any scenario.
        pairs = 0
        for scenario in scenarios:
            ranges = scenario.get("weighted_ranges") if isinstance(scenario, dict) else None
            if not isinstance(ranges, list) or len(ranges) != 2 or not all(isinstance(r, list) for r in ranges):
                raise ValueError("fixture requires two weighted ranges")
            pairs += len(ranges[0]) * len(ranges[1])
        if max_hand_pairs < 1 or pairs > max_hand_pairs:
            raise ValueError("fixture exceeds hand-pair expansion budget")

    reports = []
    seen_streets = set()
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            raise ValueError("each PLO scenario must be an object")
        street = scenario.get("street")
        board = scenario.get("board_cards")
        if street not in ("turn", "river") or not isinstance(board, list):
            raise ValueError("PLO scenarios must define turn or river board cards")
        if street in seen_streets:
            raise ValueError("PLO fixture contains a duplicate street scenario")
        if len(board) != (4 if street == "turn" else 5):
            raise ValueError("PLO scenario board length does not match its street")
        seen_streets.add(street)
        report = enumerate_weighted_plo_showdowns(board, scenario.get("weighted_ranges"))
        if report["hole_card_count"] != hole_count:
            raise ValueError("PLO range hand size does not match numHoleCards")
        reports.append({
            "street": street,
            "board_cards": tuple(_card(card) for card in board),
            **report,
        })

    if seen_streets != {"turn", "river"}:
        raise ValueError("PLO fixture must define exactly one turn and one river scenario")

    return {
        "fixture_id": fixture_id,
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "manifest": str(path),
        "source": game.get("source"),
        "hole_card_count": hole_count,
        "scenarios": reports,
    }
