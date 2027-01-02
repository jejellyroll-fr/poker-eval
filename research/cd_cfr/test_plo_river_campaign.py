import itertools
import os
import unittest
from fractions import Fraction as F

from research.cd_cfr.plo_river_campaign import (
    exact_gap, traversal, run, pair_incidence, selected_traversal,
)
from research.cd_cfr.kuhn_campaign import load_scheduler


def small_game():
    return dict(hands=2, half=F(5), bet=F(4), mass=7, game_hash=123,
                pairs=[(0, 0, 2, 1), (0, 1, 1, -1), (1, 0, 3, 0), (1, 1, 1, -1)])


def value(game, p):
    n = game["hands"]
    h, b = game["half"], game["bet"]
    total = F(0)
    for i, j, weight, sign in game["pairs"]:
        x, y, z, w = p[i], p[n+j], p[2*n+i], p[3*n+j]
        # Explicit terminal paths, independent of the action-value implementation.
        total += F(weight, game["mass"]) * (
            (1-x)*(1-y)*sign*h + (1-x)*y*(1-z)*(-h)
            + (1-x)*y*z*sign*(h+b) + x*(1-w)*h + x*w*sign*(h+b))
    return total


def exhaustive_gap(game, policy):
    n = game["hands"]
    base = value(game, policy)
    gains = []
    for indices, sign in ((list(range(n)) + list(range(2*n, 3*n)), 1),
                         (list(range(n, 2*n)) + list(range(3*n, 4*n)), -1)):
        best = base * sign
        for actions in itertools.product((F(0), F(1)), repeat=len(indices)):
            candidate = list(policy)
            for k, action in zip(indices, actions):
                candidate[k] = action
            best = max(best, sign * value(game, candidate))
        gains.append(best - sign * base)
    return sum(gains)


class RiverCertificateTests(unittest.TestCase):
    def test_selected_traversal_matches_full_without_unselected_rows(self):
        game = small_game()
        incidence = pair_incidence(game)
        policy = [i / 9 for i in range(8)]
        full = traversal(game, policy)
        for selected in ([], [7, 0, 4], list(range(8))):
            result = selected_traversal(game, policy, selected, incidence)
            self.assertEqual(set(result), set(selected))
            for k in selected:
                self.assertAlmostEqual(result[k], full[k], places=12)
        for selected in ([0, 0], [-1], [8]):
            with self.assertRaises(ValueError):
                selected_traversal(game, policy, selected, incidence)

    def test_exact_best_response_matches_exhaustive_pure_policies(self):
        game = small_game()
        for policy in ([F(1, 2)] * 8, [F(i % 4, 3) for i in range(8)],
                       [F(1)] * 8, [F(0)] * 8):
            self.assertEqual(exact_gap(game, policy), exhaustive_gap(game, policy))

    def test_traversal_matches_policy_value_derivatives(self):
        game = small_game()
        policy = [F(i + 1, 10) for i in range(8)]
        delta = traversal(game, [float(p) for p in policy])
        exact = traversal(game, policy, exact=True)
        for k, actual in enumerate(delta):
            self.assertAlmostEqual(actual, float(exact[k]), places=12)
            low, high = policy[:], policy[:]
            low[k], high[k] = F(0), F(1)
            derivative = value(game, high) - value(game, low)
            if 4 <= k < 6:
                # The derivative includes the player's own earlier action.
                derivative /= 1 - policy[k - 4]
            if 2 <= k < 4 or 6 <= k < 8:
                derivative = -derivative
            self.assertAlmostEqual(actual, float(derivative), places=12)

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_native_timeout_and_coverage(self):
        lib = load_scheduler(os.environ["PE_CD_CFR_LIBRARY"])
        game = small_game()
        timed = run(lib, game, "scheduled", rounds=100, batch=2, time_budget=1e-12)
        self.assertEqual(timed["termination"], "time_budget")
        self.assertEqual(exact_gap(game, timed["best_policy"]), F(timed["best_nashconv"]))
        stale = run(lib, game, "stale", rounds=40, batch=2, interval=10)
        self.assertGreater(stale["recertifications"], 0)
        self.assertTrue(all(v > 0 for v in stale["visits"]))
        self.assertEqual(exact_gap(game, stale["best_policy"]), F(stale["best_nashconv"]))
        uniform = run(lib, game, "uniform", rounds=10, batch=8, interval=5)
        scheduled = run(lib, game, "scheduled", rounds=10, batch=8, interval=5)
        self.assertEqual(uniform["best_policy"], scheduled["best_policy"])
        self.assertEqual(uniform["update_pair_terms"], scheduled["update_pair_terms"])
        self.assertGreater(scheduled["local_certificate_pair_terms"], 0)
        self.assertEqual(uniform["local_certificate_pair_terms"], 0)


if __name__ == "__main__":
    unittest.main()
