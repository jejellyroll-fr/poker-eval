"""Check outcome-sampling corrections on a fully enumerated toy tree."""
import unittest

from .kernels import sampling_policy
from .traversal import traverse


class State:
    def __init__(self, path=()):
        self.path = path

    def is_terminal(self):
        return len(self.path) == 2

    def is_chance_node(self):
        return False

    def current_player(self):
        return len(self.path)

    def legal_actions(self, player):
        return [0, 1]

    def child(self, action):
        return State(self.path + (action,))

    def history(self):
        return self.path

    def information_state_tensor(self, player):
        return self.path

    def returns(self):
        return [0., 0.]


class FixedChoices:
    def __init__(self, choices):
        self.choices = iter(choices)

    def choice(self, count, p):
        return next(self.choices)


class TraversalTests(unittest.TestCase):
    def test_strategy_samples_remove_traverser_reach(self):
        for root_sigma in ((0.1, 0.9), (0.9, 0.1)):
            probabilities = sampling_policy(root_sigma, 0.2, True)
            for branch in (0, 1):
                samples = []
                def strategy(state, player):
                    return root_sigma if player == 0 else (0.25, 0.75)
                traverse(State(), 0, 0.2, FixedChoices((branch, 0)), strategy,
                         lambda history, legal: [0., 0.], {(): 0, (0,): 1, (1,): 2},
                         [], lambda *sample: samples.append(sample), [], 1)
                self.assertEqual(len(samples), 1)
                self.assertAlmostEqual(samples[0][-1] * probabilities[branch], 1.)


if __name__ == "__main__":
    unittest.main()
