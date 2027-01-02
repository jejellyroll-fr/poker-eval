#
# Copyright (C) 2007, 2008 Loic Dachary <loic@dachary.org>
# Copyright (C) 2004, 2005, 2006 Mekensleep
#
# Mekensleep
# 24 rue vieille du temple
# 75004 Paris
#       licensing@mekensleep.com
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, write to the Free Software
# Foundation, Inc., 51 Franklin St, Fifth Floor, Boston, MA  02110-1301, USA.
#
# Authors:
#  Loic Dachary <loic@dachary.org>
#
# 
import math
import re
import sys

# CMake builds the native extension as ``pypokereval``.  Importing that stable
# module name keeps the Python wrapper independent of the interpreter's patch
# version and matches the name exported by PyInit_pypokereval.
import pypokereval as _pokereval



if sys.version_info[0] < 3:
    from types import ListType, TupleType
else:
    ListType, TupleType = list, tuple
    xrange = range

def seed(seed):
    """Module-level alias of PokerEval.seed: set the Monte Carlo base seed."""
    _pokereval.set_base_seed(seed)



# Explicit ranking rules are separate from the historical game/equity API.
# Each legacy game listed below has its own dealing constraints.
_SHORTDECK_PROFILES_V1 = {
    "short_deck_trips_first_v1": 1,
    "short_deck_straight_first_v1": 2,
}

_SPLIT_DRAW_PROFILES_V1 = {
    "badacey_a5_v1": 1,
    "badeucey_27_v1": 2,
}

_RANK_RULES_V1 = {
    **{name: ((), "composite", (5, 5), ()) for name in _SPLIT_DRAW_PROFILES_V1},
    **{name: ((), "higher", (5, 7), ()) for name in _SHORTDECK_PROFILES_V1},
    "high": (("hi", "standard_high"), "higher", (5, 7), ("holdem", "omaha", "7stud")),
    "low_8": (("eight_or_better", "a5_8"), "lower", (5, 7), ("holdem8", "omaha8", "7stud8")),
    "a5": (("a5_low", "ace_to_five"), "lower", (5, 7), ("a5_triple_draw",)),
    "razz": (("a5_razz",), "lower", (5, 7), ("razz",)),
    "low_27": (("27", "27_lowball", "lowball27"), "lower", (5, 7), ("lowball27", "27_triple_draw")),
    "razz_27": (("27_razz",), "lower", (5, 7), ()),
    "badugi": (("classic_badugi",), "lower", (4, 4), ("badugi",)),
}


def _ranking_rule(rule, version):
    if type(version) is not int or version != 1:
        raise NotImplementedError("unsupported ranking API version")
    if not isinstance(rule, str):
        raise TypeError("rule must be a string")
    name = rule.lower()
    for canonical, (aliases, direction, counts, games) in _RANK_RULES_V1.items():
        if name == canonical or name in aliases:
            return canonical, direction, counts
    raise NotImplementedError("unsupported ranking rule: " + rule)


def _ranking_cards(cards):
    if not isinstance(cards, (list, tuple)):
        raise TypeError("cards must be a list or tuple")
    result = []
    for card in cards:
        if isinstance(card, str):
            if len(card) != 2 or not card.isascii() or card == "__":
                raise ValueError("invalid or unknown card: " + card)
            try:
                card = _pokereval.string2card(card)
            except RuntimeError as exc:
                raise ValueError("invalid card") from exc
        elif type(card) is not int:
            raise TypeError("card must be a string or integer")
        if not 0 <= card < 52:
            raise ValueError("invalid or unknown card")
        result.append(card)
    return result


