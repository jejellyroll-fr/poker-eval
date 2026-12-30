"""Checks for the expanded, bounded PLO4 strategic reference."""
from collections import defaultdict
from fractions import Fraction
import importlib.util
import unittest

from research.node_lock_wave1.plo4 import FLOP, compatible_pairs
from research.node_lock_wave1.plo4_coverage import range_drift, street_values
from research.node_lock_wave1.plo4_modes import Game, RIVERS, TURNS, scenarios, solve_modes


class CoverageChecks(unittest.TestCase):
    def test_expanded_chance(self):
        deals = list(scenarios((*TURNS, "4c"), (*RIVERS, "5c")))
        self.assertEqual(len(deals), 102)
        self.assertEqual(sum(w for _, _, w in deals), Fraction(1))
        pair_mass = defaultdict(Fraction)
        for (a, b), (turn, river), weight in deals:
            self.assertEqual(len(set((*FLOP, *a, *b, turn, river))), 13)
            self.assertGreater(weight, 0)
            pair_mass[a, b] += weight
        pairs = compatible_pairs()
        total = sum(w for _, _, w in pairs)
        for a, b, weight in pairs:
            self.assertEqual(pair_mass[a, b], weight / total)
        for turns, rivers in (((), RIVERS), (("2d", "2d"), RIVERS),
                              (("Ks",), RIVERS), (("XX",), RIVERS),
                              (("5c",), ("5c",))):
            with self.assertRaises(ValueError):
                list(scenarios(turns, rivers))

    def test_action_menus_and_information(self):
        original = Game()
        expanded = Game((*TURNS, "4c"), (*RIVERS, "5c"), "half_pot_raises")
        for game, expected_half, expected_flop_raise in ((original, False, False),
                                                         (expanded, True, True)):
            roots = [(key, actions) for key, (_, actions, _) in game.infos[0].items()
                     if key[2] == ()]
            self.assertEqual(len(roots), 4)
            self.assertTrue(all(key[3:] == ("", "") for key, _ in roots))
            self.assertEqual(any("bet_half" in actions for _, actions in roots), expected_half)
            self.assertEqual(any(not key[3] and "raise_pot" in actions
                                 for infos in game.infos for key, (_, actions, _) in infos.items()),
                             expected_flop_raise)
        with self.assertRaises(ValueError):
            Game(menu="unknown")

    def test_drift_and_street_values(self):
        def row(hand, reach):
            return dict(player=0, street=0, history=(), turn="", river="", hand=hand,
                        reach=reach, actions=("check", "bet_pot"), policy=(.5, .5),
                        conditional_action_ev=(2., 4.))
        a = [row(("As",), .75), row(("Ks",), .25)]
        b = [row(("As",), .25), row(("Ks",), .75)]
        self.assertEqual(range_drift(a, a)[0]["total_variation"], 0)
        self.assertEqual(range_drift(a, b)[0]["total_variation"], .5)
        self.assertIsNone(range_drift(a, [])[0]["total_variation"])
        self.assertEqual(street_values(a)[0]["conditional_ev_bb"], 3.)

    @unittest.skipUnless(importlib.util.find_spec("scipy"), "scipy is optional")
    def test_expanded_lp(self):
        result = solve_modes(Game((*TURNS, "4c"), (*RIVERS, "5c"), "half_pot_raises"))
        self.assertEqual(result["scenario_count"], 102)
        for mode in result["modes"].values():
            self.assertLess(abs(mode["lp_primal_dual_gap_bb"]), 1e-8)
            self.assertLess(mode["valuation_residual_bb"], 1e-8)
            self.assertTrue(all(abs(v) < 1e-8 for v in mode["admissible_deviation_gain_bb"]))
        self.assertGreater(result["modes"]["B"]["target_path_probability"], 0)


if __name__ == "__main__":
    unittest.main()
