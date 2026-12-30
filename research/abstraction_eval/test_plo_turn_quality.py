import unittest
from itertools import product

from research.abstraction_eval import plo_turn_quality as game
from tests import plo4_blocked_oracle as oracle


class TurnQualityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = game.deals()

    def test_deals_and_independent_showdown(self):
        self.assertEqual(len(self.rows), 16)
        self.assertAlmostEqual(sum(row[-1] for row in self.rows), 1.)
        for i, j, turn, river, share, _ in self.rows:
            self.assertEqual(share, oracle.showdown(i, j, game.TURNS.index(turn),
                                                    game.RIVERS.index(river)))
        for i, j in product(range(2), repeat=2):
            mass = sum(row[-1] for row in self.rows if row[:2] == (i, j))
            self.assertAlmostEqual(mass, game.WEIGHTS[0][i] * game.WEIGHTS[1][j] / 12)

    def test_response_matches_pure_enumeration_with_hidden_hands(self):
        rows = [row for row in self.rows if row[2:4] == self.rows[0][2:4] and row[0] == 0]
        self.assertEqual(len(rows), 2)
        keys = set()

        def collect(node, row):
            if not isinstance(node, game.Node):
                return
            if game.actor(node) == 0:
                keys.add(game.key(node, row, 0, "identity"))
            for action in game.actions(node):
                collect(game.step(node, action), row)

        for row in rows:
            collect(game.Node(), row)

        def replay(node, row, policy):
            if not isinstance(node, game.Node):
                return game.terminal_value(node, row)
            p = game.actor(node)
            prob = policy.get(game.key(node, row, p, "identity"), .5) if p == 0 else .5
            a, b = [replay(game.step(node, action), row, policy) for action in game.actions(node)]
            return (1 - prob) * a + prob * b

        keys = sorted(keys)
        best = max(sum(row[-1] * replay(game.Node(), row, dict(zip(keys, choices))) for row in rows)
                   for choices in product((0., 1.), repeat=len(keys)))
        self.assertAlmostEqual(game.evaluate(rows, game.uniform_policy(rows), responder=0), best)

    def test_training_and_lift(self):
        for mode in game.MODES:
            records = game.train(self.rows, mode, (1, 10, 100))
            self.assertEqual([r["iteration"] for r in records], [1, 10, 100])
            for record in records:
                self.assertGreaterEqual(record["original_nashconv_bb"], 0.)
                self.assertAlmostEqual(sum(record["original_deviation_gains_bb"]),
                                       record["original_nashconv_bb"])
        with self.assertRaises(ValueError):
            game.train(self.rows, "identity", (10, 1))
        with self.assertRaises(ValueError):
            game.step(game.Node(), "c")


if __name__ == "__main__":
    unittest.main()
