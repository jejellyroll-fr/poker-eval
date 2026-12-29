"""Full-deck legal response checks for the bounded PLO4 profile."""
import unittest
from fractions import Fraction as F

from research.node_lock_wave1.plo4_full_chance import evaluate_full
from research.node_lock_wave1.plo4_full_response import choose, deals_for, report, response, TOL
from research.node_lock_wave1.plo4_modes import TURNS, RIVERS


class FullResponseTests(unittest.TestCase):
    def test_hidden_hands_choose_one_action(self):
        values = ([10., 0.], [0., 8.])
        self.assertEqual(choose(values, [0.5, 0.5], ["same", "same"], 0), {"same": 0})
        self.assertEqual(choose(values, [0.5, 0.5], ["same", "same"], 1), {"same": 1})
        self.assertEqual(choose(values, [0.5, 0.5], ["a", "b"], 0), {"a": 0, "b": 1})

    def test_restricted_matches_independent_rational_oracles(self):
        deals = deals_for(TURNS, RIVERS)
        self.assertEqual(len(deals), 16)
        for locked in (False, True):
            fixed, _ = response(deals, locked=locked)
            # The fixed-profile oracle uses the baseline probabilities off the lock.
            from research.node_lock_wave1.plo4_vector_control import evaluate
            if locked:
                self.assertAlmostEqual(fixed, float(evaluate((F(4, 5), F(1, 5)))), places=10)
        # Exact values independently computed by the rational best-response oracle.
        for player, expected in ((0, F(383, 8)), (1, F(5409, 1600))):
            for locked in (False, True):
                value, policy = response(deals, player, locked, include_policy=True)
                self.assertAlmostEqual(value, float(expected), places=10)
                replay, _ = response(deals, player, locked, frozen_policy=policy)
                self.assertAlmostEqual(value, replay, places=10)

    def test_full_deck_against_rational_profile(self):
        result = report()
        exact = evaluate_full()
        self.assertEqual(result["ordered_deals"], 6560)
        self.assertAlmostEqual(result["fixed_profile_ev_oop_bb"]["locked"],
                               float(exact["root_oop_ev_bb"]), places=9)
        self.assertAlmostEqual(result["locked_profile_target_reach"],
                               float(exact["target_decision_reach"]), places=10)
        self.assertGreater(result["unrestricted_deviation_gain_bb"]["unlocked"][0], 0)
        self.assertGreater(result["unrestricted_deviation_gain_bb"]["locked"][1], 0)
        self.assertLessEqual(result["locked_admissible_oop_gain_bb"],
                             result["unrestricted_deviation_gain_bb"]["locked"][0] + TOL)
        self.assertFalse(result["equilibrium_certified"])

    def test_restricted_chance_mass_and_card_removal(self):
        deals = deals_for(TURNS, RIVERS)
        self.assertAlmostEqual(sum(deal[5] for deal in deals), 1.0)
        self.assertTrue(all(turn != river and weight > 0
                            for _, _, turn, river, _, weight in deals))

    def test_unreachable_lock_and_invalid_inputs(self):
        deals = deals_for(("2s",), RIVERS)
        for player in (None, 0, 1):
            self.assertAlmostEqual(response(deals, player, False)[0],
                                   response(deals, player, True)[0], places=10)
        for args in (((), RIVERS), (("2d", "2d"), RIVERS)):
            with self.assertRaises(ValueError):
                deals_for(*args)
        with self.assertRaises(ValueError):
            response(deals, player=2)
        with self.assertRaises(ValueError):
            response(deals, lock=(0, 2))


if __name__ == "__main__":
    unittest.main()
