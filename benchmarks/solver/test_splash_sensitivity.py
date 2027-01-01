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
    DEFAULT_TREE_6MAX,
    build_artifact,
    hand_identity,
    range_combos,
    transferred_policy_cost,
    SweepError,
    compare,
    decision_structure,
    ev_manifest,
    expected_root,
    fold_evs,
    load_tree,
    class_combos,
    open_frequency,
    open_range_gaps,
    open_rows,
    open_sensitivity_report,
    hand_class,
    range_classes,
    seat_range,
    parse_splashes,
    root_seat,
    seat_post,
    structure_differences,
    transfer_problems,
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
        self.expected = expected_root(10.0, 0.5, 1.0, [100.0] * 4)
        self.root = {
            "source": "blinds", "street": 0, "first_to_act": 2,
            "pot": 11.5, "dead_money": 10.0, "min_raise": 1.0,
            "posts": [0.5, 1.0, 0.0, 0.0], "stacks": [100.0] * 4,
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
        self.root["posts"] = [0.5, 11.0, 0.0, 0.0]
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
    """The committed tree, its seats and the arithmetic of its open."""

    def setUp(self) -> None:
        self.assertTrue(DEFAULT_TREE.is_file(), "the default tree is missing")
        self.tree = load_tree(DEFAULT_TREE)
        self.open = voluntary_open(self.tree, 0.5, 1.0)
        self.expected = expected_root(10.0, 0.5, 1.0, [100.0] * 4)

    def test_four_seats_post_only_the_blinds(self) -> None:
        self.assertEqual(self.expected["posts"], [0.5, 1.0, 0.0, 0.0])
        self.assertEqual(self.expected["first_to_act"], 2)
        self.assertEqual(self.expected["pot"], 11.5)
        self.assertEqual(seat_post(2, 0.5, 1.0), 0.0)

    def test_the_root_is_the_unposted_seat_and_its_open_is_the_raise(self) -> None:
        self.assertEqual(self.tree["root_index"], 0)
        self.assertEqual(root_seat(self.tree), 2)
        self.assertEqual(self.open["opener"], 2)
        self.assertEqual(self.open["node"], 1)
        self.assertEqual(self.open["actor"], 3)
        self.assertEqual(self.open["big_blind_node"], 3)
        self.assertAlmostEqual(self.open["increment_bb"], 5.0)
        self.assertAlmostEqual(self.open["paid_bb"], 6.0)
        self.assertAlmostEqual(self.open["bet_after_bb"], 6.0)

    def test_root_rows_are_found_at_the_tree_root(self) -> None:
        rows = [decision("AsAh", 2, 11.5,
                         [("fold", 0.5, 0.0), ("RAISE 5.00", 0.5, 0.1)], node=0)]
        validate_decision_rows(rows, self.expected, 0)
        rows[0]["pot_bb"] = 1.5
        with self.assertRaises(SweepError):
            validate_decision_rows(rows, self.expected, 0)

    def test_a_run_without_a_root_decision_is_refused(self) -> None:
        rows = [decision("AsAh", 3, 17.5, [("fold", 0.5, 0.0)], node=1)]
        with self.assertRaises(SweepError):
            validate_decision_rows(rows, self.expected, 0)

    def _rows(self) -> list[dict]:
        return [
            decision("AsAh", 2, 11.5,
                     [("fold", 0.5, 0.0), ("RAISE 5.00", 0.5, 0.1)], node=0),
            decision("KsKh", 3, 17.5,
                     [("fold", 0.5, 0.0), ("call", 0.5, 0.1)], node=1,
                     to_call=6.0),
            decision("QsQh", 1, 17.5,
                     [("fold", 0.5, 0.0), ("call", 0.5, 0.1)], node=3,
                     to_call=6.0),
        ]

    def test_the_open_pot_and_bet_must_match_the_arithmetic(self) -> None:
        rows = self._rows()
        validate_decision_rows(rows, self.expected, 0, self.open)

    def test_a_wrong_big_blind_pot_is_refused(self) -> None:
        rows = [dict(row) for row in self._rows()]
        rows[2]["pot_bb"] = 11.5
        with self.assertRaises(SweepError) as raised:
            validate_decision_rows(rows, self.expected, 0, self.open)
        self.assertIn("17.5", str(raised.exception))

    def test_a_wrong_big_blind_bet_is_refused(self) -> None:
        rows = [dict(row) for row in self._rows()]
        rows[2]["to_call_bb"] = 5.0
        with self.assertRaises(SweepError) as raised:
            validate_decision_rows(rows, self.expected, 0, self.open)
        self.assertIn("6", str(raised.exception))

    def test_a_missing_big_blind_row_is_refused(self) -> None:
        with self.assertRaises(SweepError) as raised:
            validate_decision_rows(self._rows()[:2], self.expected, 0, self.open)
        self.assertIn("open is unverified", str(raised.exception))

    def test_a_pot_sized_root_raise_is_not_supported(self) -> None:
        tree = dict(self.tree)
        tree["profiles"] = [{"id": "open_sizes", "sizes": [0.75], "pot_sizing": True}]
        with self.assertRaises(SweepError):
            voluntary_open(tree, 0.5, 1.0)

    def test_fold_ev_is_read_at_the_tree_root(self) -> None:
        rows = [
            decision("AsAh", 2, 11.5, [("fold", 0.5, 0.0)], node=0),
            decision("QsQh", 1, 17.5, [("fold", 0.5, 0.0)], node=4,
                     to_call=6.0),
        ]
        self.assertEqual(fold_evs(rows, 2, 0), [0.0])
        self.assertEqual(fold_evs(rows), [])


class OpenFrequencyTest(unittest.TestCase):
    """The one-number answer to what the splash does to the open."""

    def test_range_and_mean_of_the_root_raise_probabilities(self) -> None:
        rows = [
            decision("AsAh", 2, 11.5,
                     [("fold", 0.75, 0.0), ("RAISE 5.00", 0.25, 0.1)], node=0),
            decision("AsKs", 2, 11.5,
                     [("fold", 0.25, 0.0), ("RAISE 5.00", 0.75, 0.1)], node=0),
        ]
        result = open_frequency(rows, 0)
        self.assertEqual(result["action"], "RAISE 5.00")
        self.assertAlmostEqual(result["mean_probability"], 0.5)
        # A pair has 6 combos and a suited class 4, so the pair counts more.
        self.assertAlmostEqual(result["range_probability"], 0.45)

    def test_a_class_keeps_its_weight_however_many_rows_it_has(self) -> None:
        rows = [
            decision("AsAh", 2, 11.5,
                     [("fold", 0.75, 0.0), ("RAISE 5.00", 0.25, 0.1)], node=0),
            decision("AdAc", 2, 11.5,
                     [("fold", 0.25, 0.0), ("RAISE 5.00", 0.75, 0.1)], node=0),
            decision("AsKs", 2, 11.5,
                     [("fold", 0.25, 0.0), ("RAISE 5.00", 0.75, 0.1)], node=0),
        ]
        result = open_frequency(rows, 0)
        # Pairs average 0.5 and hold 6 combos; the suited class holds 4.
        self.assertAlmostEqual(result["range_probability"], 0.6)

    def test_class_combos_follow_the_hand_shape(self) -> None:
        self.assertEqual(class_combos("AA"), 6)
        self.assertEqual(class_combos("AKs"), 4)
        self.assertEqual(class_combos("AKo"), 12)

    def test_a_lane_without_a_raise_reports_nothing(self) -> None:
        rows = [decision("AsAh", 0, 1.5,
                         [("fold", 0.5, 0.0), ("all-in", 0.5, 0.1)])]
        self.assertIsNone(open_frequency(rows, -1))

    def test_shift_is_measured_against_the_baseline(self) -> None:
        baseline = {"open_frequency": {"action": "RAISE 5.00",
                                       "range_probability": 0.6,
                                       "mean_probability": 0.5}}
        cases = [{"splash_bb": 0.0,
                  "open_frequency": {"range_probability": 0.6,
                                     "mean_probability": 0.5}},
                 {"splash_bb": 5.0,
                  "open_frequency": {"range_probability": 0.9,
                                     "mean_probability": 0.8}}]
        report = open_sensitivity_report(cases, baseline)
        self.assertEqual(report["action"], "RAISE 5.00")
        self.assertAlmostEqual(report["by_splash"][1]["range_shift"], 0.3)
        self.assertAlmostEqual(report["by_splash"][1]["mean_shift"], 0.3)
        self.assertIsNone(open_sensitivity_report([], baseline))


class RangeClassesTest(unittest.TestCase):
    """The declared range, read as the classes the export must name."""

    def test_the_default_range_has_twenty_one_classes(self) -> None:
        classes = range_classes("AA-22,AK-AJ,KQ")
        self.assertEqual(len(classes), 21)
        self.assertIn("AA", classes)
        self.assertIn("22", classes)
        self.assertIn("AKs", classes)
        self.assertIn("AKo", classes)
        self.assertIn("AJs", classes)
        self.assertIn("AJ" + "o", classes)
        self.assertIn("KQs", classes)
        self.assertIn("KQo", classes)
        self.assertNotIn("A9s", classes)
        self.assertNotIn("KJs", classes)

    def test_plus_and_dash_expand_the_way_the_solver_reads_them(self) -> None:
        self.assertEqual(range_classes("88+")[-1], "AA")
        self.assertEqual(len(range_classes("88+")), 7)
        self.assertEqual(range_classes("AJs+"), ["AJs", "AQs", "AKs"])
        self.assertEqual(len(range_classes("AK-AJ")), 6)
        self.assertEqual(range_classes("KQ"), ["KQs", "KQo"])

    def test_a_concrete_combo_names_its_class_and_a_weight_is_dropped(self) -> None:
        self.assertEqual(range_classes("AsKh"), ["AKo"])
        self.assertEqual(range_classes("AA:0.5"), ["AA"])

    def test_a_token_it_cannot_expand_is_refused(self) -> None:
        for text in ("20%", "AK-K9", "AA+-", "ZZ", ""):
            with self.subTest(text=text), self.assertRaises(SweepError):
                range_classes(text)

    def test_the_opener_range_follows_the_seat(self) -> None:
        options = SimpleNamespace(range0="AA-22", range1="KK",
                                  range2=None, range3=None)
        self.assertEqual(seat_range(options, 0), "AA-22")
        self.assertEqual(seat_range(options, 1), "KK")
        self.assertEqual(seat_range(options, 2), "AA-22")

    def test_a_missing_class_is_named_by_splash(self) -> None:
        options = SimpleNamespace(range0="AA,KK", range1="AA",
                                  range2=None, range3=None)
        open_case = {"opener": 2}
        cases = [{"splash_bb": 0.0, "open_identities": ["AA", "KK"]},
                 {"splash_bb": 1.0, "open_identities": ["AA"]}]
        declared, gaps = open_range_gaps(cases, options, open_case)
        self.assertEqual(declared, ["AA", "KK"])
        self.assertEqual(gaps, [{"splash_bb": 1.0, "missing": ["KK"],
                                 "extra": []}])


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
              open_pot: float | None = None,
              big_blind_pot: float | None = None) -> dict:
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
            "open_frequency": open_frequency(rows, 0),
            "voluntary_open": ({"increment_bb": 5.0, "paid_bb": 6.0,
                                "bet_after_bb": 6.0,
                                "after_open": {"node": 2, "actor": 0,
                                               "pot_bb": open_pot,
                                               "to_call_bb": 6.0},
                                "big_blind": {
                                    "node": 3, "actor": 1,
                                    "pot_bb": (open_pot if big_blind_pot is None
                                               else big_blind_pot),
                                    "to_call_bb": 6.0}}
                               if open_pot is not None else None),
            "open_identities": (sorted({hand_class(str(row.get("hand")))
                                        for row in open_rows(rows, 0)})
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
            decision("AsAh", 2, 1.5,
                     [("fold", 0.5, 0.0), ("RAISE 5.00", 0.5, 0.1)], node=0),
            decision("KsKh", 0, 7.5,
                     [("fold", 0.5, 0.0), ("call", 0.5, 0.4)], node=2,
                     to_call=6.0),
            decision("QsQh", 1, 7.5,
                     [("fold", 0.5, 0.0), ("call", 0.5, 0.4)], node=3,
                     to_call=6.0),
        ]
        good = self._case(0.0, rows, open_pot=7.5, fold_ev_bb=[0.0])
        bad = self._case(10.0, rows, open_pot=17.5, big_blind_pot=11.5,
                         fold_ev_bb=[0.0])
        options = SimpleNamespace(
            splashes="0,10", sb=0.5, bb=1.0, stack=100.0, range0="AA",
            range1="AA", range2="AA", seed=1, iterations=10,
            samples=1, br_samples=1, ev_samples=1, desc_limit=16, repeat=1,
            tree=DEFAULT_TREE)
        with mock.patch.object(splash_sensitivity, "run_case",
                              side_effect=[good, bad]):
            with self.assertRaises(SweepError) as raised:
                build_artifact(Path("solver"), options, Path("out"))
        self.assertIn("voluntary_open_after_splash", str(raised.exception))
        self.assertIn("17.5", str(raised.exception))

    def test_an_incomplete_action_ev_row_fails_the_sweep(self) -> None:
        baseline = self._case(0.0, [
            decision("AsAh", 0, 1.5, [("fold", 0.5, -0.5), ("all-in", 0.5, 1.0)]),
        ])
        partial = self._case(10.0, [
            decision("AsAh", 0, 11.5, [("fold", 0.5, -0.5), ("all-in", 0.5, None)]),
        ])
        options = SimpleNamespace(
            splashes="0,10", sb=0.5, bb=1.0, stack=100.0, range0="AA",
            range1="AA", seed=1, iterations=10, samples=1, br_samples=1,
            ev_samples=1, desc_limit=16, repeat=1)
        with mock.patch.object(splash_sensitivity, "run_case",
                              side_effect=[baseline, partial]):
            with self.assertRaises(SweepError) as raised:
                build_artifact(Path("solver"), options, Path("out"))
        self.assertIn("transferred_strategy_cost_reported", str(raised.exception))
        self.assertIn("incomplete action EV row", str(raised.exception))

    def test_a_correct_open_passes_the_sweep(self) -> None:
        rows = [
            decision("AsAh", 2, 1.5,
                     [("fold", 0.5, 0.0), ("RAISE 5.00", 0.5, 0.1)], node=0),
            decision("KsKh", 0, 17.5,
                     [("fold", 0.5, 0.0), ("call", 0.5, 0.1)], node=2,
                     to_call=6.0),
            decision("QsQh", 1, 17.5,
                     [("fold", 0.5, 0.0), ("call", 0.5, 0.1)], node=3,
                     to_call=6.0),
        ]
        moved_rows = [
            decision("AsAh", 2, 11.5,
                     [("fold", 0.1, 0.0), ("RAISE 5.00", 0.9, 0.1)], node=0),
            decision("KsKh", 0, 17.5,
                     [("fold", 0.9, 0.0), ("call", 0.1, 0.1)], node=2,
                     to_call=6.0),
            decision("QsQh", 1, 17.5,
                     [("fold", 0.9, 0.0), ("call", 0.1, 0.1)], node=3,
                     to_call=6.0),
        ]
        baseline = self._case(0.0, rows, open_pot=7.5, fold_ev_bb=[0.0])
        splash10 = self._case(10.0, moved_rows, open_pot=17.5, fold_ev_bb=[0.0])
        options = SimpleNamespace(
            splashes="0,10", sb=0.5, bb=1.0, stack=100.0, range0="AA",
            range1="AA", range2="AA", seed=1, iterations=10,
            samples=1, br_samples=1, ev_samples=1, desc_limit=16, repeat=1,
            tree=DEFAULT_TREE)
        with mock.patch.object(splash_sensitivity, "run_case",
                              side_effect=[baseline, splash10]):
            artifact = build_artifact(Path("solver"), options, Path("out"))
        passed = {check["name"]: check["passed"] for check in artifact["checks"]}
        self.assertTrue(passed["voluntary_open_after_splash"])
        self.assertTrue(passed["open_frequency_reported"])
        self.assertEqual(len(artifact["open_sensitivity"]["by_splash"]), 2)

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

    def test_two_rows_of_one_class_at_one_node_are_refused(self) -> None:
        rows = [decision("QcKc", 1, 7.5, [("fold", 1.0, 0.5)], node=2),
                decision("QdKd", 1, 17.5, [("fold", 1.0, 0.5)], node=2)]
        with self.assertRaises(SweepError):
            compare(rows, rows)

    def test_the_same_class_at_two_nodes_is_two_infosets(self) -> None:
        rows = [decision("QcKc", 1, 7.5, [("fold", 1.0, 0.5)], node=2),
                decision("QdKd", 1, 17.5, [("fold", 1.0, 0.5)], node=3)]
        self.assertEqual(compare(rows, rows)["compared_infosets"], 2)

    def test_fold_ev_is_read_per_seat(self) -> None:
        rows = self.base + [
            decision("QsQh", 1, 11.5, [("fold", 1.0, 0.0), ("call", 0.0, None)]),
        ]
        self.assertEqual(fold_evs(rows, 0), [-0.5, -0.5])
        self.assertEqual(fold_evs(rows, 1), [0.0])


