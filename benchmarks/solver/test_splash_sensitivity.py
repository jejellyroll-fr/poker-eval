#!/usr/bin/env python3
"""Unit tests for the #586 splash sensitivity sweep helpers.

These tests use synthetic rows only; they do not run the solver. A changed
root, a debited seat, a redistributed fold EV or an incomplete comparison must
fail before the sweep publishes an artifact.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import splash_sensitivity
from splash_sensitivity import (
    DEFAULT_TREE,
    build_artifact,
    SweepError,
    compare,
    decision_structure,
    ev_manifest,
    expected_root,
    fold_evs,
    load_tree,
    parse_splashes,
    structure_differences,
    validate_decision_rows,
    validate_ev_identity,
    validate_root,
    voluntary_open,
)


def decision(hand: str, actor: int, pot: float, actions: list[tuple[str, float, float]],
             node: int = -1, to_call: float = 1.0) -> dict:
    return {
        "record": "decision",
        "hand": hand,
        "actor": actor,
        "tree_node_index": node,
        "pot_bb": pot,
        "to_call_bb": to_call,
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


class TreeOpenTest(unittest.TestCase):
    """The committed tree, its root index and the arithmetic of its open."""

    def setUp(self) -> None:
        self.assertTrue(DEFAULT_TREE.is_file(), "the default tree is missing")
        self.tree = load_tree(DEFAULT_TREE)
        self.open = voluntary_open(self.tree, 0.5, 1.0)
        self.expected = expected_root(10.0, 0.5, 1.0, [100.0, 100.0])

    def test_the_root_is_the_first_node_and_the_open_is_its_raise(self) -> None:
        self.assertEqual(self.tree["root_index"], 0)
        self.assertEqual(self.open["node"], 2)
        self.assertEqual(self.open["actor"], 1)
        self.assertAlmostEqual(self.open["increment_bb"], 5.5)
        self.assertAlmostEqual(self.open["paid_bb"], 6.0)
        self.assertAlmostEqual(self.open["bet_after_bb"], 6.5)

    def test_root_rows_are_found_at_the_tree_root(self) -> None:
        rows = [decision("AsAh", 0, 11.5,
                         [("fold", 0.5, -0.5), ("RAISE 5.50", 0.5, 0.1)], node=0)]
        validate_decision_rows(rows, self.expected, 0)
        rows[0]["pot_bb"] = 1.5
        with self.assertRaises(SweepError):
            validate_decision_rows(rows, self.expected, 0)

    def test_a_run_without_a_root_decision_is_refused(self) -> None:
        rows = [decision("AsAh", 1, 17.5, [("fold", 0.5, 0.0)], node=2)]
        with self.assertRaises(SweepError):
            validate_decision_rows(rows, self.expected, 0)

    def test_the_open_must_show_the_pot_and_bet_its_arithmetic_gives(self) -> None:
        rows = [
            decision("AsAh", 0, 11.5,
                     [("fold", 0.5, -0.5), ("RAISE 5.50", 0.5, 0.1)], node=0),
            decision("KsKh", 1, 17.5,
                     [("fold", 0.5, 0.5), ("call", 0.5, 0.4)], node=2,
                     to_call=6.5),
        ]
        validate_decision_rows(rows, self.expected, 0, self.open)
        changed_pot = [dict(rows[0]), dict(rows[1])]
        changed_pot[1]["pot_bb"] = 11.5
        with self.assertRaises(SweepError) as raised:
            validate_decision_rows(changed_pot, self.expected, 0, self.open)
        self.assertIn("17.5", str(raised.exception))
        changed_call = [dict(rows[0]), dict(rows[1])]
        changed_call[1]["to_call_bb"] = 5.0
        with self.assertRaises(SweepError) as raised:
            validate_decision_rows(changed_call, self.expected, 0, self.open)
        self.assertIn("6.5", str(raised.exception))

    def test_an_open_that_no_run_reached_is_refused(self) -> None:
        rows = [decision("AsAh", 0, 11.5,
                         [("fold", 0.5, -0.5), ("RAISE 5.50", 0.5, 0.1)], node=0)]
        with self.assertRaises(SweepError) as raised:
            validate_decision_rows(rows, self.expected, 0, self.open)
        self.assertIn("open is unverified", str(raised.exception))

    def test_a_pot_sized_root_raise_is_not_supported(self) -> None:
        tree = dict(self.tree)
        tree["profiles"] = [{"id": "open_sizes", "sizes": [0.75], "pot_sizing": True}]
        with self.assertRaises(SweepError):
            voluntary_open(tree, 0.5, 1.0)

    def test_fold_ev_is_read_at_the_tree_root(self) -> None:
        rows = [
            decision("AsAh", 0, 11.5, [("fold", 0.5, -0.5)], node=0),
            decision("KsKh", 1, 17.5, [("fold", 0.5, 0.5)], node=2, to_call=6.5),
        ]
        self.assertEqual(fold_evs(rows, 0, 0), [-0.5])
        self.assertEqual(fold_evs(rows), [])


class StructureTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = [
            decision("AsAh", 0, 1.5, [("fold", 0.5, -0.5), ("all-in", 0.5, 1.0)]),
            decision("KsKh", 0, 1.5, [("all-in", 0.1, 0.2), ("fold", 0.9, -0.5)]),
            decision("AsAh", 1, 11.5, [("fold", 1.0, 0.5), ("call", 0.0, 0.4)], node=7),
            {"record": "manifest", "schema": "pe-preflop-action-ev/v1"},
        ]

    def test_records_nodes_actors_and_legal_actions(self) -> None:
        structure = decision_structure(self.rows)
        self.assertEqual(structure["decision_nodes"], 2)
        self.assertEqual(structure["actors"], [0, 1])
        self.assertEqual(structure["legal_actions"], ["all-in", "call", "fold"])
        self.assertEqual(structure["infosets"], 3)
        self.assertEqual([entry["node"] for entry in structure["nodes"]], [-1, 7])
        self.assertEqual(structure["nodes"][0]["actions"], ["all-in", "fold"])
        self.assertTrue(structure["fingerprint"].startswith("sha256:"))

    def test_pot_and_probabilities_are_not_part_of_the_structure(self) -> None:
        other = [
            decision("AsAh", 0, 11.5, [("fold", 0.1, -0.5), ("all-in", 0.9, 1.0)]),
            decision("KsKh", 0, 11.5, [("all-in", 0.4, 0.2), ("fold", 0.6, -0.5)]),
            decision("AsAh", 1, 21.5, [("call", 0.9, 0.4), ("fold", 0.1, 0.5)], node=7),
        ]
        self.assertEqual(decision_structure(self.rows)["fingerprint"],
                         decision_structure(other)["fingerprint"])
        self.assertEqual(
            structure_differences(decision_structure(self.rows),
                                  decision_structure(other)), [])

    def test_a_missing_or_new_node_is_a_difference(self) -> None:
        other = [row for row in self.rows if row.get("tree_node_index") != 7]
        differences = structure_differences(decision_structure(self.rows),
                                           decision_structure(other))
        self.assertEqual(differences, ["node 7 call,fold is missing"])

    def test_a_changed_actor_or_action_set_is_a_difference(self) -> None:
        moved = [row for row in self.rows if row.get("tree_node_index") != 7] + [
            decision("AsAh", 0, 11.5, [("fold", 1.0, -0.5), ("all-in", 0.0, 0.4)], node=7),
        ]
        differences = structure_differences(decision_structure(self.rows),
                                           decision_structure(moved))
        self.assertEqual(differences, ["node 7 actor P1 -> P0",
                                       "node 7 actions call,fold -> all-in,fold"])

    def test_a_run_may_not_describe_one_node_twice(self) -> None:
        conflicting = self.rows + [
            decision("QsQh", 1, 1.5, [("fold", 1.0, -0.5)], node=-1),
        ]
        with self.assertRaises(SweepError):
            decision_structure(conflicting)
        conflicting = self.rows + [
            decision("QsQh", 0, 1.5, [("jab", 1.0, -0.5)], node=-1),
        ]
        with self.assertRaises(SweepError):
            decision_structure(conflicting)

    def test_a_run_without_decisions_is_rejected(self) -> None:
        with self.assertRaises(SweepError):
            decision_structure([{"record": "manifest"}])


def manifest(identity: str | None = "0x00000000000000aa",
             kind: str | None = "game_fingerprint") -> dict:
    record = {"record": "manifest", "schema": "pe-preflop-action-ev/v1",
              "context_identity": identity}
    if kind is not None:
        record["context_identity_kind"] = kind
    return record


class EvIdentityTest(unittest.TestCase):
    def test_the_matching_game_passes(self) -> None:
        validate_ev_identity([manifest()], "0x00000000000000aa")

    def test_a_manifest_without_an_identity_is_refused(self) -> None:
        for identity in (None, ""):
            with self.assertRaises(SweepError):
                validate_ev_identity([manifest(identity)], "0x00000000000000aa")

    def test_another_splash_game_is_refused(self) -> None:
        with self.assertRaises(SweepError) as raised:
            validate_ev_identity([manifest("0x00000000000000bb")],
                                 "0x00000000000000aa", 10.0)
        self.assertIn("splash 10", str(raised.exception))
        self.assertIn("0x00000000000000bb", str(raised.exception))
        self.assertIn("0x00000000000000aa", str(raised.exception))

    def test_a_non_game_identity_is_refused(self) -> None:
        with self.assertRaises(SweepError):
            validate_ev_identity([manifest("decision-context", None)],
                                 "0x00000000000000aa")
        with self.assertRaises(SweepError):
            validate_ev_identity([manifest("0x00000000000000aa", "row")],
                                 "0x00000000000000aa")

    def test_the_manifest_must_be_present_once(self) -> None:
        with self.assertRaises(SweepError):
            ev_manifest([])
        with self.assertRaises(SweepError):
            ev_manifest([manifest(), manifest()])


class FailClosedTest(unittest.TestCase):
    def _case(self, splash: float, rows: list[dict],
              fingerprint: str | None = None,
              fold_ev_bb: list[float] | None = None,
              open_pot: float | None = None) -> dict:
        return {
            "splash_bb": splash,
            "root": {"pot": 1.5 + splash},
            "metrics": {"nash_conv_bb_per_game": 1.0},
            "infosets": len(rows),
            "iterations": 10,
            "strategy_fingerprint": "sha256:test",
            "game_fingerprint": (fingerprint if fingerprint is not None
                                 else "0x%016x" % (int(splash * 16) + 1)),
            "decision_structure": decision_structure(rows),
            "repeat_count": 1,
            "fold_ev_bb": [-0.5] if fold_ev_bb is None else fold_ev_bb,
            "voluntary_open": ({"node": 2, "actor": 1, "pot_bb": open_pot,
                                "to_call_bb": 6.5}
                               if open_pot is not None else None),
            "_rows": rows,
        }

    def test_a_missing_or_wrong_fold_loss_fails_the_sweep(self) -> None:
        rows = [
            decision("AsAh", 0, 1.5, [("fold", 0.5, -0.5), ("all-in", 0.5, 1.0)]),
        ]
        options = SimpleNamespace(
            splashes="0", sb=0.5, bb=1.0, stack=100.0, range0="AA",
            range1="AA", seed=1, iterations=10, samples=1, br_samples=1,
            ev_samples=1, desc_limit=16, repeat=1)
        for fold_ev_bb in ([], [-0.3]):
            case = self._case(0.0, rows, fold_ev_bb=fold_ev_bb)
            with mock.patch.object(splash_sensitivity, "run_case",
                                  side_effect=[case]):
                with self.assertRaises(SweepError) as raised:
                    build_artifact(Path("solver"), options, Path("out"))
            self.assertIn("fold", str(raised.exception))

    def test_a_reused_game_identity_fails_the_sweep(self) -> None:
        rows = [
            decision("AsAh", 0, 1.5, [("fold", 0.5, -0.5), ("all-in", 0.5, 1.0)]),
        ]
        baseline = self._case(0.0, rows, fingerprint="0x00000000000000aa")
        reused = self._case(10.0, rows, fingerprint="0x00000000000000aa")
        options = SimpleNamespace(
            splashes="0,10", sb=0.5, bb=1.0, stack=100.0, range0="AA",
            range1="AA", seed=1, iterations=10, samples=1, br_samples=1,
            ev_samples=1, desc_limit=16, repeat=1)
        with mock.patch.object(splash_sensitivity, "run_case",
                              side_effect=[baseline, reused]):
            with self.assertRaises(SweepError) as raised:
                build_artifact(Path("solver"), options, Path("out"))
        self.assertIn("game_identity_distinguishes_splash", str(raised.exception))
        self.assertIn("same_game_as_splash_bb", str(raised.exception))

    def test_a_changed_tree_fails_the_sweep(self) -> None:
        baseline = self._case(0.0, [
            decision("AsAh", 0, 1.5, [("fold", 0.5, -0.5), ("all-in", 0.5, 1.0)]),
        ])
        changed = self._case(10.0, [
            decision("AsAh", 0, 11.5, [("fold", 1.0, -0.5)], node=4),
        ])
        options = SimpleNamespace(
            splashes="0,10", sb=0.5, bb=1.0, stack=100.0, range0="AA",
            range1="AA", seed=1, iterations=10, samples=1, br_samples=1,
            ev_samples=1, desc_limit=16, repeat=1)
        with mock.patch.object(splash_sensitivity, "run_case",
                              side_effect=[baseline, changed]):
            with self.assertRaises(SweepError) as raised:
                build_artifact(Path("solver"), options, Path("out"))
        self.assertIn("decision_structure_stable", str(raised.exception))
        self.assertIn("node 4 fold is new", str(raised.exception))

    def test_an_open_that_disagrees_with_its_arithmetic_fails_the_sweep(self) -> None:
        rows = [
            decision("AsAh", 0, 1.5,
                     [("fold", 0.5, -0.5), ("RAISE 5.50", 0.5, 0.1)], node=0),
            decision("KsKh", 1, 7.5,
                     [("fold", 0.5, 0.5), ("call", 0.5, 0.4)], node=2,
                     to_call=6.5),
        ]
        good = self._case(0.0, rows, open_pot=7.5)
        bad = self._case(10.0, rows, open_pot=11.5)
        options = SimpleNamespace(
            splashes="0,10", sb=0.5, bb=1.0, stack=100.0, range0="AA",
            range1="AA", seed=1, iterations=10, samples=1, br_samples=1,
            ev_samples=1, desc_limit=16, repeat=1, tree=DEFAULT_TREE)
        with mock.patch.object(splash_sensitivity, "run_case",
                              side_effect=[good, bad]):
            with self.assertRaises(SweepError) as raised:
                build_artifact(Path("solver"), options, Path("out"))
        self.assertIn("voluntary_open_after_splash", str(raised.exception))
        self.assertIn("17.5", str(raised.exception))

    def test_an_unchanged_tree_passes(self) -> None:
        baseline = self._case(0.0, [
            decision("AsAh", 0, 1.5, [("fold", 0.5, -0.5), ("all-in", 0.5, 1.0)]),
        ])
        moved = self._case(10.0, [
            decision("AsAh", 0, 11.5, [("fold", 0.2, -0.5), ("all-in", 0.8, 1.0)]),
        ])
        options = SimpleNamespace(
            splashes="0,10", sb=0.5, bb=1.0, stack=100.0, range0="AA",
            range1="AA", seed=1, iterations=10, samples=1, br_samples=1,
            ev_samples=1, desc_limit=16, repeat=1)
        with mock.patch.object(splash_sensitivity, "run_case",
                              side_effect=[baseline, moved]):
            artifact = build_artifact(Path("solver"), options, Path("out"))
        self.assertTrue(artifact["decision_structure"]["identical"])
        self.assertEqual(artifact["baseline"]["game_fingerprint"],
                         artifact["cases"][0]["game_fingerprint"])
        self.assertEqual(len(artifact["decision_structure"]
                             ["fingerprints_by_splash"]), 2)
        self.assertEqual(artifact["decision_structure"]
                         ["fingerprints_by_splash"][0]["fingerprint"],
                         artifact["decision_structure"]
                         ["fingerprints_by_splash"][1]["fingerprint"])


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

    def test_a_class_names_one_infoset_whatever_combo_was_sampled(self) -> None:
        left = [decision("QcKc", 1, 7.5, [("fold", 1.0, 0.5)], node=2, to_call=6.5)]
        right = [decision("QdKd", 1, 17.5, [("fold", 1.0, 0.5)], node=2, to_call=6.5)]
        result = compare(left, right)
        self.assertEqual(result["coverage"], 1.0)
        self.assertEqual(result["compared_infosets"], 1)
        self.assertEqual(result["mean_total_variation"], 0.0)

    def test_two_rows_of_one_class_in_a_run_are_refused(self) -> None:
        rows = [decision("QcKc", 1, 7.5, [("fold", 1.0, 0.5)], node=2),
                decision("QdKd", 1, 17.5, [("fold", 1.0, 0.5)], node=3)]
        with self.assertRaises(SweepError):
            compare(rows, rows)

    def test_fold_ev_is_read_per_seat(self) -> None:
        rows = self.base + [
            decision("QsQh", 1, 11.5, [("fold", 1.0, 0.0), ("call", 0.0, None)]),
        ]
        self.assertEqual(fold_evs(rows, 0), [-0.5, -0.5])
        self.assertEqual(fold_evs(rows, 1), [0.0])


if __name__ == "__main__":
    unittest.main()
