import importlib.util
import unittest
from fractions import Fraction as F
from unittest.mock import patch

from research.node_lock_wave1 import plo4_frozen_response as fixture
from research.node_lock_wave1.plo4_vector_control import HANDS, evaluate
from research.node_lock_wave1.plo4_vector_game import VectorGame


@unittest.skipUnless(importlib.util.find_spec("scipy"), "SciPy is required for LP solving")
class FrozenResponseTests(unittest.TestCase):
    def test_native_vector_tree_and_equilibria(self):
        game = VectorGame()
        locks = (F(4, 5), F(1, 5))
        policies = game.reference_policy(locks)
        root, _, _ = game.evaluate(policies)
        self.assertAlmostEqual(root, float(evaluate(locks)), places=9)
        for hand in range(2):
            key = (0, HANDS[0][hand], (), "", "")
            values = []
            for action in range(2):
                forced = (policies[0].copy(), policies[1])
                forced[0][key] = (1., 0.) if action == 0 else (0., 1.)
                values.append(game.evaluate(forced)[0])
            expected = evaluate(locks, (hand, 1), hand) - evaluate(locks, (hand, 0), hand)
            self.assertAlmostEqual(2 * (values[1] - values[0]), float(expected), places=9)
        result = fixture.solve(vector_control=True)
        for mode in ("A", "B", "C"):
            self.assertAlmostEqual(result["modes"][mode]["root_oop_ev_bb"], 5., places=8)
        self.assertLess(abs(result["modes"]["B"]["lp_gap_bb"]), fixture.TOL)
        self.assertLess(result["modes"]["C"]["unrestricted_deviation_gain_bb"][0], fixture.TOL)

    def test_equilibria_and_frozen_opponent(self):
        observed = []
        original = fixture.Game

        class ObservedGame(original):
            def evaluate(self, policies):
                observed.append(policies[1].copy())
                return super().evaluate(policies)

        with patch.object(fixture, "Game", ObservedGame):
            result = fixture.solve(details=True)
        a, b, c = (result["modes"][name] for name in "ABC")
        self.assertAlmostEqual(a["root_oop_ev_bb"], 85 / 88, places=7)
        self.assertAlmostEqual(b["root_oop_ev_bb"], 185 / 242, places=7)
        self.assertLess(abs(a["lp_gap_bb"]), fixture.TOL)
        self.assertLess(abs(b["lp_gap_bb"]), fixture.TOL)
        self.assertLess(b["admissible_oop_deviation_gain_bb"], fixture.TOL)
        self.assertGreater(b["unrestricted_deviation_gain_bb"][0], 0.1)
        self.assertGreaterEqual(c["root_oop_ev_bb"] + fixture.TOL, b["root_oop_ev_bb"])
        self.assertLess(c["unrestricted_deviation_gain_bb"][0], fixture.TOL)
        self.assertEqual(observed[1], observed[2])
        self.assertEqual(set(result["information_sets"]), set("ABC"))
        self.assertTrue(b["street_decisions"])

    def test_range_drift_ignores_unshared_decisions(self):
        rows = [{"player": 0, "history": (), "turn": "", "river": "",
                 "hand": ("As",), "reach": .25},
                {"player": 0, "history": (), "turn": "", "river": "",
                 "hand": ("Kh",), "reach": .75}]
        result = fixture._drift(rows, rows[:1])
        self.assertEqual(result["shared_decisions"], 1)
        self.assertAlmostEqual(result["max_total_variation"], .75)


if __name__ == "__main__":
    unittest.main()
