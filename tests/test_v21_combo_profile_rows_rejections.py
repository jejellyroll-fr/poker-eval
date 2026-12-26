"""Every rejection branch of the v2.1 combo/profile binder fails closed (#555)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
sys.path.insert(0, str(ROOT / "tests"))

import bind_v21_combo_profile_rows as binder
from test_v21_combo_profile_rows import _inputs


def _context(fixture, profile):
    return next(row for row in fixture["contexts"]
                if row["context_id"] == profile["context_id"])


def _profile(**values):
    return lambda p, f, n, nc: p.update(values)


def _column(**values):
    return lambda p, f, n, nc: p["combo_columns"][0].update(values)


def _vector(value):
    return lambda p, f, n, nc: p["action_probability_vectors"].__setitem__(0, value(p))


def _entry(value):
    return lambda p, f, n, nc: p["action_probability_vectors"][0].__setitem__(0, value)


def _native_row(**values):
    return lambda p, f, n, nc: nc.update(values)


PROFILE_AND_NATIVE_CASES = [
    ("unsupported source profile schema", _profile(schema="x")),
    ("context is not present", _profile(context_id="nowhere")),
    ("lacks exact native structural support", _native_row(status="UNSUPPORTED")),
    ("not bound to the supplied fixture",
     lambda p, f, n, nc: n.update(parent_fixture_sha256="0" * 64)),
    ("native context metadata differs", _native_row(stratum="other")),
    ("native context metadata differs", _native_row(board_family_id="other")),
    ("source profile identity is required", _profile(source_profile_id="")),
    ("source profile identity is required", _profile(source_profile_id=7)),
    ("board or action history", _profile(board="AsKsQsJsTs")),
    ("tree, action map, or range identity", _profile(range_identity_sha256="0" * 64)),
    ("tree, action map, or range identity", _profile(tree_sha256="0" * 64)),
    ("tree, action map, or range identity", _profile(action_map_sha256="0" * 64)),
    ("explicit combo columns", _profile(action_probability_vectors=None)),
    ("cover every frozen hero combo", _profile(action_probability_vectors=[])),
    ("column identity must be an object", _profile(combo_columns=["0x" + "0" * 16])),
    ("16-digit hexadecimal", _column(cards_mask="0xf")),
    ("16-digit hexadecimal", _column(cards_mask=15)),
    ("exactly four cards", _column(cards_mask="0x0000000000000007")),
    ("exactly four cards", _column(cards_mask="0x000000000000001f")),
    ("nonnegative integer", _column(source_column=-1)),
    ("nonnegative integer", _column(source_column=False)),
    ("cover every ordered action", _vector(lambda p: [1.0])),
    ("cover every ordered action", _vector(lambda p: None)),
    ("must be numeric", _entry("1.0")),
    ("must be numeric", _entry(True)),
    ("finite and in [0, 1]", _entry(float("nan"))),
    ("finite and in [0, 1]", _entry(1.5)),
    ("finite and in [0, 1]", _entry(-0.5)),
]


@pytest.mark.parametrize("message,mutate", PROFILE_AND_NATIVE_CASES)
def test_each_altered_input_is_rejected_for_its_own_reason(message, mutate):
    profile, fixture, native, native_context = _inputs()
    mutate(profile, fixture, native, native_context)
    with pytest.raises(binder.ComboProfileError, match=re.escape(message)):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)


@pytest.mark.parametrize("digest", ["", "a" * 63, "A" * 64, "g" * 64])
def test_malformed_source_artifact_digest_is_rejected(digest):
    profile, fixture, native, _ = _inputs()
    with pytest.raises(binder.ComboProfileError, match="SHA-256 is malformed"):
        binder.bind_profile_rows(profile, fixture, native, digest)


def _frozen_range(message, change_context):
    """Alter the fixture itself, rebinding the native document to it, so the
    check that runs is the one on the frozen range and board."""
    profile, fixture, native, native_context = _inputs()
    context = _context(fixture, profile)
    change_context(context)
    native["parent_fixture_sha256"] = binder.preflight.sha256(fixture)
    tree = binder.preflight.build_native_tree(context)
    native_context.update(binder.preflight.build_action_map(context, tree))
    profile.update(
        board=context["board"], tree_sha256=native_context["tree_sha256"],
        action_map_sha256=native_context["action_map_sha256"])
    profile["range_identity_sha256"] = binder._canonical_sha({
        "hero_seat": context["hero_seat"],
        "hero_range": context[f"range{context['hero_seat']}_rows"],
        "opponent_range": context[f"range{1 - context['hero_seat']}_rows"],
    })
    with pytest.raises(binder.ComboProfileError, match=re.escape(message)):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)


def _hero(context):
    return context[f"range{context['hero_seat']}_rows"]


@pytest.mark.parametrize("hand,message", [
    ("AsKs", "exactly four cards"),
    ("AsAsKdKc", "malformed or duplicate cards"),
    ("AsKsQsXx", "malformed or duplicate cards"),
])
def test_malformed_frozen_hand_is_rejected(hand, message):
    _frozen_range(message, lambda c: _hero(c)[0].update(hand=hand))


def test_duplicate_frozen_physical_combo_is_rejected():
    def change(context):
        hand = _hero(context)[0]["hand"]
        _hero(context).append({"hand": hand[2:4] + hand[0:2] + hand[4:], "weight": "1"})
    _frozen_range("duplicate physical combos", change)


def test_empty_frozen_hero_range_is_rejected():
    _frozen_range("frozen hero range is empty", lambda c: _hero(c).clear())


def test_frozen_hand_colliding_with_the_board_is_rejected():
    def change(context):
        board_card = context["board"][:2]
        hand = _hero(context)[0]["hand"]
        others = [hand[i:i + 2] for i in range(0, 8, 2) if hand[i:i + 2] != board_card]
        _hero(context)[0]["hand"] = board_card + "".join(others[:3])
    _frozen_range("board collision", change)
