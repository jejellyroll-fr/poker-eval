#!/usr/bin/env python3
"""Unit tests for the #586 splash sensitivity sweep helpers.

These tests use synthetic rows only; they do not run the solver. A changed
root, a debited seat, a redistributed fold EV or an incomplete comparison must
fail before the sweep publishes an artifact.
"""

from __future__ import annotations

import unittest

from splash_sensitivity import (
    SweepError,
    compare,
    expected_root,
    fold_evs,
    parse_splashes,
    validate_decision_rows,
    validate_root,
)


def decision(hand: str, actor: int, pot: float, actions: list[tuple[str, float, float]],
             node: int = -1) -> dict:
    return {
        "record": "decision",
        "hand": hand,
        "actor": actor,
        "tree_node_index": node,
        "pot_bb": pot,
        "to_call_bb": 1.0,
        "actions": [
            {"descriptor": name, "probability": probability, "ev_bb": ev}
            for name, probability, ev in actions
        ],
    }


class SplashListTest(unittest.TestCase):
    def test_parses_and_sorts_without_the_zero_baseline(self) -> None:
        self.assertEqual(parse_splashes("10,0.5,0"), [0.0, 0.5, 10.0])

    def test_rejects_a_missing_baseline(self) -> None:
        with self.assertRaises(SweepError):
            parse_splashes("1,2")

    def test_rejects_negative_duplicate_and_infinite_amounts(self) -> None:
        for text in ("0,-1", "0,0", "0,inf", "0,nan", "0,,1"):
            with self.assertRaises(SweepError):
                parse_splashes(text)


class RootTest(unittest.TestCase):
    def setUp(self) -> None:
        self.expected = expected_root(10.0, 0.5, 1.0, [100.0, 100.0])
        self.root = {
            "source": "blinds", "street": 0, "first_to_act": 0,
            "pot": 11.5, "dead_money": 10.0, "min_raise": 1.0,
            "posts": [0.5, 1.0], "stacks": [100.0, 100.0],
        }

    def test_expected_root_counts_the_splash_once(self) -> None:
        self.assertEqual(self.expected["pot"], 11.5)
        self.assertEqual(self.expected["dead_money"], 10.0)
        self.assertEqual(self.expected["min_raise"], 1.0)

    def test_accepts_the_declared_root(self) -> None:
        validate_root(self.root, self.expected)

    def test_rejects_a_pot_without_the_splash(self) -> None:
        self.root["pot"] = 1.5
        with self.assertRaises(SweepError):
            validate_root(self.root, self.expected)

    def test_rejects_a_charged_seat(self) -> None:
        self.root["posts"] = [0.5, 11.0]
        with self.assertRaises(SweepError):
            validate_root(self.root, self.expected)

    def test_rejects_a_changed_minimum_raise(self) -> None:
        self.root["min_raise"] = 11.0
        with self.assertRaises(SweepError):
            validate_root(self.root, self.expected)

    def test_rejects_a_wrong_actor(self) -> None:
        self.root["first_to_act"] = 1
        with self.assertRaises(SweepError):
            validate_root(self.root, self.expected)

    def test_decision_rows_must_see_the_same_pot(self) -> None:
        rows = [decision("AsAh", 0, 11.5, [("fold", 0.5, -0.5), ("all-in", 0.5, 0.0)])]
        validate_decision_rows(rows, self.expected)
        rows[0]["pot_bb"] = 1.5
        with self.assertRaises(SweepError):
            validate_decision_rows(rows, self.expected)


class ComparisonTest(unittest.TestCase):
    def setUp(self) -> None:
        self.base = [
            decision("AsAh", 0, 1.5, [("fold", 0.5, -0.5), ("all-in", 0.5, 1.0)]),
            decision("KsKh", 0, 1.5, [("fold", 0.9, -0.5), ("all-in", 0.1, 0.2)]),
        ]

    def test_identical_policies_have_zero_distance(self) -> None:
        result = compare(self.base, self.base)
        self.assertEqual(result["status"], "comparable")
        self.assertEqual(result["mean_total_variation"], 0.0)
        self.assertEqual(result["max_total_variation"], 0.0)
        self.assertEqual(result["infosets_over_0_05_total_variation"], 0)

    def test_moved_probability_is_measured(self) -> None:
        case = [
            decision("AsAh", 0, 11.5, [("fold", 0.1, -0.5), ("all-in", 0.9, 1.0)]),
            decision("KsKh", 0, 11.5, [("fold", 0.6, -0.5), ("all-in", 0.4, 0.2)]),
        ]
        result = compare(self.base, case)
        self.assertAlmostEqual(result["mean_total_variation"], 0.35, places=12)
        self.assertAlmostEqual(result["max_total_variation"], 0.4, places=12)
        self.assertAlmostEqual(
            result["mean_probability_shift_by_action"]["all-in"], 0.35, places=12)
        self.assertEqual(result["ev_delta_samples"], 4)

    def test_missing_infosets_are_not_averaged_away(self) -> None:
        case = [
            decision("AsAh", 0, 11.5, [("fold", 0.1, -0.5), ("all-in", 0.9, 1.0)]),
        ]
        result = compare(self.base, case)
        self.assertEqual(result["status"], "unsupported_coverage")
        self.assertEqual(result["baseline_only_infosets"], 1)

    def test_fold_ev_is_read_per_seat(self) -> None:
        rows = self.base + [
            decision("QsQh", 1, 11.5, [("fold", 1.0, 0.0), ("call", 0.0, None)]),
        ]
        self.assertEqual(fold_evs(rows, 0), [-0.5, -0.5])
        self.assertEqual(fold_evs(rows, 1), [0.0])


if __name__ == "__main__":
    unittest.main()