class SixMaxTest(unittest.TestCase):
    """The committed six-seat tree and its open walk."""

    def setUp(self) -> None:
        self.assertTrue(DEFAULT_TREE_6MAX.is_file(), "the six-seat tree is missing")
        self.tree = load_tree(DEFAULT_TREE_6MAX)
        self.open = voluntary_open(self.tree, 0.5, 1.0)
        self.expected = expected_root(10.0, 0.5, 1.0, [100.0] * 6, 6)

    def test_six_seats_post_two_blinds_and_four_nothing(self) -> None:
        self.assertEqual(self.expected["posts"], [0.5, 1.0, 0.0, 0.0, 0.0, 0.0])
        self.assertEqual(self.expected["first_to_act"], 2)
        self.assertEqual(self.expected["pot"], 11.5)

    def test_the_open_walks_four_folds_to_the_big_blind(self) -> None:
        self.assertEqual(root_seat(self.tree), 2)
        self.assertEqual(self.open["node"], 1)
        self.assertEqual(self.open["actor"], 3)
        self.assertEqual(self.open["big_blind_node"], 5)
        self.assertEqual(self.open["big_blind_actor"], 1)
        self.assertAlmostEqual(self.open["paid_bb"], 6.0)

    def test_five_seats_are_not_supported(self) -> None:
        with self.assertRaises(SweepError):
            expected_root(1.0, 0.5, 1.0, [100.0] * 5, 5)


