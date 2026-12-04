"""Structural checks for the active multiway #459 campaign path."""

from __future__ import annotations

import unittest

from preflop_transfer_active_multiway import (
    decision_node_for_history,
    range_profile_provenance,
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


if __name__ == "__main__":
    unittest.main()
