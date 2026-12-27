"""Independent card-space and abstraction checks for Wave 2 selection."""
import os
from collections import Counter
from dataclasses import replace
from itertools import permutations

import pytest

from research.runout_locks.selector import (
    Action,
    Combo,
    Decision,
    NativeTextures,
    Selection,
    Snapshot,
    resolve,
)

# Deliberately independent of the selector deck ordering.
CARDS = tuple(r + s for r in "23456789TJQKA" for s in "cdhs")
FLOP = ("Ks", "9d", "6d")
HERO = ("Ac", "Ad", "Qc", "Qd")
VILLAIN = ("2c", "3c", "4c", "5c")
DEAD = ("7c", "8c", "Tc", "Jc")
D = "sha256:" + "1" * 64
ACTIONS = (Action("BB", "river", "fold", "fold"),
           Action("BB", "river", "call", "call"),
           Action("BB", "river", "raise:3pot", "raise", 300, 200, to_call=100))
HISTORY = (Action("BB", "flop", "check", "check"),
           Action("BTN", "flop", "check", "check"),
           Action("BB", "turn", "check", "check"),
           Action("BTN", "turn", "check", "check"),
           Action("BB", "river", "check", "check"),
           Action("BTN", "river", "bet:1pot", "bet", 100, 100))
COMBO = Combo("hero", HERO, 0.25)


def selection(**kwargs):
    return Selection("BB", HISTORY, D, D, 1, D, **kwargs)


def snapshot(decisions=(), **kwargs):
    return Snapshot(FLOP, tuple(decisions), D, D, 1, D, **kwargs)


def decision(turn, river, **kwargs):
    return Decision(turn, river, HISTORY, "BB", f"node-{turn}-{river}",
                    ACTIONS, (COMBO,), **kwargs)


def oracle(private=(), dead=()):
    excluded = set(FLOP) | set(private) | set(dead)
    return {(t, r) for t in CARDS for r in CARDS
            if t != r and t not in excluded and r not in excluded}


@pytest.mark.parametrize(("hands", "dead", "expected"), [
    ((), (), 2352),
    ((HERO,), (), 1980),
    ((HERO, VILLAIN), (), 1640),
    ((HERO, VILLAIN), DEAD, 1332),
])
def test_independent_card_space(hands, dead, expected):
    got = resolve(snapshot(), selection(known_hands=hands, dead=dead))
    private = tuple(c for hand in hands for c in hand)
    assert got["counts"]["legal"] == len(oracle(private, dead)) == expected


def test_every_compatible_ordered_pair_matches_oracle():
    pairs = oracle(HERO)
    decisions = [decision(t, r) for t, r in pairs]
    original = snapshot(decisions, weight_definition="synthetic joint mass")
    got = resolve(original, selection())
    actual = {(row["turn"], row["river"]) for row in got["rows"]}
    assert actual == pairs
    assert len(got["rows"]) == len(pairs) == 1980
    assert all((river, turn) in actual for turn, river in actual)
    assert got["mass"]["selected"] == 1980 * 0.25
    assert resolve(replace(original, decisions=tuple(reversed(decisions))), selection()) == got


def test_asymmetric_range_cannot_infer_suit_swaps():
    # The board alone is symmetric under c/d swapping, but the fixed private
    # range is not. A card blocked by the original hand must stay excluded.
    d1 = decision("As", "Kh")
    d2 = decision("Kh", "As")
    original = snapshot((d1, d2), weight_definition="synthetic joint mass")
    got = resolve(original, selection(dead=("As",)))
    assert not got["rows"]
    assert got["counts"]["legal"] == 48 * 47
    # Suit swapping one card in the hand changes compatibility with a runout.
    other = replace(COMBO, id="other", cards=("Ah", "Ad", "Qc", "Qd"), weight=0.75)
    d = replace(d1, combos=(COMBO, other))
    result = resolve(snapshot((d,), weight_definition="synthetic joint mass"),
                     selection(dead=("Ac",)))
    assert [r["combo"] for r in result["rows"]] == ["other"]
    assert result["mass"]["selected"] == 0.75
    assert result["mass"]["excluded"] == 0.25


def test_bucket_collision_must_not_publish_blocked_rows():
    target = decision("As", "Kh", bucket="shared")
    sibling = decision("2c", "3c", bucket="shared")
    original = snapshot((target, sibling), complete_buckets=True)
    req = selection(mode="single", runouts=(("As", "Kh"),),
                    dead=("2c",), whole_buckets=True)
    result = resolve(original, req)
    # Whole-bucket acceptance does not make an impossible runout legal.
    assert all("2c" not in (row["turn"], row["river"]) for row in result["rows"])


def test_partial_bucket_refuses_even_when_other_history_differs():
    target = decision("As", "Kh", bucket="shared")
    sibling = replace(decision("Kh", "As", bucket="shared"), history=HISTORY[:-1])
    original = snapshot((target, sibling), complete_buckets=True)
    got = resolve(original, selection())
    assert got["rows"] == []
    assert got["abstention_reasons"] == ["partial_abstract_bucket"]
    assert got["counts"]["extra_bucket_rows"] == 1
    accepted = resolve(original, selection(whole_buckets=True))
    assert len(accepted["rows"]) == 2
    assert accepted["counts"]["extra_bucket_rows"] == 1


