import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from behavioral_policy_identity import (
    duplicate_groups,
    joint_policy_identity,
    seat_policy_identity,
    supported_behavior_identity,
    weighting_summary,
)


def profile():
    return {
        "board": "KdKsTd8h3d",
        "tree_hash": "tree",
        "range_hashes": ["r0", "r1"],
        "combo_width": 2,
        "strategy_hash": "full-a",
        "decisions": [
            {
                "node": 0,
                "player": 0,
                "path": "root",
                "action_ids": ["check", "bet"],
                "probabilities": [[0.75, 0.25], [0.25, 0.75]],
            },
            {
                "node": 1,
                "player": 1,
                "path": "reply",
                "action_ids": ["fold", "call"],
                "probabilities": [[0.5, 0.4], [0.5, 0.6]],
            },
        ],
    }


def test_seat_identity_ignores_other_seat_but_joint_identity_does_not():
    left = profile()
    right = copy.deepcopy(left)
    right["strategy_hash"] = "full-b"
    right["decisions"][1]["probabilities"] = [[1.0, 1.0], [0.0, 0.0]]
    assert joint_policy_identity(left) != joint_policy_identity(right)
    assert seat_policy_identity(left, 0) == seat_policy_identity(right, 0)
    assert seat_policy_identity(left, 1) != seat_policy_identity(right, 1)


def test_structural_identity_distinguishes_unreachable_combo_but_supported_does_not():
    left = profile()
    right = copy.deepcopy(left)
    right["decisions"][0]["probabilities"] = [[0.75, 0.8], [0.25, 0.2]]
    assert seat_policy_identity(left, 0) != seat_policy_identity(right, 0)
    reach = {0: [1.0, 0.0]}
    assert supported_behavior_identity(left, 0, reach) == supported_behavior_identity(
        right, 0, reach
    )


def test_duplicate_groups_and_declared_vs_distinct_weighting():
    ids = {"a": "x", "b": "x", "c": "y", "d": "z"}
    assert duplicate_groups(ids) == [["a", "b"]]
    result = weighting_summary({"a": 1, "b": 1, "c": 5, "d": 9}, ids)
    assert result["declared_model_count"] == 4
    assert result["distinct_behavior_count"] == 3
    assert result["behavior_weights"]["x"] == 0.5
    assert result["declared_weighted_mean"] == 4.0
    assert result["distinct_behavior_mean"] == 5.0


def test_distinct_behavior_mean_is_input_order_independent_for_unequal_values():
    values = {"a": 1.0, "b": 3.0, "c": 9.0}
    identities = {"a": "x", "b": "x", "c": "y"}
    expected = weighting_summary(values, identities)["distinct_behavior_mean"]
    reversed_values = dict(reversed(list(values.items())))
    reversed_identities = dict(reversed(list(identities.items())))
    assert expected == pytest.approx(5.5)
    assert weighting_summary(reversed_values, reversed_identities)[
        "distinct_behavior_mean"
    ] == pytest.approx(expected)
    prior = {"a": 0.1, "b": 0.3, "c": 0.6}
    weighted = weighting_summary(values, identities, prior)["distinct_behavior_mean"]
    assert weighted == pytest.approx(6.4)


def test_rejects_nonfinite_values_and_bad_reach():
    ids = {"a": "x"}
    with pytest.raises(ValueError):
        weighting_summary({"a": float("nan")}, ids)
    with pytest.raises(ValueError):
        supported_behavior_identity(profile(), 0, {0: [1.0]})


def test_zero_prior_behavior_group_is_excluded_from_the_weighted_behavior_mean():
    result = weighting_summary(
        {"a": 1.0, "b": 2.0},
        {"a": "x", "b": "y"},
        {"a": 1.0, "b": 0.0},
    )
    assert result["declared_weighted_mean"] == pytest.approx(1.0)
    assert result["distinct_behavior_mean"] == pytest.approx(1.0)
    assert result["distinct_behavior_count"] == 2
    assert result["behavior_weights"] == {"x": 1.0, "y": 0.0}
    # worst_case ranges over every declared model, including zero-prior ones.
    assert result["worst_case"] == 1.0


def test_zero_prior_duplicate_group_keeps_other_groups_weighted():
    result = weighting_summary(
        {"a": 100.0, "b": 200.0, "c": 3.0, "d": 7.0},
        {"a": "x", "b": "x", "c": "y", "d": "z"},
        {"a": 0.0, "b": 0.0, "c": 1.0, "d": 3.0},
    )
    assert result["distinct_behavior_mean"] == pytest.approx(6.0)
    assert result["declared_weighted_mean"] == pytest.approx(6.0)


def test_prior_whose_total_overflows_is_rejected_instead_of_zeroing_weights():
    with pytest.raises(ValueError, match="finite total"):
        weighting_summary(
            {"a": 5.0, "b": 7.0},
            {"a": "x", "b": "y"},
            {"a": 1e308, "b": 1e308},
        )


@pytest.mark.parametrize("probabilities", [None, [[0.5], [0.5, 0.5]], [[0.5], [0.5]]])
def test_malformed_policy_vectors_are_rejected_with_a_validation_error(probabilities):
    malformed = profile()
    malformed["decisions"][0]["probabilities"] = probabilities
    with pytest.raises(ValueError, match="shape|combo index"):
        seat_policy_identity(malformed, 0)
