"""Enumerate outcome sampling against an independent counterfactual advantage oracle."""

import collections
import unittest

from .traversal import index_histories, traverse


class HiddenGame:
    """A two-player zero-sum game with an unobserved initial chance outcome."""

    def __init__(self, path=()):
        self.path = path

    def new_initial_state(self):
        return HiddenGame()

    def is_terminal(self):
        return len(self.path) == 5

    def is_chance_node(self):
        return not self.path

    def chance_outcomes(self):
        return [(0, 0.3), (1, 0.7)]

    def current_player(self):
        return (len(self.path) - 1) % 2

    def legal_actions(self, player=None):
        return [0, 1]

    def child(self, action):
        return HiddenGame(self.path + (action,))

    def history(self):
        return self.path

    def information_state_tensor(self, player):
        return (player,) + self.path[1:]

    def returns(self):
        hidden, a, b, c, d = self.path
        utility = (2 * hidden - 1) * (1 + a + 2 * c) + b - 2 * d + a * d
        return [utility, -utility]


def strategy(state, player):
    public = state.path[1:]
    p = 0.2 + 0.15 * ((sum(public) + player + len(public)) % 4)
    return (p, 1 - p)


def counterfactual_advantages(root, player):
    """Compute conditional advantages by full-tree dynamic programming."""
    sums = collections.defaultdict(lambda: [0.0, 0.0, 0.0])

    def visit(state, reach):
        if state.is_terminal():
            return state.returns()[player]
        if state.is_chance_node():
            return sum(p * visit(state.child(a), reach * p) for a, p in state.chance_outcomes())
        actor = state.current_player()
        probabilities = strategy(state, actor)
        values = [visit(state.child(a), reach * (1 if actor == player else probabilities[a]))
                  for a in state.legal_actions()]
        value = sum(p * v for p, v in zip(probabilities, values))
        if actor == player:
            row = sums[state.information_state_tensor(actor)]
            for a in range(2):
                row[a] += reach * (values[a] - value)
            row[2] += reach
        return value

    visit(root, 1.0)
    return {key: tuple(row[a] / row[2] for a in range(2)) for key, row in sums.items()}


class Branch(Exception):
    def __init__(self, probabilities):
        self.probabilities = probabilities


class EnumeratedChoices:
    def __init__(self, prefix):
        self.prefix = iter(prefix)

    def choice(self, options, p):
        try:
            index = next(self.prefix)
        except StopIteration:
            raise Branch(p)
        return index if isinstance(options, int) else options[index]


def sampled_advantages(root, player, baseline, histories):
    sums = collections.defaultdict(lambda: [0.0, 0.0, 0.0])

    def enumerate_paths(prefix, probability):
        samples = []
        try:
            traverse(root, player, 0.35, EnumeratedChoices(prefix), strategy, baseline,
                     histories, samples, lambda *args: None, [], 1)
        except Branch as branch:
            for index, p in enumerate(branch.probabilities):
                if p:
                    enumerate_paths(prefix + (index,), probability * p)
            return
        for tensor, _, advantage in samples:
            row = sums[tensor]
            for a in range(2):
                row[a] += probability * advantage[a]
            row[2] += probability

    enumerate_paths((), 1.0)
    return {key: tuple(row[a] / row[2] for a in range(2)) for key, row in sums.items()}


class AdvantageOracleTests(unittest.TestCase):
    def test_conditional_advantages_match_full_tree(self):
        root = HiddenGame()
        histories, _ = index_histories(root, 1000)
        baselines = (
            lambda history, legal: [0.0 for _ in legal],
            lambda history, legal: [0.13 * (history + 1) - 0.4 * a for a in legal],
        )
        for player in range(2):
            expected = counterfactual_advantages(root, player)
            for baseline in baselines:
                actual = sampled_advantages(root, player, baseline, histories)
                self.assertEqual(set(actual), set(expected))
                for key in expected:
                    for observed, truth in zip(actual[key], expected[key]):
                        self.assertAlmostEqual(observed, truth, places=10, msg=str((player, key)))


if __name__ == "__main__":
    unittest.main()
