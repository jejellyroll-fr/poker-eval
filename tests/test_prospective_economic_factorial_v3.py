from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from generate_prospective_economic_v3_factorial import (
    build_fixture,
    independent_omaha_category,
)


def _hands(range_text: str) -> list[tuple[str, ...]]:
    return [tuple(item.split(":", 1)[0][index:index + 2]
                  for index in range(0, 8, 2))
            for item in range_text.split(",")]


def test_fixture_uses_independent_exact_omaha_category_cross_checks():
    fixture = build_fixture()
    for context in fixture["contexts"]:
        board = [context["board"][index:index + 2] for index in range(0, 10, 2)]
        hero = tuple(context["hero_hand"][index:index + 2] for index in range(0, 8, 2))
        assert independent_omaha_category(hero, board) == context["exact_omaha_category"]
        opponent = _hands(context["opponent_range"])
        assert [independent_omaha_category(hand, board) for hand in opponent] == \
            context["opponent_omaha_categories"]


def test_matched_pairs_share_seed_and_neutral_controls_are_compatible():
    fixture = build_fixture()
    by_id = {row["context_id"]: row for row in fixture["contexts"]}
    for pair in fixture["matched_pairs"]:
        high = by_id[pair["high_removal_context_id"]]
        low = by_id[pair["low_removal_context_id"]]
        assert high["seed"] == low["seed"]
        assert high["opponent_range"] == low["opponent_range"]
        high_hero = {high["hero_hand"][index:index + 2] for index in range(0, 8, 2)}
        low_hero = {low["hero_hand"][index:index + 2] for index in range(0, 8, 2)}
        neutral = [hand for hand in _hands(high["opponent_range"])
                   if hand[0][0] != "T"]
        assert len(neutral) == 3
        assert all(not (set(hand) & high_hero) and not (set(hand) & low_hero)
                   for hand in neutral)


def test_weighted_opponent_range_rank_families_are_disjoint_across_splits():
    fixture = build_fixture()
    signatures: dict[str, set[tuple[str, ...]]] = {}
    for context in fixture["contexts"]:
        split = context["split"]
        signatures.setdefault(split, set()).update(
            tuple(sorted(card[0] for card in hand))
            for hand in _hands(context["opponent_range"])
        )
    splits = list(signatures)
    for index, left in enumerate(splits):
        for right in splits[index + 1:]:
            assert signatures[left].isdisjoint(signatures[right])
