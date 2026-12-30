"""Regression checks for weighted full-public-chance PLO4."""
from fractions import Fraction
import importlib.util
import unittest

from research.node_lock_wave1.plo4 import RANGES, compatible_pairs
from research.node_lock_wave1.plo4_weighted_full_cfr import (
    solve, street_profile, target_drift, target_reach, weighted_deals)
from research.node_lock_wave1.plo4_full_modes import FullGame, maximin
from research.node_lock_wave1.plo4_full_cfr import PlayerTree
from research.node_lock_wave1.plo4_full_response import tree


class WeightedFullChance(unittest.TestCase):
    def test_full_showdown_mass(self):
        deals, equity = weighted_deals()
        self.assertEqual(len(deals), 19680)
        self.assertEqual(equity, Fraction(38881, 72160))
        pairs = compatible_pairs()
        total = sum(w for _, _, w in pairs)
        for i, j, _, _, _, _ in deals:
            self.assertNotEqual(RANGES[0][i][0], RANGES[1][j][0])
        for a, b, weight in pairs:
            i = [h for h, _ in RANGES[0]].index(a)
            j = [h for h, _ in RANGES[1]].index(b)
            actual = sum(w for x, y, _, _, _, w in deals if (x, y) == (i, j))
            self.assertAlmostEqual(actual, float(weight / total), places=11)

    def test_invalid_chance(self):
        for turns, rivers in (((), None), (("Ks",), None), (("2d",), ("2d",))):
            with self.assertRaises(ValueError):
                weighted_deals(turns, rivers)

    def test_declared_stack_caps_river_bet(self):
        node = tree(stack_bb=100)
        for action in ("bet_pot", "call") * 3:
            node = node[-1][node[4].index(action)]
        self.assertEqual(node, ("terminal", 210, -105))
        default = tree()
        for action in ("bet_pot", "call") * 3:
            default = default[-1][default[4].index(action)]
        self.assertEqual(default, ("terminal", 270, -135))

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "scipy is optional")
    def test_restricted_lp_and_replay(self):
        turns, rivers = ("2d", "2s"), ("3d", "3s")
        deals, _ = weighted_deals(turns, rivers)
        hands = tuple(tuple(h for h, _ in seat) for seat in RANGES)
        game = FullGame(hands=hands, deals=deals, betting_tree=tree(stack_bb=100))
        payoff, flows = game.matrices()
        _, exact = maximin(payoff, *flows)
        trees = [PlayerTree(game, p) for p in (0, 1)]
        x, y = [tree.realization(tree.initial_policy()) for tree in trees]
        replay, rows = street_profile(game, x, y)
        self.assertAlmostEqual(replay, float(x @ (payoff @ y)), places=9)
        target = target_reach(game, x, y, "any")
        self.assertAlmostEqual(target["probability"], 1 / 64, places=10)
        self.assertEqual(target_drift(target, target), [0., 0.])
        self.assertEqual({r["street"] for r in rows}, {0, 1, 2})
        for row in rows:
            value = sum(v * row["action_available_mass"][a] / row["decision_visit_mass"] / 2
                        for a, v in row["conditional_action_ev_bb"].items())
            self.assertAlmostEqual(row["conditional_ev_bb"], value, places=9)
        result = solve(turns, rivers, tolerance=.2, iterations=500, lock_turn="any")
        a = result["modes"]["A"]
        self.assertLessEqual(abs(a["root_oop_ev_bb"] - exact), a["gap_bb"] + 1e-8)
        self.assertLess(result["modes"]["B"]["lock_residual"], 1e-8)
        self.assertLess(result["modes"]["C"]["admissible_oop_gain_bb"], 1e-8)


if __name__ == "__main__":
    unittest.main()
