#!/usr/bin/env python3
"""Exercise solver-profile row export and C rule/scorecard fitting (#555)."""

from __future__ import annotations

import io
import json
import os
import random
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from solver_profile_rows import (
    REPORT_SCHEMA,
    SolverProfileError,
    _forward_reach,
    build_context_record,
    context_csv_text,
    evaluate_solver_profile_rows,
    export_decision_rows,
    main,
    omaha_best_value,
    parse_weighted_range,
    rows_csv_text,
    summarize_solver_profile_rows,
)

FIXTURE = ROOT / "research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json"
FIXTURE_V2 = ROOT / (
    "research/strategy_generalization/fixtures/solver-plo4-profile-rows-v2.json"
)
FIXTURE_V3 = ROOT / (
    "research/strategy_generalization/fixtures/solver-plo4-profile-rows-v3.json"
)
FIXTURE_V4 = ROOT / (
    "research/strategy_generalization/fixtures/solver-plo4-profile-rows-v4.json"
)
LANE_A = os.environ.get("PE_PLO4_LANE_A")
CERTIFY = os.environ.get("PE_PLO4_CERTIFY")
STRATEGY_RULES = os.environ.get("PE_STRATEGY_RULES")

CONTEXT_COLUMNS = (
    "decision_context_hash,game_id,variant_id,deck_card_count,street_id,"
    "acting_seat,seat_count,board_card_count,board_mask,legal_action_count,"
    "canonical_game_hash,game_tree_hash,frozen_policy_hash,"
    "ordered_history_hash,seat_state_hash,pot_commitments_stacks_hash,"
    "rules_hash,payoff_hash,rake_hash,antes_hash,legal_actions_hash,"
    "range_provenance_hash,chance_provenance_hash"
)


def tiny_manifest() -> dict:
    return {
        "schema": "pe-plo4-river-tree/v1",
        "version": 1,
        "seats": 2,
        "board": "2s,3d,4h,5c,9c",
        "pot": 20,
        "invested": [0, 0],
        "stacks": [80, 80],
        "big_blind": 2,
        "rake": 0,
        "rounding_chip": 1,
        "pot_limit": True,
        "bet_fractions": [0.5, 1.0],
        "raise_fractions": [1.0],
        "min_raise": 2,
        "tree_hash": "sha256:" + "a" * 64,
        "ranges": [
            {"player": 0, "hash": "sha256:" + "b" * 64},
            {"player": 1, "hash": "sha256:" + "c" * 64},
        ],
        "nodes": [
            {
                "id": 0,
                "path": "r",
                "terminal": False,
                "player": 1,
                "pot": 20,
                "to_call": 0,
                "stacks": [80, 80],
                "round_contrib": [0, 0],
                "invested": [0, 0],
                "min_raise": 2,
                "actions": [
                    {"id": "check", "kind": "check", "child": 1},
                    {"id": "bet", "kind": "bet", "child": 2},
                ],
            },
            {
                "id": 1,
                "path": "r/check",
                "terminal": True,
                "terminal_kind": "showdown",
                "winner": None,
                "pot": 20,
                "invested": [0, 0],
                "rake": 0,
                "payoff": None,
            },
            {
                "id": 2,
                "path": "r/bet",
                "terminal": True,
                "terminal_kind": "fold",
                "winner": 1,
                "pot": 20,
                "invested": [0, 0],
                "rake": 0,
                "payoff": [-5.0, 5.0],
            },
        ],
    }


def tiny_spec() -> dict:
    return {
        "profile_id": "tiny-profile",
        "board": "2s3d4h5c9c",
        "range0": "AsAhKdQd:2",
        "range1": "AcAdJcTd:3",
    }


def tiny_profile_document() -> dict:
    return {
        "strategy_hash": "sha256:" + "d" * 64,
        "decisions": [
            {
                "node": 0,
                "path": "r",
                "player": 1,
                "action_ids": ["check", "bet"],
                "probabilities": [[0.25], [0.75]],
            },
        ],
    }


