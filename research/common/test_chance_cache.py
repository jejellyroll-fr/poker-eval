import unittest

import pyspiel
from open_spiel.python import policy
from open_spiel.python.algorithms import exploitability

from research.common.chance_cache import CachedChanceSampler, PositiveChanceCache, exact_exploitability


class FakeState:
    def __init__(self, history, outcomes):
        self._history, self._outcomes = history, outcomes
        self.calls = 0

    def history(self):
        return self._history

    def chance_outcomes(self):
        self.calls += 1
        return self._outcomes


class ChanceCacheTest(unittest.TestCase):
    def test_only_positive_mass_and_seeded_sampling(self):
        state = FakeState([], [(0, 0), (1, 0.25), (2, 0.75)])
        first, second = CachedChanceSampler(7), CachedChanceSampler(7)
        self.assertEqual([first(state) for _ in range(50)], [second(state) for _ in range(50)])
        self.assertEqual(state.calls, 2)
        first.seed(7)
        second.seed(7)
        self.assertEqual(first(state), second(state))
        with self.assertRaises(ValueError):
            PositiveChanceCache().outcomes(FakeState([], [(0, 0.1)]))

    def test_exact_value_matches_openspiel(self):
        game = pyspiel.load_game("kuhn_poker")
        uniform = policy.UniformRandomPolicy(game)
        self.assertAlmostEqual(exact_exploitability(game, uniform),
                               exploitability.exploitability(game, uniform), places=10)


if __name__ == "__main__":
    unittest.main()
