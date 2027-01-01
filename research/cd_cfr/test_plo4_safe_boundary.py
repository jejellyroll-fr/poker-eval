"""Whole-game pure-response oracle for the bounded river replacement."""
from fractions import Fraction as F
from itertools import product
import unittest

from research.cgar.plo4 import load_game
from .plo4_safe_boundary import resolve, root_value
from .plo_river_campaign import exact_gap


def best_response(game, policy, seat):
    n = game["hands"]
    indices = list(range(seat*n, (seat+1)*n)) + list(range((seat+2)*n, (seat+3)*n))
    values = []
    for actions in product((F(0), F(1)), repeat=len(indices)):
        candidate = list(policy)
        for k, action in zip(indices, actions):
            candidate[k] = action
        values.append(root_value(game, candidate) * (1 if seat == 0 else -1))
    return max(values)


class SafeBoundaryTests(unittest.TestCase):
    def check_gap(self, game, policy):
        gap = best_response(game, policy, 0) + best_response(game, policy, 1)
        self.assertEqual(exact_gap(game, policy), gap)
        return gap

    def test_poker_fixture_full_game_responses(self):
        game = load_game("k9_certified", 4)
        baseline = [F(1, 2)] * 16
        safe = resolve(game, baseline)
        self.assertLessEqual(best_response(game, safe["policy"], 1), best_response(game, baseline, 1))
        self.assertGreaterEqual(safe["root_value"], root_value(game, baseline))
        self.assertLessEqual(self.check_gap(game, safe["policy"]), self.check_gap(game, baseline))
        self.assertTrue(all(v <= 0 for v in safe["opponent_value_changes"]))
        self.assertEqual(baseline, [F(1, 2)] * 16)

    def test_relaxed_boundary_can_increase_full_game_gap(self):
        game = dict(hands=2, half=F(5), bet=F(10), mass=4,
                    pairs=[(i, j, 1, (1, -1)[j]) for i in range(2) for j in range(2)])
        baseline = [F(1, 2)]*2 + [F(1), F(0)] + [F(1, 2)]*4
        safe, relaxed = resolve(game, baseline), resolve(game, baseline, F(1))
        self.assertEqual(self.check_gap(game, baseline), F(35, 4))
        self.assertLessEqual(self.check_gap(game, safe["policy"]), F(35, 4))
        self.assertEqual(self.check_gap(game, relaxed["policy"]), F(9))
        self.assertTrue(any(v > 0 for v in relaxed["opponent_value_changes"]))

    def test_zero_counterfactual_reach_and_invalid_slack(self):
        game = load_game("a7_dry", 4)
        baseline = [F(1)]*4 + [F(1, 2)]*12
        result = resolve(game, baseline)
        self.assertEqual(result["boundary_mass"], [0]*4)
        self.assertEqual(root_value(game, baseline), result["root_value"])
        with self.assertRaises(ValueError):
            resolve(game, baseline, F(-1))


if __name__ == "__main__":
    unittest.main()