class SolverProfileRowUnitTests(unittest.TestCase):
    def test_weighted_range_parses_and_sorts_by_hand_mask(self) -> None:
        parsed = parse_weighted_range("AsAhKdQd:2,7c7d7h7s:0.5", "range")
        self.assertEqual([entry["label"] for entry in parsed],
                         ["7c7d7h7s", "AsAhKdQd"])
        self.assertEqual([entry["weight"] for entry in parsed], [0.5, 2.0])
        self.assertGreater(parsed[1]["mask"], parsed[0]["mask"])
        self.assertEqual(parsed[1]["cards"], ("As", "Ah", "Kd", "Qd"))

    def test_weighted_range_rejects_malformed_or_duplicate_entries(self) -> None:
        cases = [
            ("", "non-empty"),
            ("AsAhKd:1", "four cards"),
            ("AsAhKdKd:1", "repeats a card"),
            ("AsAhKdQd:abc", "invalid weight"),
            ("AsAhKdQd:-1", "finite and nonnegative"),
            ("AsAhKdQd:1,AsKhQcJc:1,AsAhKdQd:2", "repeats a hand mask"),
        ]
        for text, pattern in cases:
            with self.subTest(text=text), \
                    self.assertRaisesRegex(SolverProfileError, pattern):
                parse_weighted_range(text, "range")

    def test_omaha_evaluator_uses_exactly_two_hole_and_three_board_cards(self) -> None:
        self.assertEqual(
            omaha_best_value(("Ah", "Kh", "2s", "3c"),
                             ["Qh", "Jh", "Th", "2c", "3d"])[:2],
            (8, 12),
        )
        self.assertEqual(
            omaha_best_value(("As", "2d", "7c", "8h"),
                             ["3c", "4h", "5s", "Kd", "Qh"])[:2],
            (4, 3),
        )
        self.assertEqual(
            omaha_best_value(("As", "Ad", "2c", "3h"),
                             ["Ah", "Kc", "Kd", "2s", "7c"])[:3],
            (6, 12, 11),
        )
        self.assertEqual(
            omaha_best_value(("As", "Kd", "3c", "4c"),
                             ["Ah", "7c", "4d", "2s", "9h"])[0],
            2,
        )
        with self.assertRaisesRegex(SolverProfileError, "four hole cards"):
            omaha_best_value(("As", "Kd", "Qh"), ["2c", "3d", "4h", "5s", "6c"])

    def test_export_rows_computes_reach_action_probabilities_and_exact_evs(self) -> None:
        manifest = tiny_manifest()
        spec = tiny_spec()
        profile = tiny_profile_document()
        ranges = [
            parse_weighted_range(spec["range0"], "range0"),
            parse_weighted_range(spec["range1"], "range1"),
        ]
        reach = _forward_reach(manifest, profile, ranges)
        exported = export_decision_rows(
            manifest=manifest,
            spec=spec,
            profile_document=profile,
            board_cards=["2s", "3d", "4h", "5c", "9c"],
            ranges=ranges,
            node_id=0,
            reach=reach,
        )
        self.assertEqual(exported["joint_mass"], 6.0)
        self.assertAlmostEqual(exported["joint_reach_mass_ratio"], 1.0)
        self.assertEqual(len(exported["rows"]), 1)
        row = exported["rows"][0]
        self.assertEqual(row["hand"], "AcAdJcTd")
        self.assertEqual(row["hand_mask"],
                         parse_weighted_range("AcAdJcTd:1", "r")[0]["mask"])
        self.assertAlmostEqual(row["reach_weight"], 1.0)
        self.assertEqual(row["action_probabilities"], [0.25, 0.75])
        self.assertEqual(row["conditional_action_ev"], [10.0, 5.0])
        self.assertEqual(exported["policy_value_by_player"]["0"], -1.25)
        self.assertEqual(exported["policy_value_by_player"]["1"], 6.25)
        # A mutation that drops the action probabilities and averages Q values
        # uniformly must disagree with the independently hand-computed root.
        correct_row_ev = sum(p * q for p, q in zip(
            row["action_probabilities"], row["conditional_action_ev"], strict=True
        ))
        unweighted_mutant_ev = sum(row["conditional_action_ev"]) / len(
            row["conditional_action_ev"]
        )
        self.assertAlmostEqual(correct_row_ev, 6.25)
        self.assertAlmostEqual(unweighted_mutant_ev, 7.5)
        self.assertNotAlmostEqual(correct_row_ev, unweighted_mutant_ev)

    def test_root_policy_ev_equals_independent_weighted_action_row_oracle(self) -> None:
        # The root oracle enumerates each legal hero/opponent pair and action
        # directly from the exported per-action EVs. It deliberately tests
        # both seat orientations with unequal range cardinalities and weights.
        board = ["2s", "3d", "4h", "5c", "9c"]
        hands = [
            ["AsAhKdQd:2,7c7d7h7s:0.5", "AcAdJcTd:1.75"],
            ["AsAhKdQd:2", "AcAdJcTd:1.75,7c7d7h7s:0.25"],
        ]
        for acting_seat in (0, 1):
            with self.subTest(acting_seat=acting_seat):
                manifest = tiny_manifest()
                manifest["nodes"][0]["player"] = acting_seat
                spec = tiny_spec()
                spec["range0"], spec["range1"] = hands[acting_seat]
                ranges = [
                    parse_weighted_range(spec[f"range{seat}"], f"range{seat}")
                    for seat in (0, 1)
                ]
                hero_count = len(ranges[acting_seat])
                profile = tiny_profile_document()
                profile["decisions"][0]["player"] = acting_seat
                profile["decisions"][0]["probabilities"] = [
                    [0.2 + 0.1 * combo for combo in range(hero_count)],
                    [0.8 - 0.1 * combo for combo in range(hero_count)],
                ]
                reach = _forward_reach(manifest, profile, ranges)
                exported = export_decision_rows(
                    manifest=manifest,
                    spec=spec,
                    profile_document=profile,
                    board_cards=board,
                    ranges=ranges,
                    node_id=0,
                    reach=reach,
                )

                # This enumeration is independent of the exporter’s root
                # traversal: it uses the public row contract and sums each
                # hero's action EV under its action probabilities and reach.
                oracle_value = sum(
                    row["reach_weight"] * sum(
                        probability * action_ev
                        for probability, action_ev in zip(
                            row["action_probabilities"],
                            row["conditional_action_ev"],
                        )
                    )
                    for row in exported["rows"]
                )
                certified_value = exported["policy_value_by_player"][
                    str(acting_seat)
                ]
                self.assertAlmostEqual(
                    oracle_value, certified_value, delta=1e-10
                )

    def test_internal_rows_match_pair_enumeration_with_continuation_and_fold(self) -> None:
        board = ["2s", "3d", "4h", "5c", "9c"]
        cards = [
            ["AsAhKdQd", "7c7d7h7s"],
            ["AcAdJcTd", "KhKsQcQd"],
        ]
        def direct_terminal_value(node: dict, hero: int,
                                  hero_hand: dict,
                                  opponent_hand: dict) -> float:
            if node["terminal_kind"] == "fold":
                return float(node["payoff"][hero])
            hero_rank = omaha_best_value(hero_hand["cards"], board)
            opponent_rank = omaha_best_value(opponent_hand["cards"], board)
            pot = float(node["pot"] - node.get("rake", 0.0))
            invested = float(node["invested"][hero])
            if hero_rank > opponent_rank:
                return pot - invested
            if hero_rank < opponent_rank:
                return -invested
            return pot * 0.5 - invested

        blocker_mutation_kills = 0
        for seed in range(6):
            rng = random.Random(seed)
            for acting_seat in (0, 1):
                with self.subTest(seed=seed, acting_seat=acting_seat):
                    manifest = tiny_manifest()
                    root_actor = 1 - acting_seat
                    manifest["nodes"][0]["player"] = root_actor
                    manifest["nodes"][1] = {
                        "id": 1, "path": "r/check/inner", "terminal": False,
                        "player": acting_seat, "pot": 20, "to_call": 0,
                        "stacks": [80, 80], "round_contrib": [0, 0],
                        "invested": [0, 0], "min_raise": 2,
                        "actions": [
                            {"id": "fold", "kind": "fold", "child": 3},
                            {"id": "continue", "kind": "call", "child": 4},
                        ],
                    }
                    manifest["nodes"].extend([
                        {
                            "id": 3, "path": "r/check/inner/fold", "terminal": True,
                            "terminal_kind": "fold", "winner": root_actor,
                            "pot": 20, "invested": [0, 0], "rake": 0,
                            "payoff": [5.0, -5.0],
                        },
                        {
                            "id": 4, "path": "r/check/inner/continue", "terminal": True,
                            "terminal_kind": "showdown", "winner": None,
                            "pot": 20, "invested": [0, 0], "rake": 0,
                            "payoff": None,
                        },
                    ])
                    # Root check leads to the internal decision; root bet folds.
                    spec = tiny_spec()
                    spec["range0"] = ",".join(
                        f"{hand}:{rng.uniform(0.25, 2.5):.8f}"
                        for hand in cards[0]
                    )
                    spec["range1"] = ",".join(
                        f"{hand}:{rng.uniform(0.25, 2.5):.8f}"
                        for hand in cards[1]
                    )
                    ranges = [
                        parse_weighted_range(spec[f"range{seat}"], f"r{seat}")
                        for seat in (0, 1)
                    ]
                    root_count = len(ranges[root_actor])
                    inner_count = len(ranges[acting_seat])
                    root_probs = [
                        [rng.random() for _ in range(root_count)],
                        [rng.random() for _ in range(root_count)],
                    ]
                    for combo in range(root_count):
                        total = root_probs[0][combo] + root_probs[1][combo]
                        root_probs[0][combo] /= total
                        root_probs[1][combo] /= total
                    inner_probs = [
                        [rng.random() for _ in range(inner_count)],
                        [rng.random() for _ in range(inner_count)],
                    ]
                    for combo in range(inner_count):
                        total = inner_probs[0][combo] + inner_probs[1][combo]
                        inner_probs[0][combo] /= total
                        inner_probs[1][combo] /= total
                    # Preserve one exactly zero hero reach at the internal
                    # node while its opponent-compatible mass remains positive.
                    inner_probs[0][0] = 0.0
                    inner_probs[1][0] = 1.0
                    profile = tiny_profile_document()
                    profile["decisions"] = [
                        {"node": 0, "path": "r", "player": root_actor,
                         "action_ids": ["check", "bet"],
                         "probabilities": root_probs},
                        {"node": 1, "path": "r/check/inner", "player": acting_seat,
                         "action_ids": ["fold", "continue"],
                         "probabilities": inner_probs},
                    ]
                    reach = _forward_reach(manifest, profile, ranges)
                    rows = export_decision_rows(
                        manifest=manifest, spec=spec,
                        profile_document=profile, board_cards=board,
                        ranges=ranges, node_id=1, reach=reach,
                    )["rows"]

                    for row_index, row in enumerate(rows):
                        hero_hand = ranges[acting_seat][row_index]
                        compatible = [
                            (opponent_index, opponent_hand)
                            for opponent_index, opponent_hand in enumerate(
                                ranges[1 - acting_seat]
                            )
                            if hero_hand["mask"] & opponent_hand["mask"] == 0
                        ]
                        opponent_mass = sum(
                            opponent_hand["weight"] *
                            reach[1][1 - acting_seat][opponent_index]
                            for opponent_index, opponent_hand in compatible
                        )
                        oracle_actions = []
                        blocker_blind_actions = []
                        for child_id in (3, 4):
                            numerator = sum(
                                opponent_hand["weight"] *
                                reach[1][1 - acting_seat][opponent_index] *
                                direct_terminal_value(
                                    manifest["nodes"][child_id], acting_seat,
                                    hero_hand, opponent_hand,
                                )
                                for opponent_index, opponent_hand in compatible
                            )
                            oracle_actions.append(numerator / opponent_mass)
                            all_opponent_mass = sum(
                                opponent_hand["weight"] *
                                reach[1][1 - acting_seat][opponent_index]
                                for opponent_index, opponent_hand in enumerate(
                                    ranges[1 - acting_seat]
                                )
                            )
                            blocker_blind_numerator = sum(
                                opponent_hand["weight"] *
                                reach[1][1 - acting_seat][opponent_index] *
                                direct_terminal_value(
                                    manifest["nodes"][child_id], acting_seat,
                                    hero_hand, opponent_hand,
                                )
                                for opponent_index, opponent_hand in enumerate(
                                    ranges[1 - acting_seat]
                                )
                            )
                            blocker_blind_actions.append(
                                blocker_blind_numerator / all_opponent_mass
                            )
                        if (all_opponent_mass > opponent_mass and
                            max(abs(a - b) for a, b in zip(
                                oracle_actions, blocker_blind_actions, strict=True
                            )) > 1e-9):
                            blocker_mutation_kills += 1
                        for got, expected in zip(
                                row["conditional_action_ev"], oracle_actions):
                            self.assertAlmostEqual(got, expected, delta=1e-10)

                        # Mutation sensitivity: these deliberately incorrect
                        # calculations must not collapse to the same oracle
                        # result on this asymmetric, blocker-bearing fixture.
                        # This checks the fixture/oracle can expose each class
                        # of defect; it is not a claim that a source mutator ran.
                        all_mass = sum(
                            opponent_hand["weight"] *
                            reach[1][1 - acting_seat][opponent_index]
                            for opponent_index, opponent_hand in enumerate(
                                ranges[1 - acting_seat]
                            )
                        )
                        if opponent_mass < all_mass - 1e-12:
                            wrong_denominator = [
                                value * opponent_mass / all_mass
                                for value in oracle_actions
                            ]
                            self.assertGreater(
                                max(abs(a - b) for a, b in
                                    zip(oracle_actions, wrong_denominator)),
                                1e-9,
                                "fixture must kill wrong opponent-conditioning normalization",
                            )
                        self.assertGreater(
                            max(abs(a - b) for a, b in
                                zip(oracle_actions, reversed(oracle_actions))),
                            1e-9,
                            "fixture must kill action-index permutation mutation",
                        )
                        self.assertGreater(
                            max(abs(value) for value in oracle_actions),
                            1e-9,
                            "fixture must kill payoff-perspective sign mutation",
                        )
        self.assertGreater(
            blocker_mutation_kills, 0,
            "at least one overlapping combo must kill ignored-blocker conditioning",
        )

    def test_context_and_rows_csv_have_exact_versioned_layout(self) -> None:
        context = build_context_record(
            profile_index=0,
            manifest=tiny_manifest(),
            spec=tiny_spec(),
            profile_document=tiny_profile_document(),
            node=tiny_manifest()["nodes"][0],
        )
        self.assertEqual(set(context), set(CONTEXT_COLUMNS.split(",")))
        for name in ("decision_context_hash", "canonical_game_hash",
                     "game_tree_hash", "frozen_policy_hash",
                     "ordered_history_hash", "seat_state_hash",
                     "pot_commitments_stacks_hash", "rules_hash",
                     "payoff_hash", "rake_hash", "antes_hash",
                     "legal_actions_hash", "range_provenance_hash",
                     "chance_provenance_hash"):
            self.assertRegex(context[name], r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(context["legal_action_count"], "2")
        self.assertEqual(context["board_mask"], "0x0000008010004088")
        text = context_csv_text(context)
        lines = text.splitlines()
        self.assertEqual(lines[0], "schema,pe-strategy-context/v1")
        self.assertEqual(lines[1], CONTEXT_COLUMNS)
        self.assertEqual(len(lines), 3)
        self.assertEqual(len(lines[2].split(",")), 23)
        malformed = dict(context)
        del malformed["rules_hash"]
        with self.assertRaisesRegex(SolverProfileError, "context record keys"):
            context_csv_text(malformed)

        rows_text = rows_csv_text([{
            "hand_mask": 1,
            "reach_weight": 0.5,
            "action_probabilities": [0.25, 0.75],
            "conditional_action_ev": [1.0, -2.0],
        }])
        self.assertEqual(
            rows_text,
            "schema,pe-strategy-rule-rows/v1\n"
            "hand_mask,reach_weight,action_probabilities,conditional_action_ev\n"
            "0x0000000000000001,0.5,0.25|0.75,1|-2\n",
        )
        missing_ev = rows_csv_text([{
            "hand_mask": 1,
            "reach_weight": 0.5,
            "action_probabilities": [1.0, 0.0],
            "conditional_action_ev": [None, None],
        }])
        self.assertTrue(missing_ev.splitlines()[-1].endswith(",1|0,"))
        with self.assertRaisesRegex(SolverProfileError, "complete or empty"):
            rows_csv_text([{
                "hand_mask": 1,
                "reach_weight": 0.5,
                "action_probabilities": [1.0, 0.0],
                "conditional_action_ev": [None, 1.0],
            }])

    def test_second_fixture_declares_distinct_family_and_boards(self) -> None:
        from solver_profiles import validate_fixture

        first = validate_fixture(json.loads(FIXTURE.read_text(encoding="utf-8")))
        second = validate_fixture(json.loads(FIXTURE_V2.read_text(encoding="utf-8")))
        self.assertEqual(second["tree_family"], "plo4-river-mixed-sizes-v1")
        self.assertNotEqual(second["tree_family"], first["tree_family"])
        first_boards = {profile["board"] for profile in first["profiles"]}
        second_boards = {profile["board"] for profile in second["profiles"]}
        self.assertEqual(second_boards,
                         {"Qd7h5c3sJd", "Tc6s6h4d2c", "Jh8d4s3cKd"})
        self.assertTrue(first_boards.isdisjoint(second_boards))
        self.assertEqual(len(second["profiles"]), 3)
        for profile in second["profiles"]:
            self.assertEqual(profile["bet_fractions"], [0.25, 0.75])
            self.assertEqual(profile["raise_fractions"], [0.5])
            parse_weighted_range(profile["range0"], "v2.range0")
            parse_weighted_range(profile["range1"], "v2.range1")

    def test_third_fixture_declares_independent_target_profiles(self) -> None:
        from solver_profiles import validate_fixture

        first = validate_fixture(json.loads(FIXTURE.read_text(encoding="utf-8")))
        second = validate_fixture(json.loads(FIXTURE_V2.read_text(encoding="utf-8")))
        third = validate_fixture(json.loads(FIXTURE_V3.read_text(encoding="utf-8")))
        self.assertEqual(third["tree_family"],
                         "plo4-river-two-raise-sizes-v1")
        self.assertNotEqual(third["tree_family"], first["tree_family"])
        self.assertNotEqual(third["tree_family"], second["tree_family"])
        previous_boards = {
            profile["board"]
            for fixture in (first, second)
            for profile in fixture["profiles"]
        }
        previous_ranges = {
            (profile["range0"], profile["range1"])
            for fixture in (first, second)
            for profile in fixture["profiles"]
        }
        third_boards = {profile["board"] for profile in third["profiles"]}
        self.assertEqual(third_boards, {"Ah9d7s5c2h", "KdKsTd8h3d"})
        self.assertTrue(previous_boards.isdisjoint(third_boards))
        self.assertEqual(len(third["profiles"]), 2)
        for profile in third["profiles"]:
            self.assertEqual(profile["bet_fractions"], [0.5, 1.0])
            self.assertEqual(profile["raise_fractions"], [0.5, 1.0])
            self.assertNotIn((profile["range0"], profile["range1"]),
                             previous_ranges)
            parse_weighted_range(profile["range0"], "v3.range0")
            parse_weighted_range(profile["range1"], "v3.range1")

    def test_fourth_fixture_covers_categories_5_and_7(self) -> None:
        from solver_profile_rows import _board_cards_from_text
        from solver_profiles import validate_fixture

        fourth = validate_fixture(json.loads(FIXTURE_V4.read_text(encoding="utf-8")))
        self.assertEqual(fourth["tree_family"],
                         "plo4-river-two-raise-sizes-v1")
        self.assertEqual(len(fourth["profiles"]), 2)
        self.assertEqual({profile["profile_id"] for profile in fourth["profiles"]},
                         {"plo4-solver-flush-quads-0",
                          "plo4-solver-flush-quads-1"})
        self.assertEqual({profile["board"] for profile in fourth["profiles"]},
                         {"9h7h4h9s2c", "8h6h3h8s4c"})
        for profile in fourth["profiles"]:
            cards = _board_cards_from_text(profile["board"])
            for range_name in ("range0", "range1"):
                categories = {
                    omaha_best_value(tuple(combo["cards"]), cards)[0]
                    for combo in parse_weighted_range(
                        profile[range_name],
                        f"{profile['profile_id']}.{range_name}",
                    )
                }
                self.assertTrue({2, 5, 7} <= categories)

    def test_summary_counts_exports_fits_and_exact_policy_values(self) -> None:
        node = {
            "row_count": 4,
            "decision_context_hash": "sha256:" + "1" * 64,
            "fit": {"kind": "scorecard", "complete": True, "model": {"x": 1}},
        }
        rule_node = {
            "row_count": 4,
            "decision_context_hash": "sha256:" + "2" * 64,
            "fit": {"kind": "rules_mixed_distribution", "complete": True,
                    "qualifying_rules": 3},
        }
        incomplete = {
            "row_count": 4,
            "decision_context_hash": "sha256:" + "3" * 64,
            "fit": {"kind": "scorecard", "complete": False, "model": None},
        }
        profiles = [{
            "nodes": [node, rule_node, incomplete],
            "policy_value_recompute": {
                "certified_chips": [1.0, 2.0],
                "max_abs_difference_chips": 1e-12,
            },
        }]
        summary = summarize_solver_profile_rows(profiles)
        self.assertEqual(summary["profile_count"], 1)
        self.assertEqual(summary["exported_decision_nodes"], 3)
        self.assertEqual(summary["exported_row_count"], 12)
        self.assertEqual(summary["scorecard_fit_count"], 2)
        self.assertEqual(summary["scorecard_complete_count"], 1)
        self.assertEqual(summary["scorecard_model_count"], 1)
        self.assertEqual(summary["rule_fit_count"], 1)
        self.assertEqual(summary["rule_complete_count"], 1)
        self.assertEqual(summary["rule_qualifying_rule_count"], 3)
        self.assertEqual(summary["distinct_decision_context_hashes"], 3)
        self.assertTrue(summary["all_policy_values_exact"])
        with self.assertRaisesRegex(SolverProfileError, "at least one profile"):
            summarize_solver_profile_rows([])


@unittest.skipUnless(
    LANE_A and CERTIFY and STRATEGY_RULES and
    Path(LANE_A).is_file() and Path(CERTIFY).is_file() and
    Path(STRATEGY_RULES).is_file(),
    "pe-plo4-lane-a, pe-plo4-certify and pe-strategy-rules paths are not configured",
)
class SolverProfileRowIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.report = evaluate_solver_profile_rows(
            cls.fixture, Path(LANE_A), Path(CERTIFY), Path(STRATEGY_RULES)
        )

    def test_all_decision_nodes_export_exact_rows_matching_certified_values(self) -> None:
        report = self.report
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(report["tree_family"], "plo4-river-multi-size-raise-v1")
        self.assertTrue(report["distinct_from_legacy_tree_family"])
        self.assertEqual(len(report["profiles"]), 2)
        board_sequence = {"Ks9d4c2hTs", "AhQd8s6c4h"}
        self.assertEqual({entry["board"] for entry in report["profiles"]},
                         board_sequence)
        for entry in report["profiles"]:
            self.assertEqual(entry["tree"]["decisions"], 12)
            self.assertEqual(entry["export_summary"]["decision_nodes"], 12)
            self.assertEqual(entry["export_summary"]["total_rows"], 48)
            self.assertEqual(entry["export_summary"]["scorecard_nodes"], 4)
            self.assertEqual(entry["export_summary"]["rule_nodes"], 8)
            self.assertEqual(
                entry["export_summary"]["distinct_decision_context_hashes"], 12
            )
            check = entry["policy_value_recompute"]
            self.assertEqual(check["certified_chips"],
                             entry["source_profile"]["policy_value_chips"])
            self.assertTrue(report["summary"]["all_policy_values_exact"])
            for player in range(2):
                self.assertAlmostEqual(
                    check["recomputed_chips"][player],
                    check["certified_chips"][player],
                    delta=1e-8 * (1.0 + abs(check["certified_chips"][player])),
                )
            action_counts = Counter(node["action_count"] for node in entry["nodes"])
            self.assertEqual(action_counts, Counter({3: 8, 2: 4}))
            for node in entry["nodes"]:
                self.assertEqual(node["row_count"], 4)
                self.assertRegex(node["decision_context_hash"],
                                 r"^sha256:[0-9a-f]{64}$")
                self.assertRegex(node["context_csv_sha256"],
                                 r"^sha256:[0-9a-f]{64}$")
                self.assertRegex(node["rows_csv_sha256"],
                                 r"^sha256:[0-9a-f]{64}$")
                self.assertEqual(node["conditional_ev_provenance"],
                                 node["rows_csv_sha256"])
                self.assertEqual(len({row["hand_mask"] for row in node["rows"]}), 4)
                for row in node["rows"]:
                    self.assertGreaterEqual(row["reach_weight"], 0.0)
                    self.assertEqual(len(row["action_probabilities"]),
                                     node["action_count"])
                    self.assertAlmostEqual(sum(row["action_probabilities"]), 1.0,
                                           places=9)
                    self.assertEqual(len(row["conditional_action_ev"]),
                                     node["action_count"])
                    self.assertRegex(row["made_predicate_key"],
                                     r"^0x000100000000000[0-9a-f]$")
                fit = node["fit"]
                self.assertIsNotNone(fit)
                self.assertTrue(fit["complete"])
                self.assertEqual(fit["training_rows_sha256"],
                                 node["rows_csv_sha256"])
                if node["action_count"] == 2:
                    self.assertEqual(fit["kind"], "scorecard")
                    self.assertEqual(fit["status"], "complete")
                    self.assertIsNotNone(fit["model"])
                    self.assertEqual(fit["metrics"]["ev_coverage"], 1)
                    self.assertEqual(fit["metrics"]["rows_with_ev"], 4)
                    self.assertEqual(fit["conditional_ev_provenance"],
                                     node["rows_csv_sha256"])
                else:
                    self.assertEqual(fit["kind"], "rules_mixed_distribution")
                    self.assertEqual(fit["status"], "complete")
                    self.assertEqual(fit["application"]["status"], "complete")
                    self.assertEqual(fit["application"]["rows_total"], 4)
                    self.assertEqual(fit["application"]["rows_covered"], 4)
                    self.assertGreaterEqual(fit["qualifying_rules"], 1)
        root = next(node for node in report["profiles"][0]["nodes"]
                    if node["node"] == 0)
        self.assertAlmostEqual(root["reach_weight_sum"], 1.0, places=9)
        summary = report["summary"]
        self.assertEqual(summary["profile_count"], 2)
        self.assertEqual(summary["exported_decision_nodes"], 24)
        self.assertEqual(summary["exported_row_count"], 96)
        self.assertEqual(summary["scorecard_fit_count"], 8)
        self.assertEqual(summary["scorecard_complete_count"], 8)
        self.assertEqual(summary["scorecard_model_count"], 8)
        self.assertEqual(summary["rule_fit_count"], 16)
        self.assertEqual(summary["rule_complete_count"], 16)
        self.assertEqual(summary["distinct_decision_context_hashes"], 24)
        self.assertGreaterEqual(summary["rule_qualifying_rule_count"], 16)
        self.assertLessEqual(
            summary["max_policy_value_recompute_abs_diff_chips"], 1e-9
        )

    def test_export_is_deterministic_and_cli_matches_direct_report(self) -> None:
        second = evaluate_solver_profile_rows(
            self.fixture, Path(LANE_A), Path(CERTIFY), Path(STRATEGY_RULES)
        )
        self.assertEqual(second, self.report)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "solver-profile-rows.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([
                    str(FIXTURE),
                    "--lane-a", LANE_A,
                    "--certify", CERTIFY,
                    "--strategy-rules", STRATEGY_RULES,
                    "--output", str(output),
                ])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")),
                             self.report)
            self.assertEqual(json.loads(stdout.getvalue()), self.report)


