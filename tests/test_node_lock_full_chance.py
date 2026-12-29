"""Independent full-deck fixed-profile controls for issue 789."""
from fractions import Fraction as F
import unittest

from research.node_lock_wave1.plo4_full_chance import evaluate_full
from research.node_lock_wave1.plo4_vector_control import evaluate
from research.node_lock_wave1.plo4_modes import TURNS, RIVERS


class FullChanceTests(unittest.TestCase):
    def test_restricted_matches_existing_reference(self):
        locks = (F(4, 5), F(1, 5))
        result = evaluate_full(locks, TURNS, RIVERS)
        self.assertEqual(result["ordered_deals"], 16)
        self.assertEqual(result["root_oop_ev_bb"], evaluate(locks))
        for hand in range(2):
            for action in range(2):
                self.assertEqual(result["root_action_values_by_oop_hand_bb"][hand][action],
                                 evaluate(locks, (hand, action), hand))

    def test_full_deck_counts_and_lock_effect(self):
        result = evaluate_full()
        self.assertEqual(result["ordered_deals"], 4 * 41 * 40)
        self.assertEqual(result["turn_counts_by_pair"], [41] * 4)
        self.assertEqual(result["target_turn_chance"], F(1, 41))
        self.assertEqual(result["target_decision_reach"], F(21, 41984))
        self.assertEqual(result["root_oop_ev_bb"], F(68923703, 8192000))
        self.assertEqual(result["root_action_values_by_oop_hand_bb"],
                         [[F(41040653, 4198400), F(921587, 65600)],
                          [F(106636499, 41984000), F(81527189, 10496000)]])
        other = evaluate_full((F(1, 2), F(1, 2)))
        self.assertNotEqual(result["root_oop_ev_bb"], other["root_oop_ev_bb"])
        self.assertNotEqual(result["root_action_values_by_oop_hand_bb"],
                            other["root_action_values_by_oop_hand_bb"])

    def test_order_and_unreachable_lock(self):
        a = evaluate_full((F(4, 5), F(1, 5)), ("2s",), ("3d", "3s"))
        b = evaluate_full((F(1, 5), F(4, 5)), ("2s",), ("3d", "3s"))
        self.assertEqual(a["target_decision_reach"], 0)
        self.assertEqual(a["root_oop_ev_bb"], b["root_oop_ev_bb"])
        forward = evaluate_full((F(4, 5), F(1, 5)), ("2d",), ("3d",))
        reverse = evaluate_full((F(4, 5), F(1, 5)), ("3d",), ("2d",))
        self.assertEqual(forward["target_turn_chance"], 1)
        self.assertEqual(reverse["target_turn_chance"], 0)

    def test_fixture_identity_includes_streets_and_decimal_locks(self):
        a = evaluate_full((0.8, 0.2), ("2d",), ("3d",))
        b = evaluate_full((F(4, 5), F(1, 5)), ("2d",), ("3d",))
        reverse = evaluate_full((0.8, 0.2), ("3d",), ("2d",))
        self.assertEqual(a, b)
        self.assertNotEqual(a["fixture_sha256"], reverse["fixture_sha256"])

    def test_invalid_inputs(self):
        for locks in ((0,), (0, 2), (-1, 0)):
            with self.assertRaises(ValueError):
                evaluate_full(locks)
        with self.assertRaises(ValueError):
            evaluate_full(turns=("2d", "2d"))


if __name__ == "__main__":
    unittest.main()