class Plo4IdentityTest(unittest.TestCase):
    """A 4-card combo is its own infoset, not a Hold'em hand class."""

    def test_a_four_card_combo_is_its_own_key(self) -> None:
        self.assertEqual(hand_identity("AsAhKdQd", "plo4"), "QdKdAhAs")
        self.assertEqual(hand_identity("AsKh", "holdem"), "AKo")

    def test_a_repeated_or_short_combo_is_refused(self) -> None:
        for label in ("AsAsKdQd", "AsKdQd", "AsKdQdZz"):
            with self.subTest(label=label), self.assertRaises(SweepError):
                hand_identity(label, "plo4")

    def test_each_plo4_combo_weighs_one(self) -> None:
        rows = [decision("QdKdAhAs", 2, 11.5,
                         [("fold", 0.75, 0.0), ("RAISE 5.00", 0.25, 0.1)], node=0)]
        result = open_frequency(rows, 0, "plo4")
        self.assertAlmostEqual(result["range_probability"], 0.25)
        self.assertAlmostEqual(result["mean_probability"], 0.25)
        self.assertIn("PLO4", result["weighting"])

    def test_a_plo4_range_names_concrete_combos(self) -> None:
        self.assertEqual(range_combos("QdKdAhAs, QsQhJdTc"),
                         ["QdKdAhAs", "TcJdQhQs"])

    def test_a_plo4_range_gap_is_named(self) -> None:
        options = SimpleNamespace(range0="QdKdAhAs,TcJdQhQs",
                                  range1="QdKdAhAs")
        cases = [{"splash_bb": 0.0,
                  "open_identities": ["QdKdAhAs", "TcJdQhQs"]},
                 {"splash_bb": 1.0, "open_identities": ["QdKdAhAs"]}]
        declared, gaps = open_range_gaps(cases, options, {"opener": 2}, "plo4")
        self.assertEqual(declared, ["QdKdAhAs", "TcJdQhQs"])
        self.assertEqual(gaps[0]["splash_bb"], 1.0)
        self.assertEqual(gaps[0]["missing"], ["TcJdQhQs"])