@unittest.skipUnless(
    LANE_A and CERTIFY and STRATEGY_RULES and
    Path(LANE_A).is_file() and Path(CERTIFY).is_file() and
    Path(STRATEGY_RULES).is_file(),
    "pe-plo4-lane-a, pe-plo4-certify and pe-strategy-rules paths are not configured",
)
class SolverProfileRowSecondFamilyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE_V2.read_text(encoding="utf-8"))
        cls.report = evaluate_solver_profile_rows(
            cls.fixture, Path(LANE_A), Path(CERTIFY), Path(STRATEGY_RULES)
        )

    def test_second_family_and_boards_export_and_fit_completely(self) -> None:
        report = self.report
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(report["tree_family"], "plo4-river-mixed-sizes-v1")
        self.assertNotEqual(report["tree_family"],
                            "plo4-river-multi-size-raise-v1")
        self.assertTrue(report["distinct_from_legacy_tree_family"])
        self.assertEqual(len(report["profiles"]), 3)
        self.assertEqual({entry["board"] for entry in report["profiles"]},
                         {"Qd7h5c3sJd", "Tc6s6h4d2c", "Jh8d4s3cKd"})
        for entry in report["profiles"]:
            tree = entry["tree"]
            self.assertEqual(tree["family"], report["tree_family"])
            self.assertTrue(tree["pot_limit"])
            self.assertEqual(tree["nodes"], 45)
            self.assertEqual(tree["decisions"], 16)
            self.assertEqual(tree["terminals"], 29)
            self.assertEqual(tree["max_actions"], 3)
            self.assertEqual(tree["bet_fractions"], [0.25, 0.75])
            self.assertEqual(tree["raise_fractions"], [0.5])
            self.assertEqual(entry["export_summary"]["decision_nodes"], 16)
            self.assertEqual(entry["export_summary"]["total_rows"], 64)
            self.assertEqual(entry["export_summary"]["scorecard_nodes"], 4)
            self.assertEqual(entry["export_summary"]["rule_nodes"], 12)
            self.assertEqual(
                entry["export_summary"]["distinct_decision_context_hashes"],
                16,
            )
            check = entry["policy_value_recompute"]
            self.assertEqual(check["certified_chips"],
                             entry["source_profile"]["policy_value_chips"])
            for player in range(2):
                self.assertAlmostEqual(
                    check["recomputed_chips"][player],
                    check["certified_chips"][player],
                    delta=1e-8 * (1.0 + abs(check["certified_chips"][player])),
                )
            self.assertEqual(
                Counter(node["action_count"] for node in entry["nodes"]),
                Counter({3: 12, 2: 4}),
            )
            for node in entry["nodes"]:
                self.assertEqual(node["row_count"], 4)
                self.assertEqual(len({row["hand_mask"] for row in node["rows"]}), 4)
                for row in node["rows"]:
                    self.assertGreaterEqual(row["reach_weight"], 0.0)
                    self.assertEqual(len(row["action_probabilities"]),
                                     node["action_count"])
                    self.assertAlmostEqual(sum(row["action_probabilities"]), 1.0,
                                           places=9)
                    self.assertEqual(len(row["conditional_action_ev"]),
                                     node["action_count"])
                fit = node["fit"]
                self.assertIsNotNone(fit)
                self.assertTrue(fit["complete"])
                self.assertEqual(fit["training_rows_sha256"],
                                 node["rows_csv_sha256"])
                if node["action_count"] == 2:
                    self.assertEqual(fit["kind"], "scorecard")
                    self.assertEqual(fit["status"], "complete")
                    self.assertIsNotNone(fit["model"])
                    self.assertEqual(fit["metrics"]["ev_coverage"], 1)
                    self.assertEqual(fit["metrics"]["rows_with_ev"], 4)
                else:
                    self.assertEqual(fit["kind"], "rules_mixed_distribution")
                    self.assertEqual(fit["status"], "complete")
                    self.assertEqual(fit["application"]["rows_covered"], 4)
                    self.assertEqual(fit["application"]["rows_total"], 4)
                    self.assertGreaterEqual(fit["qualifying_rules"], 2)
            root = next(node for node in entry["nodes"] if node["node"] == 0)
            self.assertAlmostEqual(root["reach_weight_sum"], 1.0, places=9)
        summary = report["summary"]
        self.assertEqual(summary["profile_count"], 3)
        self.assertEqual(summary["exported_decision_nodes"], 48)
        self.assertEqual(summary["exported_row_count"], 192)
        self.assertEqual(summary["scorecard_fit_count"], 12)
        self.assertEqual(summary["scorecard_complete_count"], 12)
        self.assertEqual(summary["scorecard_model_count"], 12)
        self.assertEqual(summary["rule_fit_count"], 36)
        self.assertEqual(summary["rule_complete_count"], 36)
        self.assertEqual(summary["rule_qualifying_rule_count"], 84)
        self.assertEqual(summary["distinct_decision_context_hashes"], 48)
        self.assertTrue(summary["all_policy_values_exact"])
        self.assertLessEqual(
            summary["max_policy_value_recompute_abs_diff_chips"], 1e-9
        )

    def test_second_fixture_cli_is_deterministic(self) -> None:
        second = evaluate_solver_profile_rows(
            self.fixture, Path(LANE_A), Path(CERTIFY), Path(STRATEGY_RULES)
        )
        self.assertEqual(second, self.report)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "solver-profile-rows-v2.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([
                    str(FIXTURE_V2),
                    "--lane-a", LANE_A,
                    "--certify", CERTIFY,
                    "--strategy-rules", STRATEGY_RULES,
                    "--output", str(output),
                ])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")),
                             self.report)
            self.assertEqual(json.loads(stdout.getvalue()), self.report)


