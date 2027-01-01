import unittest

from .plo4 import DECK, FLOP
from .plo4_blocked_lock import HANDS, betting_tree, make_game, private_pairs, solve, weighted_deals
from .plo4_modes import is_lock


class BlockedLockTests(unittest.TestCase):
    def test_pot_bets_are_capped_by_effective_stack(self):
        node = betting_tree()
        for action in ("bet_pot", "call") * 3:
            node = node[5][node[4].index(action)]
        # 10 initial + two 100 BB stacks. The river bet is capped at 60.
        self.assertEqual(node, ("terminal", 210, -105))

    def test_private_prior_excludes_collision(self):
        pairs = private_pairs()
        self.assertEqual([(i, j) for i, j, _ in pairs], [(0, 0), (1, 0), (1, 1)])
        self.assertEqual([w for _, _, w in pairs], [6 / 12, 4 / 12, 2 / 12])
        with self.assertRaises(ValueError):
            private_pairs(((HANDS[0][0],), (HANDS[1][1],)), ((1,), (1,)))
        with self.assertRaises(ValueError):
            private_pairs(weights=((float("nan"), 1), (1, 1)))
        with self.assertRaises(ValueError):
            private_pairs(weights=((1e308, 1), (1e308, 1)))
        with self.assertRaises(ValueError):
            weighted_deals(turns=("2d", "2d"))

    def test_invalid_solve_limits_rejected(self):
        for tolerance, iterations in ((float("nan"), 1), (float("inf"), 1), (0., 1), (.02, 0)):
            with self.subTest(tolerance=tolerance, iterations=iterations):
                with self.assertRaises(ValueError):
                    solve(tolerance=tolerance, iterations=iterations)

    def test_full_public_support_and_conditional_weights(self):
        deals = weighted_deals()
        self.assertEqual(len(deals), 3 * 41 * 40)
        masses = {}
        for i, j, t, r, share, weight in deals:
            cards = (*FLOP, *HANDS[0][i], *HANDS[1][j], t, r)
            self.assertEqual(len(set(cards)), 13)
            self.assertIn(share, (0, .5, 1))
            masses[i, j] = masses.get((i, j), 0) + weight
        for i, j, expected in private_pairs():
            self.assertAlmostEqual(masses[i, j], expected, places=10)
        self.assertAlmostEqual(sum(masses.values()), 1, places=10)

    def test_restricted_cfr_matches_independent_lp(self):
        turns, rivers = ("2d", "2s", "Kc"), ("3d", "3s", "As")
        exact = solve(turns, rivers, exact=True)
        approximate = solve(turns, rivers, tolerance=.02)
        self.assertTrue(exact["converged"])
        self.assertTrue(approximate["converged"])
        for mode in ("A", "B"):
            self.assertLessEqual(abs(exact["modes"][mode]["root_oop_ev_bb"] -
                                     approximate["modes"][mode]["root_oop_ev_bb"]), .04)
            self.assertLessEqual(approximate["modes"][mode]["gap_bb"], .02)
        game = make_game(turns, rivers)
        self.assertEqual({key[1] for key in game.infos[0] if is_lock(key)}, set(HANDS[0]))
        # A legal equilibrium may avoid the locked path entirely.
        self.assertGreaterEqual(exact["modes"]["B"]["target_path_probability"], 0)
        self.assertGreaterEqual(exact["modes"]["C"]["root_oop_ev_bb"] + 1e-8,
                                exact["modes"]["B"]["root_oop_ev_bb"])

    def test_any_turn_lock(self):
        result = solve(("2d", "2s"), ("3d", "3s"), exact=True, lock_turn="any")
        self.assertTrue(result["converged"])
        self.assertEqual(result["specification"]["lock_turn"], "any")
        self.assertLessEqual(result["modes"]["B"]["admissible_oop_gain_bb"], 1e-8)


if __name__ == "__main__":
    unittest.main()