class PokerEval:
    """\
Evaluate the strengh of a poker hand for a given poker variant.
In all methods, when a list of cards is to be provided (for instance
with the "hand" argument of the "best" method), each member of the
list may be a number or a string designating a card according to
the following table:

       2h/00  2d/13  2c/26  2s/39
       3h/01  3d/14  3c/27  3s/40
       4h/02  4d/15  4c/28  4s/41
       5h/03  5d/16  5c/29  5s/42
       6h/04  6d/17  6c/30  6s/43
       7h/05  7d/18  7c/31  7s/44
       8h/06  8d/19  8c/32  8s/45
       9h/07  9d/20  9c/33  9s/46
       Th/08  Td/21  Tc/34  Ts/47
       Jh/09  Jd/22  Jc/35  Js/48
       Qh/10  Qd/23  Qc/36  Qs/49
       Kh/11  Kd/24  Kc/37  Ks/50
       Ah/12  Ad/25  Ac/38  As/51

The string __ (two underscore) or the number 255 are placeholders
meaning that the card is unknown.
"""

    @staticmethod
    def ranking_capabilities(version=1):
        """Describe explicit ranking rules and their legacy equity game names."""
        _ranking_rule("high", version)
        rules = {}
        for name, (aliases, direction, counts, games) in _RANK_RULES_V1.items():
            rules[name] = {
                "aliases": list(aliases),
                "direction": direction,
                "hand_cards": (0, 7) if name in _SHORTDECK_PROFILES_V1 else counts,
                "omaha_board": name in ("high", "low_8"),
                "omaha_cards": ({"hand_cards": (4, 6), "board_cards": (3, 5)}
                                if name in ("high", "low_8") else None),
                "operations": {
                    "rank": True, "winners": bool(games),
                    "exact_equity": bool(games) or name in _SHORTDECK_PROFILES_V1 or name in _SPLIT_DRAW_PROFILES_V1,
                    "sampled_equity": bool(games) or name in _SHORTDECK_PROFILES_V1 or name in _SPLIT_DRAW_PROFILES_V1,
                },
                "legacy_games": list(games),
                "profile": ({"deck": "short_36", "ace": "high_or_a6789",
                    "equity_method": "shortdeck_equity", "rank_total_cards": (5, 7),
                    "rank_board_cards": (0, 5), "unknown_pockets": False,
                    "profiles": {"trips_before_straight": name == "short_deck_trips_first_v1",
                                 "flush_before_full_house": True}} if name in _SHORTDECK_PROFILES_V1 else
                    {"deck": "standard_52",
                     "badugi_ace": "low" if name == "badacey_a5_v1" else "high",
                     "low_ace": "low" if name == "badacey_a5_v1" else "high",
                     "low_qualification": "none", "equity_method": "split_equity",
                     "unknown_pockets": True} if name in _SPLIT_DRAW_PROFILES_V1 else None),
            }
        return {"version": 1, "rules": rules}

    def rank(self, rule, hand, board=None, *, version=1):
        """Rank known cards under an explicit rule. See docs/python-ranking.md.

        Results have status evaluated, unqualified or insufficient_cards.
        Lower values win for low rules, higher values for high. Values are
        comparable only within the same rule and API version.
        """
        name, direction, (minimum, maximum) = _ranking_rule(rule, version)
        hand = _ranking_cards(hand)
        board = _ranking_cards([] if board is None else board)
        if len(set(hand + board)) != len(hand + board):
            raise ValueError("duplicate card")
        result = {"version": 1, "rule": name, "status": "insufficient_cards",
                  "value": None, "direction": direction, "cards": []}
        if name in _SPLIT_DRAW_PROFILES_V1:
            if board or len(hand) > 5:
                raise ValueError("split draw requires five cards and no board")
            if len(hand) < 5:
                return result
            badugi_value, badugi_cards, low_value, low_cards = (
                _pokereval.split_rank_native(_SPLIT_DRAW_PROFILES_V1[name], hand))
            low_rule = "a5" if name == "badacey_a5_v1" else "low_27"
            # Badacey plays both halves ace low, Badeucey both ace high.
            ace = "low" if name == "badacey_a5_v1" else "high"
            result.update(status="evaluated", components={
                "badugi": {"value": badugi_value, "direction": "higher",
                           "cards": badugi_cards, "ace": ace},
                low_rule: {"value": low_value, "direction": "lower",
                           "cards": low_cards, "ace": "low" if low_rule == "a5" else "high",
                           "qualification": "none"},
            })
            return result
        if name in _SHORTDECK_PROFILES_V1:
            if len(board) > 5 or len(hand + board) > 7:
                raise ValueError("invalid Short Deck card count")
            if any(card % 13 < 4 for card in hand + board):
                raise ValueError("Short Deck excludes ranks two through five")
            if len(hand + board) < 5:
                return result
            value, selected = _pokereval.shortdeck_rank_native(
                _SHORTDECK_PROFILES_V1[name], hand + board)
            result.update(status="evaluated", value=value, cards=selected)
            return result
        if board and name not in ("high", "low_8"):
            raise ValueError("board is unavailable for this rule")
        if board:
            if len(hand) > 6 or len(board) > 5:
                raise ValueError("Omaha requires 4 to 6 hole and 3 to 5 board cards")
            if len(hand) < 4 or len(board) < 3:
                return result
        else:
            if len(hand) > maximum:
                raise ValueError("too many cards for " + name)
            if len(hand) < minimum:
                return result
        if name in ("high", "low_8"):
            value, description = _pokereval.eval_hand(
                "hi" if name == "high" else "low", hand, board)
            if description[0] == "Nothing":
                result["status"] = "unqualified"
                return result
            selected = description[1:]
        else:
            native_rule = ("a5" if name in ("a5", "razz") else
                           "low_27" if name in ("low_27", "razz_27") else "badugi")
            value, selected = _pokereval.rank_low_native(native_rule, hand)
        result.update(status="evaluated", value=value, cards=selected)
        return result

    def shortdeck_equity(self, rule, players, board=None, dead=None, *,
                         samples=0, seed=0, version=1):
        """Evaluate explicit Short Deck equity with fully known two-card pockets.

        Zero samples enumerates every board. Positive samples use a seeded
        Monte Carlo stream. Shares are exact integer (numerator, denominator)
        pairs, in player order. Unknown cards in pockets are unsupported.
        """
        name, _, _ = _ranking_rule(rule, version)
        if name not in _SHORTDECK_PROFILES_V1:
            raise NotImplementedError("not a Short Deck profile: " + name)
        if type(samples) is not int or not 0 <= samples <= 10000000:
            raise ValueError("samples must be an integer from 0 to 10000000")
        if type(seed) is not int or not 0 <= seed < 2**64:
            raise ValueError("seed must be an unsigned 64-bit integer")
        if not isinstance(players, (list, tuple)):
            raise TypeError("players must be a list or tuple")
        pockets = [_ranking_cards(pocket) for pocket in players]
        return _pokereval.shortdeck_equity_native(
            _SHORTDECK_PROFILES_V1[name], pockets,
            _ranking_cards([] if board is None else board),
            _ranking_cards([] if dead is None else dead), samples, seed)

    def split_rank(self, rule, hand, *, version=1):
        """Rank the two components of a complete Badacey or Badeucey hand."""
        name, _, _ = _ranking_rule(rule, version)
        if name not in _SPLIT_DRAW_PROFILES_V1:
            raise NotImplementedError("not a split draw profile: " + name)
        return self.rank(name, hand, version=version)

    def split_equity(self, rule, players, dead=None, *, samples=0, seed=0, version=1):
        """Return exact share units for split draw, or seeded sampled shares.

        Pockets can contain zero through five known cards. Missing cards are
        drawn without replacement. Zero samples enumerates up to 1,000,000
        deals. Positive samples use a local seeded generator. The denominator
        applies to share_units, and half of it applies to each component.
        """
        name, _, _ = _ranking_rule(rule, version)
        if name not in _SPLIT_DRAW_PROFILES_V1:
            raise NotImplementedError("not a split draw profile: " + name)
        if type(samples) is not int or not 0 <= samples <= 10000000:
            raise ValueError("samples must be an integer from 0 to 10000000")
        if type(seed) is not int or not 0 <= seed < 2**64:
            raise ValueError("seed must be an unsigned 64-bit integer")
        if not isinstance(players, (list, tuple)):
            raise TypeError("players must be a list or tuple")
        pockets = [_ranking_cards(pocket) for pocket in players]
        return _pokereval.split_equity_native(
            _SPLIT_DRAW_PROFILES_V1[name], pockets,
            _ranking_cards([] if dead is None else dead), samples, seed)

    def best(self, side, hand, board=None):
        """\
Return the best five card combination that can be made with the cards
listed in "hand" and, optionally, board. The "side" may be "hi" or
"low". The "board" argument must only be provided for variants where
knowing if a given card is taken from the board or not is significant
(such as Omaha but not Holdem).

A list is returned. The first element is the numerical value
of the hand (better hands have higher values if "side" is "hi" and
lower values if "side" is "low"). The second element is a list whose
first element is the strength of the hand among the following:

Nothing (only if "side" equals "low")
NoPair
TwoPair
Trips
Straight
Flush
FlHouse
Quads
StFlush

The last five elements are numbers describing the best hand properly
sorted (for instance the ace is at the end for no pair if "side" is low or
at the beginning if "side" high).

This uses the standard five-card ranking.  For Sökö, whose four-card flush
and four-card straight have no standard HandVal encoding, use
describe_soko_hand() instead: "best" reports those hands as NoPair.

Examples:

[134414336, ['StFlush', 29, 28, 27, 26, 38]] is the wheel five to ace, clubs
[475920, ['NoPair', 45, 29, 41, 39, 51]] is As, 8s, 5c, 4s, 2s 
[268435455, ['Nothing']] means there is no qualifying low
"""
        if board is None:
            board = []
        if len(hand + board) >= 5:
            return _pokereval.eval_hand(side, hand, board)
        else:
            return False

    def _expand_player_ranges(self, game_name, list_of_player_range_definitions, board_card_strings, dead_card_strings):
        """Expand flat lists of range strings into masks and optional weights.

        Hold'em accepts concrete cards, pairs and two-rank suited/offsuit
        classes. A suffix such as {75%} or {0.5} weights every combo.
        Blocked hands are removed. Invalid expressions are rejected.
        """
        game = game_name.lower()
        compact_game = re.sub(r"[-_\s]", "", game)
        omaha = "omaha" in compact_game or compact_game in ("o", "o8")
        extended = {"omaha5": 5, "o5": 5, "omaha85": 5, "o85": 5,
                    "omaha58": 5, "omaha6": 6, "o6": 6, "omaha86": 6,
                    "o86": 6, "omaha68": 6}.get(
                        re.sub(r"[-_\s]", "", game))
        pineapple = re.sub(r"[-_\s]", "", game) in (
            "pineapple", "pineapple8", "pineapplecrazy", "pineapplelazy",
            "pa", "pa8", "pacrazy", "palazy")
        stud = "stud" in game or game in ("soko", "sökö") or game == "razz"
        blocked = {c.lower() for c in board_card_strings + dead_card_strings}
        suits = "hdcs"
        result = []
        for index, definitions in enumerate(list_of_player_range_definitions):
            if not isinstance(definitions, (list, tuple)):
                raise TypeError(f"Player {index + 1} range must be a list of strings")
            hands = []
            seen_masks = set()
            for definition in definitions:
                if not isinstance(definition, str):
                    raise TypeError(f"Player {index + 1} range entries must be strings")
                match = re.fullmatch(r"([^{}]+)(?:\{([0-9]+(?:\.[0-9]+)?)(%)?\})?", definition.strip())
                if not match:
                    raise ValueError(f"Invalid range expression {definition!r}")
                expression, weight_text, percent = match.groups()
                weight = float(weight_text) / (100 if percent else 1) if weight_text else 1.0
                if not math.isfinite(weight) or weight < 0:
                    raise ValueError(f"Invalid weight in {definition!r}")
                if extended:
                    if not re.fullmatch(rf"(?:[2-9TJQKA][hdcs]){{{extended}}}", expression, re.I):
                        raise ValueError(f"{game_name} requires an explicit {extended}-card pocket")
                    generated = [[expression[i:i+2] for i in range(0, 2 * extended, 2)]]
                elif pineapple:
                    if not re.fullmatch(r"(?:[2-9TJQKA][hdcs]){3}", expression, re.I):
                        raise ValueError(f"{game_name} requires an explicit 3-card pocket")
                    generated = [[expression[i:i+2] for i in range(0, 6, 2)]]
                elif omaha:
                    if re.fullmatch(r"(?:[2-9TJQKA][hdcs]){4}", expression, re.I):
                        generated = [[expression[i:i+2] for i in range(0, 8, 2)]]
                    elif re.fullmatch(r"(?:[2-9TJQKA][hdcs]?|x){4}(?:ds|ss|ts|qs|rb|r)?", expression, re.I):
                        generated = self.omaha_hands(expression, dead_cards=list(board_card_strings) + list(dead_card_strings))
                    else:
                        raise ValueError(f"{game_name} requires a four-card pocket or PLO4 rank pattern")
                elif stud:
                    if re.fullmatch(r"(?:[2-9TJQKA][hdcs]){5}", expression, re.I) and game in ("soko", "sökö"):
                        generated = [[expression[i:i+2] for i in range(0, 10, 2)]]
                    else:
                        try:
                            generated = self.get_stud_hands(expression, game_total_cards=5 if game in ("soko", "sökö") or "5" in game else 7,
                                                            dead_cards=list(board_card_strings) + list(dead_card_strings))
                        except RuntimeError as exc:
                            if game in ("soko", "sökö"):
                                raise RuntimeError(f"Sökö range {expression!r} is invalid: {exc}") from exc
                            raise
                else:
                    if game not in ("holdem", "holdem8", "shortdeck", "shortdeckholdem"):
                        raise ValueError(f"Range expansion is unsupported for {game_name!r}")
                    if re.fullmatch(r"(?:[2-9TJQKA][hdcs]){2}", expression, re.I):
                        generated = [[expression[:2], expression[2:]]]
                    else:
                        pattern = re.fullmatch(r"([2-9TJQKA])([2-9TJQKA])([so]?)", expression, re.I)
                        if not pattern:
                            raise ValueError(f"Unsupported Hold'em range {definition!r}")
                        a, b, mode = pattern.groups()
                        a, b, mode = a.upper(), b.upper(), mode.lower()
                        if a == b and mode:
                            raise ValueError(f"Invalid pair suffix in {definition!r}")
                        generated = [[a + s, b + t] for s in suits for t in suits
                                     if (a != b or suits.index(s) < suits.index(t))
                                     and (not mode or (s == t if mode == "s" else s != t))]
                for cards in generated:
                    if omaha and len(cards) != (extended or 4):
                        raise ValueError(f"Incorrect private-card width for {game_name}")
                    normalized = [c[0].upper() + c[1].lower() for c in cards]
                    lowered = {c.lower() for c in normalized}
                    if len(lowered) != len(normalized):
                        raise ValueError(f"Duplicate card in {definition!r}")
                    if lowered & blocked or weight == 0:
                        continue
                    mask = _pokereval.convert_card_strings_to_mask_value(normalized)
                    if mask in seen_masks:
                        raise ValueError(f"Duplicate combo in player {index + 1} range")
                    seen_masks.add(mask)
                    hands.append((mask, weight) if weight != 1 else mask)
            if not hands:
                raise ValueError(f"Player {index + 1} range has no unblocked positive-weight hands")
            result.append(hands)
        return result

    def best_hand(self, side, hand, board=None):
        """\
Return the best five card combination that can be made with the cards
listed in "hand" and, optionaly, board. The "side" may be "hi" or
"low". The returned value is the second element of the list returned
by the "best" method.
"""
        if board is None:
            board = []
        if len(hand + board) >= 5:
            return _pokereval.eval_hand(side, hand, board)[1]
        else:
            return False

    def best_hand_value(self, side, hand, board=None):
        """\
Return the best five card combination that can be made with the cards
listed in "hand" and, optionaly, board. The "side" may be "hi" or
"low". The returned value is the first element of the list returned
by the "best" method.
"""
        if board is None:
            board = []
        if len(hand + board) >= 5:
            return _pokereval.eval_hand(side, hand, board)[0]
        else:
            return False

    def evaln(self, cards):
        """\
Call the poker-eval Hand_EVAL_N function with the "cards" argument.
Return the strength of the "cards" as a number. The higher the
better.
"""
        return _pokereval.evaln(cards)

    def hand_features_version(self):
        """Return the version of the native Omaha hand-feature API (1)."""
        return _pokereval.hand_features_version()

    def hand_features_board(self, board):
        """\
Prepare a PLO board context with pe_hf_board_prepare and return it as a dict.

"board" is a list of 0, 3, 4 or 5 cards (strings such as "As" or the integer
cards accepted by best()). Placeholders ("__") and duplicate cards are refused.
The dict holds every pe_hf_board_t field: card_count, rank_count, suit_count,
rank_mask, distinct_ranks, top_rank, second_rank, bottom_rank, paired,
max_suit, monotone, flush_possible, straight_windows, nut_straight_top,
nut_straight_need, nut_flush_card (modern card indexes) and nut_value.
"""
        return _pokereval.hand_features_board(board)

    def hand_features(self, board, hand):
        """\
Classify one PLO4/PLO5/PLO6 hand on a board and return a dict of features.

"board" is a list of 0, 3, 4 or 5 cards; "hand" is a list of 4, 5 or 6 cards.
Cards may be strings ("As", "Td") or the integers accepted by best().
Placeholders ("__"), duplicate cards and a card shared by hand and board are
refused with ValueError. Evaluated features use the Omaha rule: exactly two
hole cards and exactly three board cards.

The dict carries every pe_hand_features_t field: hole_count, distinct_ranks,
highest_rank (0 = deuce, 12 = ace), broadway_count, paired_ranks, trips_ranks,
rank_gaps, rank_components, longest_run, suit_shape, suited_groups,
connectivity, evaluated, made, detail, is_nuts, nut_flush, flush_draw,
double_flush_draw, straight_draw, straight_outs, straight_draw_to_nuts,
combo_draw, redraw, blockers and made_value. Enum fields also carry a readable
name in "<field>_name"; blockers also comes as the "blocker_names" list.
Flags are 0 or 1.
"""
        return _pokereval.hand_features(board, hand)

    def hand_features_batch(self, board, hands):
        """\
Classify a list of PLO4/PLO5/PLO6 hands on one board in a single call.

The board is prepared once and every hand is classified by
pe_hand_features_compute_batch. Returns a list of dicts in input order, each
with the same keys as hand_features(). Invalid hands raise ValueError, naming
the failing hand's index.
"""
        return _pokereval.hand_features_batch(board, hands)

    def describe_soko_hand(self, hand):
        """\
Describe a complete five-card Sökö hand under the official Sökö ranking.

This is the Sökö-aware counterpart of "best": four-card flushes and
four-card straights have no representation in the standard HandVal that
"best" returns, so "best" reports them as NoPair.  The returned dict has:

  category       semantic category, e.g. "FourCardFlush"
  category_rank  strength index; larger beats smaller
  value          Sökö HandVal; larger always wins, equal values tie
  ranks          tie-break ranks, 2..14 (11 = jack, 14 = ace)
  rank_names     the same ranks as characters, e.g. ["J", "T", "9", "3"]

"value" is what to compare when sorting or matching Sökö hands: unlike the
standard HandVal that "best" returns, it ranks a four-card flush above one
pair.

A four-card flush lists only its four suited ranks; a four-card straight
lists only the high card of the run.

Example:
{'category': 'FourCardFlush', 'category_rank': 3, 'ranks': [11, 10, 9, 3],
 'rank_names': ['J', 'T', '9', '3']}
"""
        if len(hand) != 5:
            raise ValueError("describe_soko_hand expects exactly five cards")
        description = _pokereval.describe_soko(hand)
        ranks = description["ranks"]
        return {
            "category": description["category"],
            "category_rank": description["category_rank"],
            "value": description["value"],
            "ranks": ranks,
            "rank_names": ["23456789TJQKA"[rank - 2] for rank in ranks],
        }

    def soko_street_equity(self, players, dead=None, iterations=0, seed=None,
                           target_ci=None):
        """\
Showdown equity for two or more Sökö players at third, fourth or fifth
street.

"players" is a list of dicts, one per player:

  {"up": ["Kh", "Qh"], "down": ["Ah"]}   # third street: 2 up + hole card
  {"up": ["Kh", "Qh", "Jh"]}             # fourth street, hole card unknown

Upcards are visible to everyone, so they are removed from the deck for every
player.  Omitting "down" means the hole card is unknown and is enumerated
along with the cards still to come.  "iterations" > 0 forces Monte Carlo
sampling (useful on third street); the default uses the engine's automatic
choice.  "seed" reseeds the sampling stream: the same players, iterations
and seed reproduce the same equities.  It has no effect on an exact
calculation.

Returns {'hi': [equity per player], 'exact': 0/1, 'samples': n,
'iterations': n, 'stderr': [...], 'ci95': [...],
'required_iterations': [...]}.

"samples" is the number of evaluated range matchups (one for a single
third-street matchup), not the iteration budget; "iterations" is the
Monte Carlo iterations per matchup and is 0 for an exact result.
"stderr" is the standard error of each equity, and "ci95" is the 95%
confidence half-width derived from it (1.96 x stderr): a sampled equity
lies in "hi[i] ± ci95[i]" with 95% confidence.  Both are 0 when the
result is exact.

"target_ci" asks what budget such a half-width would take.  The variance
per sample is known analytically from the pot-share histogram, so the
half-width shrinks as 1/sqrt(iterations) and the iterations that reach a
target half-width are ceil(iterations x (ci95 / target_ci)**2), returned as
"required_iterations" per player: 0 when the interval is already empty (an
exact, or a sampled but deterministic, result), and None when no target was
asked for.  The pilot run still uses "iterations", so pass a small budget to
keep the calculation cheap.
"""
        if dead is None:
            dead = []
        if target_ci is not None and target_ci <= 0:
            raise ValueError("target_ci must be positive")
        result = _pokereval.soko_street_equity(players, dead, iterations, seed)
        result["ci95"] = [1.96 * error for error in result["stderr"]]
        if target_ci is None:
            result["required_iterations"] = None
        else:
            result["required_iterations"] = [
                int(math.ceil(result["iterations"] * (ci / target_ci) ** 2))
                for ci in result["ci95"]
            ]
        return result
    
    def winners(self, *args, **kwargs):
        """\
Return a list of the indexes of the best hands, relative to the "pockets"
keyword argument. For instance, if the first pocket and third pocket cards
tie, the list would be [0, 2]. Since there may be more than one way to
win a hand, a hash is returned with the list of the winners for each so
called side. For instace {'hi': [0], 'low': [1]} means pocket cards
at index 0 won the high side of the hand and pocket cards at index 1
won the low side.

See the"poker_eval" method for a detailed
explanation of the semantics of the arguments.

If the keyword argument "fill_pockets" is set, pocket cards
can contain a placeholder (i.e. 255 or __) that will be be
used as specified in the "poker_eval" method documentation.

If the keyword argument "fill_pockets" is not set, pocket cards
that contain at least one placeholder (i.e. 255 or __) are
ignored completly. For instance if winners is called as follows
o.winners(game = 'holdem', pockets = [ [ '__', 'As' ], [ 'Ks', 'Kd'] ])
it is strictly equivalent as calling
o.winners(game = 'holdem', pockets = [ [ 'Ks', 'Kd'] ]).
"""
        if isinstance(kwargs.get("game"), str) and kwargs["game"].lower() in (_SHORTDECK_PROFILES_V1.keys() | _SPLIT_DRAW_PROFILES_V1.keys()):
            raise NotImplementedError("use the explicit profile equity method")
        index2index = {}
        normalized_pockets = []
        normalized_index = 0
        pockets = kwargs["pockets"][:]
        for index in xrange(len(pockets)):
            if "fill_pockets" not in kwargs and (255 in pockets[index] or "__" in pockets[index]):
                pockets[index] = []

            if pockets[index] != []:
                normalized_pockets.append(pockets[index])
                index2index[index] = normalized_index
                normalized_index += 1
        kwargs["pockets"] = normalized_pockets
        
        results = _pokereval.poker_eval(*args, **kwargs)

        (count, haslopot, hashipot) = results.pop(0)
        winners = { 'low': [], 'hi': [] }
        for index in xrange(len(pockets)):
            if index in index2index:
                result = results[index2index[index]]
                if result[1] == 1 or result[3] == 1:
                    winners["hi"].append(index)
                if result[4] == 1 or result[6] == 1:
                    winners["low"].append(index)

        if not haslopot or len(winners["low"]) == 0:
            del winners["low"]
        if not hashipot:
            del winners["hi"]
        return winners
        
    @staticmethod
    def seed(seed):
        """\
Set the base seed of the Monte Carlo generator for a whole run.

Sets the base seed the thread-local PCG32 streams start from and reseeds the
calling thread's stream with it. Threads that already sampled keep their
stream; pass seed= to poker_eval / calculate_range_equity /
calculate_multiway_equity to pin a single call instead.
"""
        _pokereval.set_base_seed(seed)

    @staticmethod
    def base_seed():
        """Return the base seed of the Monte Carlo generator."""
        return _pokereval.get_base_seed()

    def poker_eval(self, *args, **kwargs):
        """\
Provided with a description of a poker game, return the outcome (if at showdown) or
the expected value of each hand. The poker game description is provided as a set
of keyword arguments with the following meaning:

game      : the variant: holdem, holdem8, omaha, omaha8, fusion, 7stud,
            7stud8, 7studnsq, razz, lowball, lowball27, and the draw games
            5draw, 5draw8, 5drawnsq, 5draw_std, 5draw8_std, 5drawnsq_std,
            pineapple, pineapple8, pineapple_crazy, pineapple_lazy,
            27_triple_draw, a5_triple_draw, archie, badugi, badugi_hilo,
            drawmaha, drawmaha49, drawmaha_zero, drawmaha_dugi, soko.
            5draw, 5draw8 and 5drawnsq are the joker variants: they deal
            from a 53-card deck, so the joker can come when cards are still
            to be dealt.  Use 5draw_std, 5draw8_std and 5drawnsq_std for
            five-card draw on the standard 52-card deck.  With complete
            hands both rank the same.
            In draw games, a "__" in a pocket is a card still to come; the
            pocket is dealt up to its full size (5 cards, 4 for badugi).
            Badugi and the triple draws are low-only: their result is on the
            low side.  Drawmaha splits the pot between the Omaha hand (high
            side) and the five-card hand (low side: best draw hand, lowest
            49 total, A-5 low or badugi, by variant).
            Soko (Sökö / Canadian Stud) is five-card stud, high only, with no
            board: each pocket is completed to five cards and ranked with the
            official Sökö order (four-card flush above four-card straight,
            both above one pair and below two pair).  Four-card flushes and
            four-card straights tie on their own ranks; the off-suit fifth
            card is not a tie-breaker.  "best"/"best_hand" still use the
            standard 5-card evaluator and are not Sökö-aware; use winners or
            poker_eval for Sökö comparisons.
            Mandatory, no default.
                    
pockets   : list of pocket cards for each player still in game. Each member
            of the list is a list of cards. The position of the pocket cards
            in the list is meaningfull for the value returned will refer to
            this position when stating which player wins, tie or loose.
            Example: [ ["tc", "ac"],  ["3h", "ah"],  ["8c", "6h"]]
            Cards do not have to be real cards like "tc" or "4s". They may also be a 
            placeholder, denoted by "__" or 255. When using placeholders, the 
            keyword argument "iterations" may be specified to use Monte Carlo instead of
            exhaustive exploration of all the possible combinations.
            Example2: [ ["tc", "__"],  [255, "ah"],  ["8c", "6h"]]

            Mandatory, no default.

board     : list of community cards, for games where this is meaningfull. If
            specified when irrelevant, the return value cannot be predicted.
            Default: []

dead      : list of dead cards. These cards won't be accounted for when exloring
            the possible hands.
            Default: []

iterations: the maximum number of iterations when exploring the
            possible outcome of a given hand. Roughly speaking, each
            iteration means to distribute cards that are missing (for
            which there are place holders in the board or pockets
            keywords arguments, i.e. 255 or __). If the number of
            iterations is not specified and there are place holders,
            the return value cannot be predicted.
            Default: +infinite (i.e. exhaustive exploration)

seed      : an int. When given, the calling thread's Monte Carlo stream
            (a thread-local PCG32 generator) is reseeded with it before
            sampling, so the same arguments and the same seed always return
            the same result, whatever ran before in the process. libc
            srand() does not reach this generator. Ignored by exhaustive
            enumeration. Negative and large ints are reduced modulo 2**64.
            Default: None (the stream continues where it was)

Example: object.poker_eval(game = "holdem",
                           pockets = [ ["tc", "ac"],  ["3h", "ah"],  ["8c", "6h"]],
                           dead = [],
                           board = ["7h", "3s", "2c"])

The return value is a map of two entries:
'info' contains three integers:
 - the number of samples (which must be equal to the number of iterations given
   in argument).
 - 1 if the game has a low side, 0 otherwise
 - 1 if the game has a high side, 0 otherwise
'eval' is a list of as many maps as there are pocket cards, each
made of the following entries:
 'scoop': the number of time these pocket cards scoop
 'winhi': the number of time these pocket cards win the high side
 'losehi': the number of time these pocket cards lose the high side
 'tiehi': the number of time these pocket cards tie for the high side
 'winlo': the number of time these pocket cards win the low side
 'loselo': the number of time these pocket cards lose the low side
 'tielo': the number of time these pocket cards tie for the low side
 'ev': the EV of these pocket cards as an int in the range [0,1000] with
       1000 being the best.

It should be clear that if there is only one sample (i.e. because all the
cards are known which is the situation that occurs at showdown) the details
provided by the 'eval' entry is mostly irrelevant and the caller might
prefer to call the winners method instead.
"""
        result = _pokereval.poker_eval(*args, **kwargs)
        return {
            'info': result[0],
            'eval': [ { 'scoop': x[0],
                        'winhi': x[1],
                        'losehi': x[2],
                        'tiehi': x[3],
                        'winlo': x[4],
                        'loselo': x[5],
                        'tielo': x[6],
                        'ev': int(x[7] * 1000) } for x in result[1:] ]
            }

    def deck(self):
        """\
Return the list of all cards in the deck.
"""
        return [ self.string2card(i + j) for i in "23456789TJQKA" for j in "hdcs" ]

    def nocard(self):
        """Return 255, the numerical value of a place holder in a list of cards."""
        return 255

    def string2card(self, cards):
        """\
Convert card names (strings) to card numbers (integers) according to the
following map:

       2h/00  2d/13  2c/26  2s/39
       3h/01  3d/14  3c/27  3s/40
       4h/02  4d/15  4c/28  4s/41
       5h/03  5d/16  5c/29  5s/42
       6h/04  6d/17  6c/30  6s/43
       7h/05  7d/18  7c/31  7s/44
       8h/06  8d/19  8c/32  8s/45
       9h/07  9d/20  9c/33  9s/46
       Th/08  Td/21  Tc/34  Ts/47
       Jh/09  Jd/22  Jc/35  Js/48
       Qh/10  Qd/23  Qc/36  Qs/49
       Kh/11  Kd/24  Kc/37  Ks/50
       Ah/12  Ad/25  Ac/38  As/51

The "cards" argument may be either a list in which case a converted list
is returned or a string in which case the corresponding number is
returned.
"""
        if isinstance(cards, (ListType, TupleType)):
            return [ _pokereval.string2card(card) for card in cards ]
        else:
            return _pokereval.string2card(cards)

    def card2string(self, cards):
        """\
Convert card numbers (integers) to card names (strings) according to the
following map:

       2h/00  2d/13  2c/26  2s/39
       3h/01  3d/14  3c/27  3s/40
       4h/02  4d/15  4c/28  4s/41
       5h/03  5d/16  5c/29  5s/42
       6h/04  6d/17  6c/30  6s/43
       7h/05  7d/18  7c/31  7s/44
       8h/06  8d/19  8c/32  8s/45
       9h/07  9d/20  9c/33  9s/46
       Th/08  Td/21  Tc/34  Ts/47
       Jh/09  Jd/22  Jc/35  Js/48
       Qh/10  Qd/23  Qc/36  Qs/49
       Kh/11  Kd/24  Kc/37  Ks/50
       Ah/12  Ad/25  Ac/38  As/51

The "cards" argument may be either a list in which case a converted list
is returned or an integer in which case the corresponding string is
returned.
"""
        if isinstance(cards, (ListType, TupleType)):
            return [ _pokereval.card2string(card) for card in cards ]
        else:
            return _pokereval.card2string(cards)

    def omaha_hands(self, omaha_hand_str, dead_cards=None):
        """Generates all possible Omaha hands matching a given pattern string,
considering specified dead cards.

Args:
    omaha_hand_str (str): The Omaha hand pattern string.
        Examples: "AsKdQhJc" (specific hand),
                  "AAxx" (two Aces, two other cards),
                  "AKQJds" (Ace, King, Queen, Jack, double-suited),
                  "JT98r" (Jack, Ten, Nine, Eight, rainbow).
    dead_cards (list of str, optional): A list of dead card strings,
        e.g., ["Ah", "Td"]. Defaults to None or an empty list.

Returns:
    list of list of str: A list where each inner list represents a
    unique 4-card Omaha hand matching the criteria. Each card is
    represented as a string (e.g., "As").
    Returns an empty list if no hands match or if the input string
    is invalid (though the C extension might raise an error for
    invalid input).
        Example: [["Ac", "Ad", "Kc", "Kd"], ["As", "Ah", "Ks", "Kh"]]
        """
        if dead_cards is None:
            dead_cards = [] # Pass empty list if None
        
        # The C extension py_omaha_hand_instantiate is defined to handle
        # the dead_cards argument being None (translating to NULL in C) or a list.
        # If dead_cards is an empty list, PyList2CardMask will correctly produce an empty mask.
        return _pokereval.omaha_hand_instantiate(omaha_hand_str, dead_cards)

    def get_stud_hands(self, stud_hand_str, game_total_cards=7, dead_cards=None):
        """Generates all possible Stud hands matching a given pattern string,
for a specified total number of cards per hand (e.g., 7 for 7-Card Stud),
considering specified dead cards.

Args:
    stud_hand_str (str): The Stud hand pattern string.
        Down cards are enclosed in parentheses. 'x' denotes a wildcard.
        Examples: "(AsKdAc)QhJhTh9s" (specific 7-card hand),
                  "(AA)Kxxxx" (Aces in hole, King up, four unknown for 7-card stud),
                  "(AhKh)QhJhxx" (Ah,Kh down; Qh,Jh up; two unknown for 6th street in 7-card stud,
                                 will be filled to game_total_cards).
    game_total_cards (int, optional): The total number of cards each generated
        hand should have. Defaults to 7 (for 7-Card Stud). Typically 5 or 7.
    dead_cards (list of str, optional): A list of dead card strings,
        e.g., ["Ah", "Td"]. Defaults to None.

Returns:
    list of list of str: A list where each inner list represents a
    unique Stud hand of 'game_total_cards' cards matching the criteria.
    Each card is represented as a string (e.g., "As").
    Returns an empty list if no hands match or if the input is invalid
    (the C extension might raise an error for invalid input).
        Example for a 3-card pattern "(AA)K" in 3-card game:
            get_stud_hands("(AA)K", game_total_cards=3) could return
            [['As', 'Ad', 'Kc'], ['As', 'Ac', 'Kd'], ...]
        """
        # The C extension py_stud_hand_instantiate is defined to handle
        # the dead_cards argument being None or a list.
        return _pokereval.stud_hand_instantiate(stud_hand_str, game_total_cards, dead_cards)

    def sample_weighted_omaha(self, game_name, ranges, board=(), dead=(),
                              samples=20000, max_attempts=None, seed=0, profile=False):
        """Sample legal joint deals from explicit weighted Omaha pockets.

        Each seat is a list of (cards, weight) pairs. Cards may be a string
        such as "AsKdQhJc" or a sequence of card strings. A partial result
        has status "attempt_limit"; equity is None when no deal was accepted.
        """
        def cards_mask(cards):
            if isinstance(cards, str):
                if not re.fullmatch(r"(?:[2-9TJQKA][hdcs])*", cards, re.I):
                    raise ValueError("Invalid card string")
                cards = [cards[i:i+2] for i in range(0, len(cards), 2)]
            normalized = []
            for card in cards:
                if not isinstance(card, str) or not re.fullmatch(r"[2-9TJQKA][hdcs]", card, re.I):
                    raise ValueError("Invalid card")
                normalized.append(card[0].upper() + card[1].lower())
            if len(set(normalized)) != len(normalized):
                raise ValueError("Duplicate card")
            return _pokereval.convert_card_strings_to_mask_value(normalized)

        aliases = {"omaha5_8": "omaha85", "omaha6_8": "omaha86"}
        game_name = aliases.get(game_name.lower(), game_name.lower())
        masks = []
        for seat in ranges:
            entries, seen = [], set()
            for cards, weight in seat:
                mask = cards_mask(cards)
                weight = float(weight)
                if not math.isfinite(weight) or weight < 0:
                    raise ValueError("Weights must be finite and nonnegative")
                if mask in seen:
                    raise ValueError("Duplicate pocket in range")
                seen.add(mask)
                if weight:
                    entries.append((mask, weight))
            masks.append(entries)
        if not isinstance(samples, int) or isinstance(samples, bool) or samples < 1:
            raise ValueError("samples must be a positive integer")
        if max_attempts is None:
            max_attempts = min(samples * 50, 2**31 - 1)
        if not isinstance(max_attempts, int) or isinstance(max_attempts, bool):
            raise ValueError("max_attempts must be an integer")
        if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed < 2**64:
            raise ValueError("seed must be an unsigned 64-bit integer")
        return _pokereval.sample_weighted_omaha(
            game_name, masks, cards_mask(board), cards_mask(dead), samples, max_attempts, seed, profile)

    def calculate_range_equity(self, game_name, list_of_player_range_definitions, 
                               board_card_strings=None, dead_card_strings=None, 
                               num_board_cards_to_deal=0, 
                               use_montecarlo=False, iterations=0, orderflag=0,
                               seed=None):
        """
Calculates equity for player ranges against each other.

Each player's range can be defined by one or more hand distribution strings
(e.g., "AAxx", "AKs", "(AsKd)Qhxxx"). These strings are expanded into all
possible specific hands, and then equity is calculated for every combination
of specific hands across all player ranges.

Args:
    game_name (str): The poker variant (e.g., "holdem", "omaha", "7stud").
    list_of_player_range_definitions (list of list of str): 
        A list where each inner list contains hand distribution strings
        for a player. 
        Example for 2 players: 
        [ 
            ["AAxx", "KKxx"],  # Player 1's Omaha range definitions
            ["QQJJ", "AsKdQhJc"]  # Player 2's Omaha range definitions
        ]
        Hold'em accepts concrete hands, pairs and rank classes such as
        "AA", "AKs" and "AKo". A suffix such as "AA{75%}" or
        "AsKs{0.5}" assigns a weight to each generated combo. Entries
        must be strings in a flat list for each player. Blocked combos
        are removed. Overlapping positive-weight entries raise ValueError.
    board_card_strings (list of str, optional): Community cards. Default None.
    dead_card_strings (list of str, optional): Dead cards. Default None.
    num_board_cards_to_deal (int, optional): Number of additional board cards to deal.
        Relevant if the board is partial. E.g., for Hold'em, if board_card_strings
        is empty, this would be 5. If flop is given, this would be 2. Default 0.
    use_montecarlo (bool, optional): True to use Monte Carlo simulation, False for
        exhaustive enumeration. Default False.
    iterations (int, optional): Number of iterations if use_montecarlo is True.
        Default 0 (ignored if not Monte Carlo).
    orderflag (int, optional): Order flag for C evaluation (rarely used). Default 0.
    seed (int, optional): Reseed the calling thread's Monte Carlo stream before
        sampling, for reproducible results. Default None (no reseed).

Returns:
    dict: A dictionary structured similarly to `poker_eval`'s return:
        {
            'info': (total_matchups_evaluated, haslopot, hashipot),
            'eval': [ 
                {player_1_results_dict}, # Keys: 'ev', 'nwinhi', etc.
                {player_2_results_dict},
                ...
            ]
        }
        The 'ev' is the average equity for the player's entire range against
        the other players' entire ranges (float between 0.0 and 1.0).
        Counts (nwinhi etc.) are totals across all matchups.

        Each sampled matchup is a batch of the range estimate, so 'stderr' is
        its batch-means standard error and 'ci95' the 95% confidence
        half-width derived from it (1.96 x stderr): a sampled equity lies in
        'ev' +/- 'ci95' with 95% confidence.  The interval measures the Monte
        Carlo noise of the range estimate, not the spread of equity between
        matchups.  Both are 0 when nothing is sampled (an exhaustive call), and
        for hi/lo games, whose low pot the high-side histogram used for the
        variance cannot separate.

        Returns None or raises RuntimeError on critical error.
        """
        if board_card_strings is None:
            board_card_strings = []
        if dead_card_strings is None:
            dead_card_strings = []

        num_players = len(list_of_player_range_definitions)
        if num_players == 0:
            return {'info': (0, 0, 0), 'eval': []}

        processed_player_ranges_uint64 = self._expand_player_ranges(
            game_name,
            list_of_player_range_definitions,
            board_card_strings,
            dead_card_strings
        )

        raw_results = _pokereval.calculate_equity_for_ranges(
            game_name,
            processed_player_ranges_uint64,
            board_card_strings,
            num_board_cards_to_deal,
            1 if use_montecarlo else 0, # C function expects int for bool
            iterations,
            dead_card_strings, 
            orderflag,
            seed
        )

        if not raw_results or not isinstance(raw_results, list) or len(raw_results) < 1:
            # This might occur if C extension returns NULL due to an internal error not caught by Python-side checks
            raise RuntimeError("C extension for range equity calculation returned invalid or empty data.")

        info_tuple = raw_results[0]
        eval_list = []
        
        # Number of player result tuples should be num_players
        if len(raw_results[1:]) != num_players:
             raise RuntimeError(f"C extension returned results for {len(raw_results[1:])} players, but expected {num_players}.")

        for i in range(num_players):
            player_res_tuple = raw_results[i+1]
            # Ensure tuple has expected number of elements (9: scoop, winhi, losehi, tiehi, winlo, loselo, tielo, ev, stderr)
            if not isinstance(player_res_tuple, tuple) or len(player_res_tuple) != 9:
                raise RuntimeError(f"Player result tuple for player {i+1} has incorrect format or length.")

            eval_list.append({
                'nscoop': player_res_tuple[0],
                'nwinhi': player_res_tuple[1],
                'nlosehi': player_res_tuple[2],
                'ntiehi': player_res_tuple[3],
                'nwinlo': player_res_tuple[4],
                'nloselo': player_res_tuple[5],
                'ntielo': player_res_tuple[6],
                'ev': player_res_tuple[7],
                'stderr': player_res_tuple[8],
                'ci95': 1.96 * player_res_tuple[8]
            })
        
        return {
            'info': info_tuple, 
            'eval': eval_list
        }
    
    def calculate_multiway_equity(self, game_name, list_of_player_range_definitions,
                                  invested_amounts,
                                  board_card_strings=None, dead_card_strings=None,
                                  num_board_cards_to_deal=0,
                                  use_montecarlo=False, iterations=0, orderflag=0,
                                  seed=None):
        """
Multiway equity with side pots. Arguments are those of calculate_range_equity,
plus invested_amounts (one per player). seed (int, optional) reseeds the
calling thread's Monte Carlo stream before sampling. Default None.
"""
        if board_card_strings is None:
            board_card_strings = []
        if dead_card_strings is None:
            dead_card_strings = []

        num_players = len(list_of_player_range_definitions)
        if num_players == 0:
            return {
                'matchups': 0,
                'total_weighted_samples': 0.0,
                'players': []
            }

        if len(invested_amounts) != num_players:
            raise ValueError("Length of invested amounts must match number of players")

        processed_player_ranges_uint64 = self._expand_player_ranges(
            game_name,
            list_of_player_range_definitions,
            board_card_strings,
            dead_card_strings
        )

        payload = []
        for combos in processed_player_ranges_uint64:
            payload.append(combos)

        invested_floats = [float(x) for x in invested_amounts]

        raw_result = _pokereval.calculate_multiway_equity(
            game_name,
            payload,
            invested_floats,
            board_card_strings,
            dead_card_strings,
            num_board_cards_to_deal,
            1 if use_montecarlo else 0,
            iterations,
            orderflag,
            seed
        )

        if not isinstance(raw_result, dict):
            raise RuntimeError("C extension for multiway equity returned invalid data")

        players = []
        ev_list = raw_result.get('ev', [])
        equity_list = raw_result.get('equity', [])
        win_prob_list = raw_result.get('win_prob', [])
        tie_prob_list = raw_result.get('tie_prob', [])

        for idx in range(num_players):
            players.append({
                'ev': ev_list[idx] if idx < len(ev_list) else 0.0,
                'equity': equity_list[idx] if idx < len(equity_list) else 0.0,
                'win_prob': win_prob_list[idx] if idx < len(win_prob_list) else 0.0,
                'tie_prob': tie_prob_list[idx] if idx < len(tie_prob_list) else 0.0
            })

        return {
            'matchups': raw_result.get('matchups', 0),
            'total_weighted_samples': raw_result.get('total_weighted_samples', 0.0),
            'players': players
        }
        
