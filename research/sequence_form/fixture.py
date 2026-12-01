"""Load bounded sequence-form poker fixtures with reproducible provenance."""

import hashlib
import json
import math
import sys
from pathlib import Path

import pyspiel

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.common.fixture import load_game as load_shared_game


DEFAULT_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "weighted_nlhe_river_v1.json"
)
_RANKS = "23456789TJQKA"
_SUITS = "cdhs"
_HAND_COUNT = 52 * 51 // 2


def _card_id(card):
    if not isinstance(card, str) or len(card) != 2:
        raise ValueError("fixture cards must use two-character rank/suit notation")
    rank, suit = card[0].upper(), card[1].lower()
    if rank not in _RANKS or suit not in _SUITS:
        raise ValueError("invalid fixture card: " + card)
    return _RANKS.index(rank) * 4 + _SUITS.index(suit)


def _hand_reach_index(card_a, card_b):
    """Match OpenSpiel universal_poker's two-card reach-vector ordering."""
    suits = 4
    rank_a, suit_a = divmod(card_a, suits)
    rank_b, suit_b = divmod(card_b, suits)
    ordering_a = (rank_a, suits - 1 - suit_a)
    ordering_b = (rank_b, suits - 1 - suit_b)
    if ordering_b < ordering_a:
        card_a, card_b = card_b, card_a
        rank_a, suit_a, rank_b, suit_b = rank_b, suit_b, rank_a, suit_a
    lesser_suit = suits - 1 - suit_a
    higher_suit = suits - 1 - suit_b
    i = rank_a * suits + lesser_suit
    j = rank_b * suits + higher_suit
    return i * (2 * 52 - i - 3) // 2 + j - 1


def _weighted_game(manifest, game_name):
    game_spec = manifest.get("game")
    parameters = manifest.get("parameters")
    ranges = manifest.get("weighted_ranges")
    if not isinstance(game_spec, dict) or not isinstance(parameters, dict):
        raise ValueError("weighted fixture must define game and parameters objects")
    if not isinstance(ranges, list) or len(ranges) != 2:
        raise ValueError("weighted fixture must define exactly two player ranges")
    fixture_game = game_spec.get("open_spiel_name")
    if fixture_game != "universal_poker":
        raise ValueError("weighted sequence-form poker fixtures require universal_poker")
    fixture_id = manifest.get("fixture_id")
    if not isinstance(fixture_id, str) or not fixture_id:
        raise ValueError("weighted fixture must define a nonempty fixture_id")
    if (game_spec.get("players") != 2 or game_spec.get("dynamics") != "sequential"
            or game_spec.get("utility") != "zero_sum"):
        raise ValueError("weighted fixture metadata must declare two-player sequential zero-sum")
    if game_name is not None and game_name != fixture_game:
        raise ValueError("requested game does not match weighted fixture game")
    required = {"numPlayers": 2, "numHoleCards": 2, "numSuits": 4, "numRanks": 13}
    if any(parameters.get(key) != value for key, value in required.items()):
        raise ValueError("weighted NLHE fixtures require a 52-card, two-player deck")
    if parameters.get("bettingAbstraction") not in ("fc", "fcpa", "fchpa", "fullgame"):
        raise ValueError("weighted fixture declares an unsupported betting abstraction")
    board_cards = game_spec.get("board_cards")
    if not isinstance(board_cards, list) or len(board_cards) not in (4, 5):
        raise ValueError("weighted NLHE fixtures require a turn or river board")
    board_ids = [_card_id(card) for card in board_cards]
    if len(set(board_ids)) != len(board_ids):
        raise ValueError("river board contains duplicate cards")

    reaches = [0.0] * (_HAND_COUNT * 2)
    parsed_ranges = [[], []]
    for player, player_range in enumerate(ranges):
        if not isinstance(player_range, list) or not player_range:
            raise ValueError("each weighted range must contain at least one hand")
        seen_hands = set()
        for hand in player_range:
            if not isinstance(hand, dict) or not isinstance(hand.get("cards"), list):
                raise ValueError("each range entry must define a cards array")
            cards = hand["cards"]
            if len(cards) != 2:
                raise ValueError("NLHE range entries must contain two cards")
            card_ids = tuple(_card_id(card) for card in cards)
            if card_ids[0] == card_ids[1]:
                raise ValueError("a private hand cannot contain a duplicate card")
            canonical = tuple(sorted(card_ids))
            if canonical in seen_hands:
                raise ValueError("weighted range contains a duplicate hand")
            seen_hands.add(canonical)
            weight = hand.get("weight")
            if (isinstance(weight, bool) or not isinstance(weight, (int, float))
                    or not math.isfinite(weight) or weight < 0.0):
                raise ValueError("hand weights must be finite and nonnegative")
            if any(card in board_ids for card in card_ids):
                raise ValueError("a private hand cannot contain a river board card")
            parsed_ranges[player].append((card_ids, float(weight)))
            reaches[player * _HAND_COUNT + _hand_reach_index(*card_ids)] = float(weight)

    for player_range in parsed_ranges:
        if not any(weight > 0.0 for _, weight in player_range):
            raise ValueError("each weighted range must contain positive mass")
    if not any(
            weight_0 > 0.0 and weight_1 > 0.0
            and not set(cards_0).intersection(cards_1)
            for cards_0, weight_0 in parsed_ranges[0]
            for cards_1, weight_1 in parsed_ranges[1]):
        raise ValueError("weighted ranges have no compatible legal hand pair")

    parameters = dict(parameters)
    parameters["boardCards"] = "".join(board_cards)
    parameters["handReaches"] = " ".join(str(value) for value in reaches)
    game = pyspiel.load_game(fixture_game, parameters)
    provenance = {
        "fixture_id": manifest.get("fixture_id"),
        "fixture_sha256": manifest["_sha256"],
        "manifest": manifest["_path"],
        "source": game_spec.get("source"),
    }
    return game, provenance


def load_sequence_form_game(game_name=None, fixture_path=None):
    """Load shared game manifests or hand-readable weighted river fixtures."""
    fixture_file = Path(fixture_path) if fixture_path else None
    if fixture_file is None and game_name in (None, "kuhn_poker"):
        return load_shared_game(game_name)
    if fixture_file is None:
        return load_shared_game(game_name)
    raw = fixture_file.read_bytes()
    try:
        manifest = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid sequence-form fixture: {}".format(error)) from error
    if "weighted_ranges" not in manifest:
        return load_shared_game(game_name, fixture_path)
    manifest["_sha256"] = hashlib.sha256(raw).hexdigest()
    manifest["_path"] = str(fixture_file)
    return _weighted_game(manifest, game_name)
