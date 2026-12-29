"""Bounded sequence-form checks; full-deck solve is an opt-in CLI run."""
import importlib.util
import unittest

from research.node_lock_wave1.plo4_full_modes import FullGame, solve
from research.node_lock_wave1.plo4_full_response import deals_for, response
from research.node_lock_wave1.plo4_modes import TURNS, RIVERS, maximize_response
from research.node_lock_wave1.plo4_vector_control import HANDS


@unittest.skipUnless(importlib.util.find_spec("numpy") and importlib.util.find_spec("scipy"),
                     "scipy is optional")
class FullModesTests(unittest.TestCase):
    def test_fixed_profile_and_responses_match_separate_tree(self):
        import numpy as np

        game = FullGame(TURNS, RIVERS)
        payoff, flows = game.matrices()
        plans = []
        for player in (0, 1):
            plan = np.zeros(game.n[player])
            plan[0] = 1
            for key, (parent, actions, ids) in game.infos[player].items():
                hand = HANDS[player].index(key[1])
                p = ((0.4, 0.6) if actions[0] == "fold" else (0.25, 0.75))[hand]
                plan[ids[0]], plan[ids[1]] = plan[parent] * p, plan[parent] * (1 - p)
            np.testing.assert_allclose(flows[player][0] @ plan, flows[player][1], atol=1e-12)
            plans.append(plan)
        deals = deals_for(TURNS, RIVERS)
        expected, _ = response(deals, locked=False)
        self.assertAlmostEqual(float(plans[0] @ (payoff @ plans[1])), expected, places=10)
        for player in (0, 1):
            matrix = payoff if player == 0 else -payoff.T
            _, value = maximize_response(matrix, flows[player], plans[1 - player])
            expected, _ = response(deals, player, locked=False)
            self.assertAlmostEqual(value, expected if player == 0 else -expected, places=10)

    def test_modes_and_frozen_opponent(self):
        result = solve(TURNS, RIVERS)
        self.assertEqual(result["ordered_deals"], 16)
        for mode in result["modes"].values():
            self.assertLessEqual(mode["residual"], result["tolerance_bb"])
            self.assertAlmostEqual(mode["root_oop_ev_bb"], -mode["root_ip_ev_bb"])
            self.assertTrue(mode["street_decisions"])
        for name in ("A", "B"):
            self.assertLess(abs(result["modes"][name]["lp_gap_bb"]), result["tolerance_bb"])
            self.assertLess(result["modes"][name]["admissible_oop_deviation_gain_bb"], 1e-8)
        self.assertGreaterEqual(result["modes"]["C"]["root_oop_ev_bb"] + 1e-8,
                                result["modes"]["B"]["root_oop_ev_bb"])
        self.assertIsNone(result["modes"]["C"]["lp_gap_bb"])

    def test_no_lock_rejected(self):
        with self.assertRaisesRegex(ValueError, "no matching lock"):
            solve(("2s",), RIVERS)


if __name__ == "__main__":
    unittest.main()
