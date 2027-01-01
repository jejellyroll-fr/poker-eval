"""Cache positive chance outcomes for repeated visits to one game tree."""

import math

import numpy as np


class PositiveChanceCache:
    def __init__(self):
        self._outcomes = {}

    def outcomes(self, state):
        key = tuple(state.history())
        if key not in self._outcomes:
            positive = tuple((action, float(probability)) for action, probability
                             in state.chance_outcomes() if probability > 0)
            if not positive or not math.isclose(math.fsum(p for _, p in positive), 1.0, abs_tol=1e-8):
                raise ValueError("chance outcomes must have unit positive mass")
            self._outcomes[key] = positive
        return self._outcomes[key]


class CachedChanceSampler:
    def __init__(self, seed):
        self.cache = PositiveChanceCache()
        self.seed(seed)

    def seed(self, seed):
        self.rng = np.random.RandomState(seed)

    def __call__(self, state):
        outcomes = self.cache.outcomes(state)
        actions, probabilities = zip(*outcomes)
        return self.rng.choice(actions, p=probabilities)


class CachedChanceState:
    """Python traversal view that preserves the underlying game's state."""

    def __init__(self, state, cache):
        self._state, self._cache = state, cache

    def __getattr__(self, name):
        return getattr(self._state, name)

    def child(self, action):
        return CachedChanceState(self._state.child(action), self._cache)

    def clone(self):
        return CachedChanceState(self._state.clone(), self._cache)

    def chance_outcomes(self):
        return self._cache.outcomes(self._state)


class CachedChanceGame:
    def __init__(self, game):
        self._game = game
        self._cache = PositiveChanceCache()

    def __getattr__(self, name):
        return getattr(self._game, name)

    def new_initial_state(self):
        return CachedChanceState(self._game.new_initial_state(), self._cache)


def exact_exploitability(game, policy):
    """Use Python best responses so zero-mass chance branches are omitted."""
    from open_spiel.python.algorithms import exploitability

    return float(exploitability.nash_conv(CachedChanceGame(game), policy) / game.num_players())