class StrategyTransferTest(unittest.TestCase):
    """The local EV cost of reusing the zero-splash policy."""

    def test_the_native_policy_costs_nothing_to_itself(self) -> None:
        rows = [decision("AsAh", 2, 11.5,
                         [("fold", 0.25, 0.0), ("RAISE 5.00", 0.75, 1.0)], node=0)]
        result = transferred_policy_cost(rows, rows)
        self.assertAlmostEqual(result["mean_loss_bb"], 0.0)
        self.assertEqual(result["infosets"], 1)
        # The legend lives once in the artifact block, not in every splash.
        self.assertEqual(set(result), {"infosets", "infosets_skipped",
                                       "infosets_with_negative_loss",
                                       "mean_loss_bb", "max_loss_bb"})

    def test_the_zero_splash_policy_loses_where_it_differs(self) -> None:
        base = [decision("AsAh", 2, 11.5,
                         [("fold", 1.0, 0.0), ("RAISE 5.00", 0.0, 1.0)], node=0)]
        case = [decision("AsAh", 2, 21.5,
                         [("fold", 0.0, 0.0), ("RAISE 5.00", 1.0, 1.0)], node=0)]
        result = transferred_policy_cost(base, case)
        self.assertAlmostEqual(result["mean_loss_bb"], 1.0)
        self.assertAlmostEqual(result["max_loss_bb"], 1.0)
        self.assertEqual(result["infosets_with_negative_loss"], 0)

    def test_an_infoset_without_complete_ev_is_counted_not_averaged(self) -> None:
        base = [decision("AsAh", 2, 11.5, [("fold", 1.0, 0.0)], node=0)]
        case = [{"record": "decision", "hand": "AsAh", "actor": 2,
                 "tree_node_index": 0, "pot_bb": 11.5, "to_call_bb": 1.0,
                 "actions": [{"descriptor": "fold", "probability": 1.0}]}]
        result = transferred_policy_cost(base, case)
        self.assertEqual(result["infosets"], 0)
        self.assertEqual(result["infosets_skipped"], 1)
        self.assertIsNone(result["mean_loss_bb"])


