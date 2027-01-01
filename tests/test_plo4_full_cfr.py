import importlib.util
import unittest

from research.node_lock_wave1.plo4_full_cfr import PlayerTree, train, solve
from research.node_lock_wave1.plo4_full_modes import FullGame, maximize_response, maximin
from research.node_lock_wave1.plo4_modes import TURNS, RIVERS, is_lock
from research.node_lock_wave1.plo4_vector_control import HANDS
from research.node_lock_wave1.plo4_full_modes import solve as solve_lp


@unittest.skipUnless(importlib.util.find_spec("numpy") and importlib.util.find_spec("scipy"),
                     "scipy is optional")
class FullCfrTests(unittest.TestCase):
    def test_best_response_matches_lp_with_and_without_lock(self):
        import numpy as np
        game = FullGame(TURNS, RIVERS)
        payoff, flows = game.matrices()
        locks = {k: (.8, .2) for k in game.infos[0] if is_lock(k)}
        rng = np.random.default_rng(42)
        for player, fixed in ((0, {}), (0, locks), (1, {})):
            tree = PlayerTree(game, player, fixed)
            policies = tree.initial_policy()
            x = tree.realization(policies)
            np.testing.assert_allclose(flows[player][0] @ x, flows[player][1], atol=1e-12)
            opponent = PlayerTree(game, 1-player).realization(
                PlayerTree(game, 1-player).initial_policy())
            matrix = payoff if player == 0 else -payoff.T
            flow = game.constrain(flows, player, fixed)
            _, expected = maximize_response(matrix, flow, opponent)
            plan, actual = tree.best_response(matrix @ opponent)
            self.assertAlmostEqual(expected, actual, places=9)
            np.testing.assert_allclose(flow[0] @ plan, flow[1], atol=1e-12)
            gradient = rng.normal(size=tree.size)
            from scipy.optimize import linprog
            lp = linprog(-gradient, A_eq=flow[0], b_eq=flow[1], bounds=(0, None))
            self.assertTrue(lp.success)
            self.assertAlmostEqual(tree.best_response(gradient)[1], -lp.fun, places=9)

    def test_convergence_and_exact_reference(self):
        game = FullGame(TURNS, RIVERS)
        payoff, flows = game.matrices()
        trees = [PlayerTree(game, p) for p in (0, 1)]
        x, y, iterations, gap = train(payoff, trees, .01, 500)
        _, exact = maximin(payoff, *flows)
        self.assertLessEqual(gap, .01)
        self.assertGreater(iterations, 0)
        self.assertLessEqual(abs(float(x @ (payoff @ y)) - exact), .01)
        report = solve(TURNS, RIVERS, .01, 500)
        self.assertTrue(report["converged"])
        self.assertIsNone(report["modes"]["C"]["gap_bb"])

    def test_unconverged_and_invalid_limits(self):
        game = FullGame(TURNS, RIVERS)
        payoff, _ = game.matrices()
        trees = [PlayerTree(game, p) for p in (0, 1)]
        with self.assertRaises(ValueError):
            train(payoff, trees, iterations=0)
        self.assertGreaterEqual(train(payoff, trees, 1e-12, 1)[3], 0.)

    def test_swapped_ranges_propagate_lock_to_root(self):
        report = solve(TURNS, RIVERS, .01, 500, swap_seats=True)
        reference = solve_lp(TURNS, RIVERS, hands=(HANDS[1], HANDS[0]))
        self.assertTrue(report["converged"])
        self.assertEqual(report["specification"]["hands"][0], HANDS[1])
        self.assertGreater(report["modes"]["B"]["target_path_probability"], .4)
        self.assertLess(report["root_change_b_minus_a_bb"], -2)
        for mode in ("A", "B", "C"):
            self.assertAlmostEqual(report["modes"][mode]["root_oop_ev_bb"],
                                   reference["modes"][mode]["root_oop_ev_bb"], delta=.01)


if __name__ == "__main__":
    unittest.main()
