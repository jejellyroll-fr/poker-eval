"""Checks of the restricted PLO game, independent of the production solver."""
import importlib.util
import unittest
from fractions import Fraction as F
from research.node_lock_wave1.plo4 import conditional_ranges, enumerate_fixture
from research.node_lock_wave1.plo4_modes import scenarios, is_lock


class FixtureChecks(unittest.TestCase):
    def test_exact_counts_and_mass(self):
        result = enumerate_fixture()
        self.assertEqual(result["compatible_pairs"], 12)
        self.assertEqual(result["excluded_pairs"], 4)
        self.assertEqual(result["joint_weight"], "44")
        self.assertEqual(result["terminal_evaluations"], 19680)
        self.assertEqual(result["outcome_counts"], {"win": 9392, "loss": 10022, "tie": 266})
        self.assertEqual(sum(map(F, result["probability"].values())), 1)
        self.assertEqual(F(result["oop_equity"]), F(38881, 72160))

    def test_conditional_ranges(self):
        turns = conditional_ranges()
        self.assertEqual(sum(F(row["probability"]) for row in turns.values()), 1)
        for turn, row in turns.items():
            for side in ("oop_range", "ip_range"):
                self.assertEqual(sum(map(F, row[side].values())), 1)
                self.assertTrue(all(turn not in hand.split() for hand in row[side]))

    def test_restricted_chance(self):
        deals = list(scenarios())
        self.assertEqual(len(deals), 44)
        self.assertEqual(sum(w for _, _, w in deals), 1)
        self.assertTrue(all(len(set((*a, *b, *board))) == 10
                            for (a, b), board, _ in deals))
        history = ("check",) * 5 + ("bet_pot",)
        self.assertTrue(is_lock((0, (), history, "2d", "3s")))
        self.assertFalse(is_lock((0, (), history, "2s", "3s")))
        self.assertFalse(is_lock((1, (), history, "2d", "3s")))

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "scipy is optional")
    def test_sequence_form_bounds(self):
        from research.node_lock_wave1.plo4_modes import Game, solve_modes
        game = Game()
        # A flop information set cannot distinguish future runouts or
        # opponent cards. At the root each OOP hand has exactly one set.
        root_keys = [k for k in game.infos[0] if k[2] == ()]
        self.assertEqual(len(root_keys), 4)
        self.assertTrue(all(k[3:] == ("", "") for k in root_keys))
        modes = solve_modes()["modes"]
        for mode in modes.values():
            self.assertLess(abs(mode["lp_primal_dual_gap_bb"]), 1e-8)
            self.assertLess(mode["flow_residual"], 1e-8)
            self.assertLess(mode["valuation_residual_bb"], 1e-8)
            self.assertTrue(all(abs(x) < 1e-8 for x in mode["admissible_deviation_gain_bb"]))
        a, b, c = (modes[k]["root_oop_ev_bb"] for k in ("A", "B", "C"))
        # Restricting OOP cannot improve its maximin value, and freezing
        # its policy at one feasible strategy cannot improve that value.
        self.assertGreaterEqual(a + 1e-8, b)
        self.assertGreaterEqual(b + 1e-8, c)
        self.assertGreater(modes["B"]["unrestricted_deviation_gain_bb"][0], 0)
        locked = [r for r in modes["B"]["information_sets"]
                  if is_lock((r["player"], r["hand"], r["history"], r["turn"], r["river"]))]
        self.assertTrue(locked)
        for row in locked:
            for action, probability in zip(row["actions"], row["policy"]):
                self.assertAlmostEqual(probability, {"fold": .8, "call": .2,
                                                    "raise_pot": 0.}[action], places=8)


if __name__ == "__main__":
    unittest.main()
