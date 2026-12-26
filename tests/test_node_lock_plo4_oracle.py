"""Independent bounded PLO4 oracle tests. Run with python -m unittest discover."""
import unittest
from fractions import Fraction as F
from research.node_lock_wave1.plo4 import (
    Betting, DECK, FLOP, RANGES, LINES, compatible_pairs, omaha, play, rank5,
    runouts, shares,
)


class OracleTests(unittest.TestCase):
    def test_rank_order_and_wheel(self):
        def rank(s):
            return rank5(tuple(s.split()))
        self.assertEqual(rank("As 2s 3s 4s 5s"), (8, 5))
        self.assertGreater(rank("2s 3s 4s 5s 6s"), rank("As 2s 3s 4s 5s"))
        self.assertGreater(rank("Ac Ad Ah As 2c"), rank("Kc Kd Kh 2s 2c"))
        self.assertGreater(rank("Ac Ad Ah 2s 2c"), rank("Ac Kc Qc Jc 9c"))
        self.assertGreater(rank("Ac Ad 5h 5s 2c"), rank("Kc Kd Qh Qs Ac"))
        with self.assertRaises(ValueError):
            rank("As As 3s 4s 5s")

    def test_exactly_two_private_three_board(self):
        # The board alone has a royal flush; without two suited private
        # cards the best legal Omaha hand cannot be that royal flush.
        board = ("As", "Ks", "Qs", "Js", "Ts")
        hole = ("2c", "3d", "4h", "5c")
        self.assertLess(omaha(hole, board), (8, 14))
        self.assertEqual(omaha(("Ts", "9s", "2c", "3d"),
                               ("Ks", "Qs", "Js", "4h", "5c")), (8, 13))
        with self.assertRaises(ValueError):
            omaha(("As", "2c", "3d", "4h"), board)

    def test_split(self):
        board = ("As", "Kd", "Qh", "Jc", "2d")
        a = ("Tc", "9c", "3d", "4d")
        b = ("Th", "9h", "5d", "6d")
        self.assertEqual(shares(a, b, board), F(1, 2))

    def test_compatibility_and_order(self):
        pairs = compatible_pairs()
        self.assertLess(len(pairs), len(RANGES[0]) * len(RANGES[1]))
        self.assertGreater(len(pairs), 0)
        a, b, _ = pairs[0]
        rs = list(runouts(a, b))
        self.assertEqual(len(rs), 1640)
        self.assertEqual(len(set(rs)), 1640)
        self.assertIn(tuple(reversed(rs[0])), rs)
        self.assertTrue(all(not set(r) & set((*FLOP, *a, *b)) for r in rs))
        self.assertEqual(len(DECK) - len(FLOP), 49)
        with self.assertRaises(ValueError):
            runouts(a, a)

    def test_betting_and_zero_sum(self):
        root = Betting()
        self.assertEqual(root.actions()["bet_pot"], 10)
        facing = play(("check", "check", "check", "check", "check", "bet_pot"))
        self.assertEqual(facing.actions(), {"fold": 0, "call": 10, "raise_pot": 40})
        raised = facing.apply("raise_pot")
        self.assertEqual(raised.actions(), {"fold": 0, "call": 30})
        with self.assertRaises(ValueError):
            raised.apply("raise_pot")
        for actions in LINES.values():
            state = play(actions)
            self.assertTrue(state.terminal)
            for share in (F(0), F(1, 2), F(1)):
                self.assertEqual(sum(state.payoff(share)), 0)
        self.assertEqual(play(LINES["river_pot_raise_call"]).pot, 90)
        self.assertEqual(play(LINES["river_pot_fold"]).payoff(1), (-5, 5))
        self.assertEqual(play(LINES["checkdown"]).payoff(F(1, 2)), (0, 0))

    def test_weighted_mass(self):
        pairs = compatible_pairs()
        total = sum(w for _, _, w in pairs)
        self.assertEqual(sum(w / total / 1640 for a, b, w in pairs
                             for _ in runouts(a, b)), 1)


if __name__ == "__main__":
    unittest.main()
