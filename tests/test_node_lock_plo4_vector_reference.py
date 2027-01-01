"""Exact independent checks for the per-combo PLO4 lock control."""
import unittest
from fractions import Fraction as F

from research.node_lock_wave1.plo4 import FLOP
from research.node_lock_wave1.plo4_vector_control import HANDS, evaluate


class VectorReferenceTests(unittest.TestCase):
    def test_private_combos_are_disjoint_on_all_restricted_boards(self):
        from research.node_lock_wave1.plo4_modes import TURNS, RIVERS
        cards = (*FLOP, *TURNS, *RIVERS, *HANDS[0][0], *HANDS[0][1],
                 *HANDS[1][0], *HANDS[1][1])
        self.assertEqual(len(cards), len(set(cards)))
        self.assertEqual((len(TURNS), len(RIVERS)), (2, 2))

    def test_heterogeneous_lock_action_values(self):
        locks = (F(4, 5), F(1, 5))
        self.assertEqual(evaluate(locks), F(81373, 5120))
        expected = ((F(13329, 640), F(8381, 320)),
                    (F(1381, 256), F(14801, 1280)))
        for hand, values in enumerate(expected):
            for action, value in enumerate(values):
                with self.subTest(hand=hand, action=action):
                    self.assertEqual(evaluate(locks, (hand, action), hand), value)
        self.assertNotEqual(evaluate(locks), evaluate(tuple(reversed(locks))))

    def test_invalid_lock_is_rejected(self):
        for lock in ((F(1, 2),), (0, 2), (-1, 0)):
            with self.subTest(lock=lock), self.assertRaises(ValueError):
                evaluate(lock)


if __name__ == "__main__":
    unittest.main()