@pytest.mark.skipif(not os.environ.get("PE_WAVE2_LIBRARY"), reason="native library path not supplied")
def test_native_texture_classes_and_global_suit_permutations():
    texture = NativeTextures(os.environ["PE_WAVE2_LIBRARY"])
    samples = [
        ("Ks", "9d", "6d", "2c", "Kh"),  # paired
        ("As", "Ks", "Qs", "Js", "Ts"),  # monotone and connected
        ("As", "Ks", "Qs", "Js", "2h"),  # four to a flush
        ("Ac", "Kd", "Qh", "Js", "Tc"),  # straight, rainbow mix
        ("2c", "2d", "7c", "7d", "Ah"),  # double paired
    ]
    for board in samples:
        expected = texture(board)
        for perm in permutations("cdhs"):
            mapping = dict(zip("cdhs", perm))
            transformed = tuple(card[0] + mapping[card[1]] for card in board)
            assert texture(transformed) == expected
        # The native board texture is order independent, while the selector
        # must retain the turn/river order even within this same class.
        assert texture(board[:3] + board[3:][::-1]) == expected
    frequencies = Counter(texture(FLOP + pair) for pair in oracle())
    assert sum(frequencies.values()) == 2352
    assert len(frequencies) > 1
    target_class = min(frequencies)
    pairs = sorted(pair for pair in oracle(HERO) if texture(FLOP + pair) == target_class)
    original = snapshot((decision(t, r) for t, r in oracle(HERO)))
    result = resolve(original, selection(mode="texture", textures=(target_class,)), texture)
    assert [(r["turn"], r["river"]) for r in result["rows"]] == pairs
    assert len(result["rows"]) == len(pairs)


@pytest.mark.parametrize(("flop", "pair", "expected"), [
    (("Ks", "9d", "6d"), ("2c", "Kh"), (True, False)),
    (("As", "Ks", "Qs"), ("Js", "2h"), (False, True)),
])
def test_paired_and_flush_selection_without_native_library(flop, pair, expected):
    def texture(board):
        return int(len({c[0] for c in board}) < 5) + 2 * int(max(Counter(c[1] for c in board).values()) >= 3)

    texture.identity = "test-pair-flush/v1"
    board = flop + pair
    assert (len({c[0] for c in board}) < 5, max(Counter(c[1] for c in board).values()) >= 3) == expected
    d = decision(*pair)
    original = replace(snapshot((d,)), flop=flop)
    target = int(expected[0]) + 2 * int(expected[1])
    assert len(resolve(original, selection(mode="texture", textures=(target,)), texture)["rows"]) == 1
    assert not resolve(original, selection(mode="texture", textures=((target + 1) % 4,)), texture)["rows"]


def test_whole_bucket_refuses_blocked_private_combo():
    other = replace(COMBO, id="other", cards=("Ah", "Ad", "Qc", "Qd"))
    target = replace(decision("As", "Kh", bucket="shared"), combos=(other, COMBO))
    result = resolve(snapshot((target,), complete_buckets=True),
                     selection(dead=("Ac",), whole_buckets=True))
    assert result["rows"] == []
    assert result["abstention_reasons"] == ["blocked_abstract_bucket"]
    assert result["counts"]["extra_bucket_rows"] == 1


def test_suit_permutation_preserves_only_jointly_mapped_range():
    # c/h swapping leaves this flop unchanged. The asymmetric private range
    # and dead cards have to be transformed too, otherwise reach changes.
    suits = str.maketrans({"c": "h", "h": "c"})
    def swap(card):
        return card[0] + card[1].translate(suits)

    other = replace(COMBO, id="other", cards=("Ah", "Ad", "Qc", "Qd"), weight=0.75)
    d = replace(decision("As", "Kh"), combos=(COMBO, other))
    original = resolve(snapshot((d,), weight_definition="joint mass"),
                       selection(dead=("Ac",)))
    mapped = replace(d, turn=swap(d.turn), river=swap(d.river),
                     combos=tuple(replace(c, cards=tuple(map(swap, c.cards))) for c in d.combos))
    mapped_result = resolve(snapshot((mapped,), weight_definition="joint mass"),
                            selection(dead=(swap("Ac"),)))
    assert original["mass"] == mapped_result["mass"]
    assert [r["combo"] for r in original["rows"]] == ["other"]
    assert [r["combo"] for r in mapped_result["rows"]] == ["other"]
    assert [swap(c) for c in original["rows"][0]["cards"]] == mapped_result["rows"][0]["cards"]
    # Reusing the original blockers after mapping the cards is invalid.
    wrong = resolve(snapshot((mapped,), weight_definition="joint mass"), selection(dead=("Ac",)))
    assert [r["combo"] for r in wrong["rows"]] == ["hero"]
