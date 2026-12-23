from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from turn_river_chance import (
    TurnRiverChanceError,
    enumerate_turn_river_chance,
)


def fixture_ranges():
    return [
        [
            {"cards": "AsAhKsKh", "weight": 1.0},
            {"cards": "QsQhJsJh", "weight": 2.0},
            {"cards": "9s9h8s8h", "weight": 0.5},
        ],
        [
            {"cards": "AcAdKcKd", "weight": 0.75},
            {"cards": "QcQdJcTd", "weight": 1.25},
            {"cards": "TcTh7c7d", "weight": 1.5},
        ],
    ]


def test_nine_compatible_pairs_each_have_forty_conditional_rivers():
    result = enumerate_turn_river_chance("2c3c4c5c", fixture_ranges())
    assert result["compatible_pair_count"] == 9
    assert all(row["legal_river_count"] == 40 for row in result["pair_rows"])
    assert all(row["conditional_probability_per_legal_river"] == pytest.approx(1 / 40)
               for row in result["pair_rows"])
    assert result["joint_weighted_mass"] == pytest.approx(0.75 * 1.0 + 1.25 * 1.0 + 1.5 * 1.0 + 0.75 * 2.0 + 1.25 * 2.0 + 1.5 * 2.0 + 0.75 * 0.5 + 1.25 * 0.5 + 1.5 * 0.5)
    assert result["marginal_probability_sum"] == pytest.approx(1.0, abs=1e-14)


def test_pair_conditioning_removes_both_private_hands_and_turn_board():
    result = enumerate_turn_river_chance("2c3c4c5c", fixture_ranges())
    pair = next(row for row in result["pair_rows"]
                if row["seat0_cards"] == "AsAhKsKh" and row["seat1_cards"] == "AcAdKcKd")
    assert len(pair["legal_rivers"]) == 40
    removed = {"2c", "3c", "4c", "5c", "As", "Ah", "Ks", "Kh", "Ac", "Ad", "Kc", "Kd"}
    assert not set(pair["legal_rivers"]) & removed


def test_weighted_marginal_changes_with_range_weights_but_pair_chance_stays_uniform():
    ranges = fixture_ranges()
    first = enumerate_turn_river_chance("2c3c4c5c", ranges)
    ranges[0][0]["weight"] = 100.0
    second = enumerate_turn_river_chance("2c3c4c5c", ranges)
    assert second["pair_rows"][0]["conditional_probability_per_legal_river"] == pytest.approx(1 / 40)
    assert first["marginal_river_probability"] != second["marginal_river_probability"]


@pytest.mark.parametrize("board,ranges", [
    ("2c3c4c", fixture_ranges()),
    ("2c3c4c5c", [fixture_ranges()[0]]),
    ("2c3c4c5c", [[{"cards": "AsAhKsKh", "weight": 0}], [{"cards": "AcAdKcKd", "weight": 1}]]),
    ("2c3c4c5c", [[{"cards": "AsAhKsKh", "weight": float("nan")}], [{"cards": "AcAdKcKd", "weight": 1}]]),
])
def test_invalid_or_zero_mass_inputs_fail_explicitly(board, ranges):
    with pytest.raises(TurnRiverChanceError):
        enumerate_turn_river_chance(board, ranges)


def test_incompatible_private_combo_pairs_are_excluded():
    result = enumerate_turn_river_chance("2c3c4c5c", [
        [{"cards": "AsAhKsKh", "weight": 1}, {"cards": "QsQhJsJh", "weight": 1}],
        [{"cards": "AsAdKcKd", "weight": 1}],
    ])
    assert result["compatible_pair_count"] == 1
    assert result["pair_rows"][0]["seat0_cards"] == "QsQhJsJh"


def test_reordered_copy_of_one_physical_hand_is_rejected():
    with pytest.raises(TurnRiverChanceError, match="duplicate"):
        enumerate_turn_river_chance("2c3c4c5c", [
            [
                {"cards": "AsAhKsKh", "weight": 1.0},
                {"cards": "KhKsAhAs", "weight": 1.0},
            ],
            [{"cards": "AcAdKcKd", "weight": 1.0}],
        ])


@pytest.mark.parametrize("weight", [1e-200, 1e200, 1e308])
def test_range_weight_scale_does_not_remove_positive_joint_mass(weight):
    result = enumerate_turn_river_chance("2c3c4c5c", [
        [{"cards": "AsAhKsKh", "weight": weight}],
        [{"cards": "AcAdKcKd", "weight": weight}],
    ])
    assert result["compatible_pair_count"] == 1
    assert result["marginal_probability_sum"] == pytest.approx(1.0, abs=1e-14)


def test_oversized_cartesian_pair_output_is_rejected_before_materialization():
    from itertools import combinations

    from turn_river_chance import DECK

    hands = ["".join(cards) for cards in combinations(DECK, 4)][:65]
    with pytest.raises(TurnRiverChanceError, match="pair limit"):
        enumerate_turn_river_chance("2c3c4c5c", [
            [{"cards": cards, "weight": 1.0} for cards in hands],
            [{"cards": cards, "weight": 1.0} for cards in hands],
        ])