class TransferCheckTest(unittest.TestCase):
    """The local cost is published only over every shared infoset."""

    def _case(self, splash: float, shared: int, infosets: int,
              skipped: int) -> dict:
        return {"splash_bb": splash,
                "comparison": {"compared_infosets": shared},
                "strategy_transfer": {"infosets": infosets,
                                      "infosets_skipped": skipped}}

    def test_a_complete_cost_passes(self) -> None:
        self.assertEqual(transfer_problems([self._case(10.0, 3, 3, 0)]), [])

    def test_an_incomplete_action_ev_row_fails(self) -> None:
        problems = transfer_problems([self._case(10.0, 3, 2, 1)])
        self.assertEqual(len(problems), 1)
        self.assertIn("incomplete action EV row", problems[0]["difference"])

    def test_a_shared_infoset_count_that_disagrees_fails(self) -> None:
        problems = transfer_problems([self._case(10.0, 3, 2, 0)])
        self.assertEqual(len(problems), 1)
        self.assertIn("3 shared", problems[0]["difference"])

    def test_the_baseline_case_is_not_scored(self) -> None:
        self.assertEqual(transfer_problems([{"splash_bb": 0.0,
                                             "comparison": {
                                                 "compared_infosets": 1}}]), [])


if __name__ == "__main__":
    unittest.main()