@unittest.skipUnless(
    LANE_A and CERTIFY and STRATEGY_RULES and
    Path(LANE_A).is_file() and Path(CERTIFY).is_file() and
    Path(STRATEGY_RULES).is_file(),
    "pe-plo4-lane-a, pe-plo4-certify and pe-strategy-rules paths are not configured",
)
class SolverProfileRowThirdFamilyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE_V3.read_text(encoding="utf-8"))
        cls.report = evaluate_solver_profile_rows(
            cls.fixture, Path(LANE_A), Path(CERTIFY), Path(STRATEGY_RULES)
        )

    def test_third_family_targets_export_and_fit_completely(self) -> None:
        report = self.report
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(report["tree_family"],
                         "plo4-river-two-raise-sizes-v1")
        self.assertTrue(report["distinct_from_legacy_tree_family"])
        self.assertEqual(len(report["profiles"]), 2)
        self.assertEqual({entry["board"] for entry in report["profiles"]},
                         {"Ah9d7s5c2h", "KdKsTd8h3d"})
        for entry in report["profiles"]:
            tree = entry["tree"]
            self.assertEqual(tree["family"], report["tree_family"])
            self.assertTrue(tree["pot_limit"])
            self.assertEqual(tree["nodes"], 57)
            self.assertEqual(tree["decisions"], 20)
            self.assertEqual(tree["terminals"], 37)
            self.assertEqual(tree["max_actions"], 4)
            self.assertEqual(tree["bet_fractions"], [0.5, 1.0])
            self.assertEqual(tree["raise_fractions"], [0.5, 1.0])
            self.assertEqual(entry["export_summary"]["decision_nodes"], 20)
            self.assertEqual(entry["export_summary"]["total_rows"], 80)
            self.assertEqual(entry["export_summary"]["scorecard_nodes"], 8)
            self.assertEqual(entry["export_summary"]["rule_nodes"], 12)
            self.assertEqual(
                entry["export_summary"]["distinct_decision_context_hashes"],
                20,
            )
            check = entry["policy_value_recompute"]
            self.assertEqual(check["certified_chips"],
                             entry["source_profile"]["policy_value_chips"])
            self.assertTrue(report["summary"]["all_policy_values_exact"])
            self.assertEqual(
                Counter(node["action_count"] for node in entry["nodes"]),
                Counter({3: 8, 2: 8, 4: 4}),
            )
            for node in entry["nodes"]:
                self.assertEqual(node["row_count"], 4)
                self.assertEqual(len({row["hand_mask"] for row in node["rows"]}), 4)
                for row in node["rows"]:
                    self.assertGreaterEqual(row["reach_weight"], 0.0)
                    self.assertEqual(len(row["action_probabilities"]),
                                     node["action_count"])
                    self.assertEqual(len(row["conditional_action_ev"]),
                                     node["action_count"])
                fit = node["fit"]
                self.assertIsNotNone(fit)
                self.assertTrue(fit["complete"])
                self.assertEqual(fit["training_rows_sha256"],
                                 node["rows_csv_sha256"])
                if node["action_count"] == 2:
                    self.assertEqual(fit["kind"], "scorecard")
                    self.assertEqual(fit["status"], "complete")
                    self.assertIsNotNone(fit["model"])
                    self.assertEqual(fit["metrics"]["ev_coverage"], 1)
                else:
                    self.assertEqual(fit["kind"], "rules_mixed_distribution")
                    self.assertEqual(fit["status"], "complete")
                    self.assertEqual(fit["application"]["rows_covered"], 4)
                    self.assertGreaterEqual(fit["qualifying_rules"], 2)
            root = next(node for node in entry["nodes"] if node["node"] == 0)
            self.assertAlmostEqual(root["reach_weight_sum"], 1.0, places=9)
        summary = report["summary"]
        self.assertEqual(summary["profile_count"], 2)
        self.assertEqual(summary["exported_decision_nodes"], 40)
        self.assertEqual(summary["exported_row_count"], 160)
        self.assertEqual(summary["scorecard_fit_count"], 16)
        self.assertEqual(summary["rule_fit_count"], 24)
        self.assertEqual(summary["rule_qualifying_rule_count"], 60)
        self.assertEqual(summary["distinct_decision_context_hashes"], 40)
        self.assertTrue(summary["all_policy_values_exact"])
        self.assertLessEqual(
            summary["max_policy_value_recompute_abs_diff_chips"], 1e-9
        )

    def test_third_fixture_cli_is_deterministic(self) -> None:
        second = evaluate_solver_profile_rows(
            self.fixture, Path(LANE_A), Path(CERTIFY), Path(STRATEGY_RULES)
        )
        self.assertEqual(second, self.report)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "solver-profile-rows-v3.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([
                    str(FIXTURE_V3),
                    "--lane-a", LANE_A,
                    "--certify", CERTIFY,
                    "--strategy-rules", STRATEGY_RULES,
                    "--output", str(output),
                ])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")),
                             self.report)
            self.assertEqual(json.loads(stdout.getvalue()), self.report)


