"""Optional sequence-form audit tests requiring OpenSpiel and SciPy."""

import copy
import unittest

from open_spiel.python import policy

from research.common.chance_cache import exact_exploitability
from research.common.fixture import load_game
from research.discounted_deep_cfr.audit_exports import ProfileEvaluator


class ProfileAuditTests(unittest.TestCase):
    def test_uniform_policy_matches_independent_best_response(self):
        game, _ = load_game("kuhn_poker")
        evaluator = ProfileEvaluator(game)
        rows = [{"player": player, "information_state": info,
                 "actions": [{"action": action, "probability": 1 / len(record["actions"])}
                             for action in record["actions"]]}
                for player, infos in enumerate(evaluator.oracle.infosets)
                for info, record in infos.items()]
        expected = exact_exploitability(game, policy.UniformRandomPolicy(game))
        self.assertAlmostEqual(evaluator.evaluate(rows), expected, places=7)
        for invalid in (rows[:-1], rows + rows[:1]):
            with self.assertRaises(ValueError):
                evaluator.evaluate(invalid)
        invalid = copy.deepcopy(rows)
        invalid[0]["actions"][0]["probability"] = -1
        with self.assertRaises(ValueError):
            evaluator.evaluate(invalid)


if __name__ == "__main__":
    unittest.main()
