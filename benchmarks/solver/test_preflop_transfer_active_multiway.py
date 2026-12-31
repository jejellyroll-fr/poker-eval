"""Structural checks for the active multiway #459 campaign path."""

from __future__ import annotations

import itertools
import unittest

from preflop_transfer_active_multiway import (
    decision_node_for_history,
    exact_range_conditioned_reach,
    hand_card_mask,
    range_profile_provenance,
    range_weighted_transfer_summary,
    summarize_seed_campaigns,
)


def node(node_id: str, player: int, branches: list[tuple[str, str]],
         *, pot: float = 1.5, active: list[int] | None = None) -> dict:
    return {
        "id": node_id,
        "type": "player",
        "player": player,
        "snapshot": {
            "pot": pot,
            "to_call": 1.0,
            "active": active or [1, 1, 1, 1, 1, 1],
        },
        "actions": [{"type": action, "next": child} for action, child in branches],
    }


def reference_range_reach(range_profiles: list[dict], history_actions: list[dict],
                          button_seat: int = 5) -> dict:
    """Tiny exact oracle using card sets and direct joint enumeration.

    This intentionally does not share the production bit-mask or reach
    helpers. It is an independent reference for small frozen range fixtures.
    """
    def cards(hand: str) -> frozenset[str]:
        return frozenset(hand[index:index + 2].lower()
                         for index in range(0, len(hand), 2))

    profiles = {row["player"]: row["combos"] for row in range_profiles}
    ranges = [profiles[seat] for seat in range(6)]
    root_mass = 0.0
    history_mass = 0.0
    reached_by_button_hand = {row["hand"]: 0.0 for row in ranges[button_seat]}
    legal_assignments = 0
    for assignment in itertools.product(*ranges):
        dealt_cards = [cards(combo["hand"]) for combo in assignment]
        if any(dealt_cards[left] & dealt_cards[right]
               for left in range(6) for right in range(left + 1, 6)):
            continue
        legal_assignments += 1
        range_weight = 1.0
        for combo in assignment:
            range_weight *= combo["weight"]
        root_mass += range_weight
        action_likelihood = 1.0
        for action in history_actions:
            actor_hand = assignment[action["actor"]]["hand"]
            action_likelihood *= action["probability_by_hand"][actor_hand]
        reached_mass = range_weight * action_likelihood
        history_mass += reached_mass
        button_hand = assignment[button_seat]["hand"]
        reached_by_button_hand[button_hand] += reached_mass
    return {
        "legal_joint_assignments": legal_assignments,
        "range_joint_mass": root_mass,
        "history_joint_mass": history_mass,
        "history_reach_probability": history_mass / root_mass,
        "combo_reaches": {
            hand: {
                "history_conditioned_weight": mass / history_mass,
                "root_joint_reach_weight": mass / root_mass,
            }
            for hand, mass in reached_by_button_hand.items()
        },
    }


class ActiveMultiwayTreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tree = {
            "root": "n0",
            "nodes": [
                node("n0", 2, [("fold", "n1"), ("call", "n2")]),
                node("n1", 3, [("fold", "n3"), ("call", "n4")]),
                node("n2", 3, [("fold", "n5"), ("call", "n6")]),
                node("n3", 4, [("fold", "n7"), ("call", "n8")]),
                node("n4", 4, [("fold", "n9"), ("call", "n10")]),
                node("n5", 4, [("fold", "n11"), ("call", "n12")]),
                node("n6", 4, [("fold", "n13"), ("call", "n14")]),
                node("n7", 5, [("fold", "end"), ("call", "end")],
                     pot=1.5, active=[1, 1, 0, 0, 0, 1]),
                node("n8", 5, [("fold", "end"), ("call", "end")],
                     pot=2.5, active=[1, 1, 0, 0, 1, 1]),
                node("n9", 5, [("fold", "end"), ("call", "end")],
                     pot=2.5, active=[1, 1, 0, 0, 1, 1]),
                node("n10", 5, [("fold", "end"), ("call", "end")],
                     pot=3.5, active=[1, 1, 0, 1, 1, 1]),
                node("n11", 5, [("fold", "end"), ("call", "end")],
                     pot=2.5, active=[1, 1, 0, 0, 0, 1]),
                node("n12", 5, [("fold", "end"), ("call", "end")],
                     pot=3.5, active=[1, 1, 1, 0, 1, 1]),
                node("n13", 5, [("fold", "end"), ("call", "end")],
                     pot=3.5, active=[1, 1, 0, 1, 0, 1]),
                node("n14", 5, [("fold", "end"), ("call", "end")],
                     pot=4.5, active=[1, 1, 1, 1, 0, 1]),
            ],
        }

    def test_single_limper_is_active_at_btn_decision(self) -> None:
        index, state = decision_node_for_history(
            self.tree,
            [{"seat": 2, "action": "fold"},
             {"seat": 3, "action": "fold"},
             {"seat": 4, "action": "limp"}],
            button_seat=5, expected_pot=2.5, expected_to_call=1.0,
        )
        self.assertEqual(index, 8)
        self.assertEqual(state["active_seats"], [0, 1, 4, 5])

    def test_two_limpers_are_active_at_btn_decision(self) -> None:
        index, state = decision_node_for_history(
            self.tree,
            [{"seat": 2, "action": "fold"},
             {"seat": 3, "action": "limp"},
             {"seat": 4, "action": "limp"}],
            button_seat=5, expected_pot=3.5, expected_to_call=1.0,
        )
        self.assertEqual(index, 10)
        self.assertEqual(state["active_seats"], [0, 1, 3, 4, 5])

    def test_rejects_dead_money_style_target_state(self) -> None:
        self.tree["nodes"][8]["snapshot"]["active"] = [1, 1, 0, 0, 0, 1]
        with self.assertRaisesRegex(RuntimeError, "retain at least three"):
            decision_node_for_history(
                self.tree,
                [{"seat": 2, "action": "fold"},
                 {"seat": 3, "action": "fold"},
                 {"seat": 4, "action": "limp"}],
                button_seat=5, expected_pot=2.5, expected_to_call=1.0,
            )

    def test_rejects_history_that_does_not_match_tree_actor_order(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "expects seat"):
            decision_node_for_history(
                self.tree,
                [{"seat": 3, "action": "fold"}],
                button_seat=5, expected_pot=1.5, expected_to_call=1.0,
            )

    def test_range_provenance_records_each_seats_weighted_combos(self) -> None:
        tree = {
            "rangeProfiles": [
                {"player": seat, "complete": False,
                 "combos": [{"hand": f"As{rank}h", "weight": weight}]}
                for seat, (rank, weight) in enumerate(
                    [("Kc", 0.5), ("Kd", 1.0), ("Qc", 0.75),
                     ("Qd", 1.0), ("Jc", 0.25), ("Jd", 1.0)]
                )
            ]
        }

        provenance = range_profile_provenance(tree)

        self.assertEqual(len(provenance), 6)
        self.assertEqual(provenance[0]["combo_count"], 1)
        self.assertEqual(provenance[0]["total_input_weight"], 0.5)
        self.assertTrue(provenance[0]["combo_weights_sha256"].startswith("sha256:"))

    def test_range_provenance_rejects_non_finite_weights(self) -> None:
        tree = {
            "rangeProfiles": [
                {"player": seat, "complete": False,
                 "combos": [{"hand": "AsKd", "weight": float("nan") if seat == 0 else 1.0}]}
                for seat in range(6)
            ]
        }

        with self.assertRaisesRegex(RuntimeError, "invalid weight"):
            range_profile_provenance(tree)

    def test_exact_range_reach_applies_blockers_and_action_probabilities(self) -> None:
        profiles = [
            {"player": 0, "combos": [{"hand": "AsKd", "weight": 1.0}]},
            {"player": 1, "combos": [
                {"hand": "AsQc", "weight": 1.0},
                {"hand": "AhQh", "weight": 3.0},
            ]},
            {"player": 2, "combos": [{"hand": "2c3c", "weight": 1.0}]},
            {"player": 3, "combos": [{"hand": "4c5c", "weight": 1.0}]},
            {"player": 4, "combos": [{"hand": "6c7c", "weight": 1.0}]},
            {"player": 5, "combos": [
                {"hand": "8c9c", "weight": 2.0},
                {"hand": "TcJc", "weight": 1.0},
                {"hand": "QcQd", "weight": 0.0},
            ]},
        ]
        history = [
            {"actor": 2, "action": "fold", "probability_by_hand": {"2c3c": 0.5}},
            {"actor": 3, "action": "fold", "probability_by_hand": {"4c5c": 0.25}},
            {"actor": 4, "action": "call", "probability_by_hand": {"6c7c": 0.8}},
        ]

        reach = exact_range_conditioned_reach(profiles, history)

        self.assertEqual(reach["status"], "exact")
        self.assertEqual(reach["legal_joint_assignments"], 2)
        self.assertAlmostEqual(reach["range_joint_mass"], 9.0)
        self.assertAlmostEqual(reach["history_joint_mass"], 0.9)
        self.assertAlmostEqual(reach["history_reach_probability"], 0.1)
        by_hand = {row["hand"]: row for row in reach["combo_reaches"]}
        self.assertAlmostEqual(by_hand["8c9c"]["history_conditioned_weight"], 2 / 3)
        self.assertAlmostEqual(by_hand["TcJc"]["history_conditioned_weight"], 1 / 3)
        self.assertEqual(by_hand["QcQd"]["history_conditioned_weight"], 0.0)
        self.assertAlmostEqual(by_hand["8c9c"]["root_joint_reach_weight"], 0.6 / 9.0)
        self.assertEqual(hand_card_mask("AsKd"), hand_card_mask("KdAs"))

    def test_exact_range_reach_matches_independent_joint_enumeration(self) -> None:
        profiles = [
            {"player": 0, "combos": [
                {"hand": "AsKd", "weight": 1.0},
                {"hand": "AhKc", "weight": 0.5},
            ]},
            {"player": 1, "combos": [
                {"hand": "QhJc", "weight": 1.0},
                {"hand": "QsJd", "weight": 2.0},
            ]},
            {"player": 2, "combos": [
                {"hand": "Tc9d", "weight": 1.0},
                {"hand": "Th9c", "weight": 3.0},
            ]},
            {"player": 3, "combos": [
                {"hand": "8h7c", "weight": 0.75},
                {"hand": "8d7s", "weight": 1.0},
            ]},
            {"player": 4, "combos": [
                {"hand": "6d5s", "weight": 1.25},
                {"hand": "6c5h", "weight": 0.5},
            ]},
            {"player": 5, "combos": [
                {"hand": "3c2h", "weight": 2.0},
                {"hand": "3d2s", "weight": 1.0},
                {"hand": "AsQd", "weight": 0.75},
            ]},
        ]
        history = [
            {"actor": 2, "action": "fold", "probability_by_hand": {
                "Tc9d": 0.5, "Th9c": 0.25,
            }},
            {"actor": 3, "action": "fold", "probability_by_hand": {
                "8h7c": 0.75, "8d7s": 0.4,
            }},
            {"actor": 4, "action": "call", "probability_by_hand": {
                "6d5s": 0.8, "6c5h": 0.6,
            }},
        ]

        actual = exact_range_conditioned_reach(profiles, history)
        reference = reference_range_reach(profiles, history)

        self.assertEqual(actual["status"], "exact")
        self.assertEqual(actual["legal_joint_assignments"],
                         reference["legal_joint_assignments"])
        for key in ("range_joint_mass", "history_joint_mass",
                    "history_reach_probability"):
            self.assertAlmostEqual(actual[key], reference[key], places=12)
        actual_by_hand = {row["hand"]: row for row in actual["combo_reaches"]}
        self.assertEqual(set(actual_by_hand), set(reference["combo_reaches"]))
        for hand, expected in reference["combo_reaches"].items():
            for metric, value in expected.items():
                self.assertAlmostEqual(actual_by_hand[hand][metric], value,
                                       places=12)

    def test_range_reach_over_budget_is_explicit_and_never_partial(self) -> None:
        profiles = [
            {"player": seat, "combos": (
                [{"hand": "3c2h", "weight": 1.0},
                 {"hand": "3d2s", "weight": 1.0}]
                if seat == 5 else [{"hand": hand, "weight": 1.0}]
            )}
            for seat, hand in enumerate(
                ("AsKd", "QhJc", "Tc9d", "8h7c", "6d5s", "3c2h")
            )
        ]
        reach = exact_range_conditioned_reach(
            profiles, [], max_assignments=1,
        )
        self.assertEqual(reach["status"], "unsupported_budget")
        self.assertIsNone(reach["range_joint_mass"])
        self.assertEqual(reach["combo_reaches"], [])

    def test_unmaterialized_complete_range_is_not_reported_as_zero_mass(self) -> None:
        profiles = [
            {"player": seat, "complete": seat == 3,
             "combos": [] if seat == 3 else [{"hand": hand, "weight": 1.0}]}
            for seat, hand in enumerate(
                ("AsKd", "QhJc", "Tc9d", "8h7c", "6d5s", "3c2h")
            )
        ]
        reach = exact_range_conditioned_reach(profiles, [])
        self.assertEqual(reach["status"], "unsupported_unmaterialized_complete_range")
        self.assertIsNone(reach["range_joint_mass"])

    def test_range_weighted_summary_reports_local_root_weighted_regret(self) -> None:
        reach = {
            "status": "exact", "reason": None,
            "range_joint_mass": 9.0, "history_joint_mass": 0.9,
            "history_reach_probability": 0.1,
            "legal_joint_assignments": 2, "theoretical_assignments": 4,
            "max_assignments": 100,
            "combo_reaches": [
                {"hand": "8c9c", "history_conditioned_weight": 2 / 3,
                 "root_joint_reach_weight": 0.6 / 9.0},
                {"hand": "TcJc", "history_conditioned_weight": 1 / 3,
                 "root_joint_reach_weight": 0.3 / 9.0},
            ],
        }
        rows = [
            {"hand": "8c9c", "source_raise_frequency": 0.1,
             "transferred_best_action_regret_bb": 1.0},
            {"hand": "TcJc", "source_raise_frequency": 0.5,
             "transferred_best_action_regret_bb": 3.0},
        ]
        summary = range_weighted_transfer_summary(rows, reach)
        self.assertAlmostEqual(
            summary["weighted_metrics"]["source_raise_frequency"], 7 / 30,
        )
        self.assertAlmostEqual(
            summary["weighted_metrics"]["transferred_best_action_regret_bb"], 5 / 3,
        )
        self.assertAlmostEqual(summary["root_weighted_local_regret_bb"], 1 / 6)

    def test_exact_zero_history_reach_is_reported_without_division(self) -> None:
        profiles = [
            {"player": seat, "combos": [{"hand": hand, "weight": 1.0}]}
            for seat, hand in enumerate(
                ("AsKd", "QhJc", "Tc9d", "8h7c", "6d5s", "3c2h")
            )
        ]
        reach = exact_range_conditioned_reach(profiles, [
            {"actor": 2, "action": "fold", "probability_by_hand": {"Tc9d": 0.0}},
        ])
        self.assertEqual(reach["status"], "zero_reach")
        self.assertEqual(reach["history_reach_probability"], 0.0)
        self.assertTrue(all(
            row["history_conditioned_weight"] is None
            for row in reach["combo_reaches"]
        ))

    def test_positive_mass_underflow_is_not_reported_as_zero_reach(self) -> None:
        hands = ("AsKd", "QhJc", "Tc9d", "8h7c", "6d5s", "3c2h")
        profiles = [{"player": seat, "combos": [{"hand": hand, "weight": 1.0}]}
                    for seat, hand in enumerate(hands)]
        history = [{"actor": seat, "action": "fold", "probability_by_hand": {hands[seat]: 1e-200}}
                   for seat in (2, 3)]
        with self.assertRaisesRegex(RuntimeError, "history action reach underflowed"):
            exact_range_conditioned_reach(profiles, history)
        for profile in profiles:
            profile["combos"][0]["weight"] = 1e-100
        with self.assertRaisesRegex(RuntimeError, "joint range weight underflowed"):
            exact_range_conditioned_reach(profiles, [])

    def test_structural_zero_precedes_underflow_in_any_history_order(self) -> None:
        hands = ("AsKd", "QhJc", "Tc9d", "8h7c", "6d5s", "3c2h")
        profiles = [{"player": seat, "combos": [{"hand": hand, "weight": 1.0}]}
                    for seat, hand in enumerate(hands)]
        history = [{"actor": seat, "action": "fold", "probability_by_hand": {hands[seat]: prob}}
                   for seat, prob in ((0, 1e-200), (1, 1e-200), (2, 0.0))]
        for order in itertools.permutations(history):
            reach = exact_range_conditioned_reach(profiles, list(order))
            self.assertEqual(reach["status"], "zero_reach")
            self.assertEqual(reach["history_reach_probability"], 0.0)
            self.assertTrue(all(row["history_conditioned_weight"] is None
                                for row in reach["combo_reaches"]))

    def test_missing_decision_combos_prevent_range_average(self) -> None:
        reach = {
            "status": "exact", "reason": None,
            "range_joint_mass": 1.0, "history_joint_mass": 1.0,
            "history_reach_probability": 1.0,
            "legal_joint_assignments": 1, "theoretical_assignments": 1,
            "max_assignments": 1,
            "combo_reaches": [
                {"hand": "8c9c", "history_conditioned_weight": 0.5,
                 "root_joint_reach_weight": 0.5},
                {"hand": "TcJc", "history_conditioned_weight": 0.5,
                 "root_joint_reach_weight": 0.5},
            ],
        }
        summary = range_weighted_transfer_summary(
            [{"hand": "8c9c", "transferred_best_action_regret_bb": 1.0}],
            reach, expected_hands=["8c9c", "TcJc"],
        )
        self.assertEqual(summary["status"], "unsupported_missing_decision_rows")
        self.assertEqual(summary["missing_combo_count"], 1)
        self.assertIsNone(summary["root_weighted_local_regret_bb"])

    def test_rejected_combo_mapping_prevents_range_average(self) -> None:
        reach = {
            "status": "exact", "reason": None,
            "range_joint_mass": 1.0, "history_joint_mass": 1.0,
            "history_reach_probability": 1.0,
            "legal_joint_assignments": 1, "theoretical_assignments": 1,
            "max_assignments": 1,
            "combo_reaches": [
                {"hand": "8c9c", "history_conditioned_weight": 1.0,
                 "root_joint_reach_weight": 1.0},
            ],
        }
        errors = [{"hand": "8c9c", "status": "rejected_action_mapping_or_ev_coverage"}]
        summary = range_weighted_transfer_summary(
            [{"hand": "8c9c", "transferred_best_action_regret_bb": 1.0}],
            reach, expected_hands=["8c9c"], assessment_errors=errors,
        )
        self.assertEqual(summary["status"], "unsupported_incomplete_combo_assessment")
        self.assertEqual(summary["assessment_errors"], errors)
        self.assertIsNone(summary["root_weighted_local_regret_bb"])

    def test_seed_summary_reports_supporting_contrary_and_unsupported_cases(self) -> None:
        def report(seed: int, target_continue: float | None) -> dict:
            status = "exact" if target_continue is not None else "unsupported_missing_strategy_rows"
            return {
                "solver": {"seed": seed},
                "range_weighted_summaries": [{
                    "case_id": "one_limper", "variant": "plo4", "stack_bb": 20,
                    "status": status,
                    "weighted_metrics": {
                        "source_continue_frequency": 0.5,
                        "target_native_continue_frequency": target_continue,
                        "target_native_minus_transferred_value_bb": 1.0 / seed,
                    },
                }],
            }

        summary = summarize_seed_campaigns([
            report(1, 0.4), report(2, 0.6), report(3, None),
        ])

        self.assertEqual(summary["seeds"], [1, 2, 3])
        self.assertEqual(summary["replicate_count"], 3)
        case = summary["cases"][0]
        self.assertEqual(case["complete_seed_count"], 2)
        self.assertEqual(case["unsupported_seed_count"], 1)
        self.assertEqual(case["tighter_hypothesis_seed_outcomes"], {
            "supports_tighter": 1, "contradicts_tighter": 1,
            "within_tolerance": 0, "unsupported": 1,
        })
        self.assertAlmostEqual(
            case["target_minus_source_continue_frequency"]["mean"], 0.0,
        )
        self.assertAlmostEqual(
            case["weighted_metrics"]["target_native_minus_transferred_value_bb"]["mean"],
            0.75,
        )
        self.assertIn("not confidence intervals", summary["uncertainty_semantics"])


if __name__ == "__main__":
    unittest.main()