@unittest.skipUnless(
    LANE_A and CERTIFY and STRATEGY_RULES and
    Path(LANE_A).is_file() and Path(CERTIFY).is_file() and
    Path(STRATEGY_RULES).is_file(),
    "pe-plo4-lane-a, pe-plo4-certify and pe-strategy-rules paths are not configured",
)
class SolverProfileRowFourthFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE_V4.read_text(encoding="utf-8"))
        cls.report = evaluate_solver_profile_rows(
            cls.fixture, Path(LANE_A), Path(CERTIFY), Path(STRATEGY_RULES)
        )

    def test_v4_source_fixture_exports_and_fits_completely(self) -> None:
        report = self.report
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(report["tree_family"],
                         "plo4-river-two-raise-sizes-v1")
        self.assertEqual({entry["board"] for entry in report["profiles"]},
                         {"9h7h4h9s2c", "8h6h3h8s4c"})
        expected_nash = {
            "plo4-solver-flush-quads-0": 6.318258853713996,
            "plo4-solver-flush-quads-1": 4.939045172792341,
        }
        for entry in report["profiles"]:
            tree = entry["tree"]
            self.assertEqual(tree["nodes"], 57)
            self.assertEqual(tree["decisions"], 20)
            self.assertEqual(tree["terminals"], 37)
            self.assertEqual(tree["max_actions"], 4)
            self.assertEqual(entry["export_summary"]["decision_nodes"], 20)
            self.assertEqual(entry["export_summary"]["total_rows"], 80)
            self.assertEqual(entry["export_summary"]["scorecard_nodes"], 8)
            self.assertEqual(entry["export_summary"]["rule_nodes"], 12)
            self.assertEqual(
                Counter(node["action_count"] for node in entry["nodes"]),
                Counter({3: 8, 2: 8, 4: 4}),
            )
            self.assertAlmostEqual(
                entry["source_profile"]["certificate"]["nashconv_chips"],
                expected_nash[entry["profile_id"]], places=9,
            )
            for node in entry["nodes"]:
                categories = {row["made_category"] for row in node["rows"]}
                self.assertTrue({5, 7} <= categories)
                self.assertEqual(node["row_count"], 4)
                self.assertIsNotNone(node["fit"])
                self.assertTrue(node["fit"]["complete"])
        summary = report["summary"]
        self.assertEqual(summary["profile_count"], 2)
        self.assertEqual(summary["exported_decision_nodes"], 40)
        self.assertEqual(summary["exported_row_count"], 160)
        self.assertEqual(summary["scorecard_fit_count"], 16)
        self.assertEqual(summary["rule_fit_count"], 24)
        self.assertEqual(summary["rule_qualifying_rule_count"], 84)
        self.assertEqual(summary["distinct_decision_context_hashes"], 40)
        self.assertTrue(summary["all_policy_values_exact"])
        self.assertLessEqual(
            summary["max_policy_value_recompute_abs_diff_chips"], 1e-9
        )


if __name__ == "__main__":
    unittest.main()
