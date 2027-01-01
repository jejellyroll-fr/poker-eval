import unittest

from research.abstraction_eval import plo_local_gaps as local
from research.abstraction_eval import plo_turn_quality as game


class PloLocalGapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = game.deals()

    def test_value_and_root_action_values_match_independent_replays(self):
        for mode in game.MODES:
            policy = game.uniform_policy(self.rows, mode)
            report = local.local_gaps(self.rows, policy, mode)
            self.assertAlmostEqual(report["value_player0_bb"], game.evaluate(self.rows, policy, mode))
            for record in report["information_sets"]:
                if record["history"] or record["player"] != 0:
                    continue
                turn, hand = record["public_turn"], record["hand_index"]
                subset = [r for r in self.rows if r[2] == turn and r[0] == hand]
                mass = sum(r[-1] for r in subset)
                self.assertAlmostEqual(record["counterfactual_reach"], mass)
                for action in (0, 1):
                    # Restrict to this original information set and force its
                    # root action, then replay each complete deal separately.
                    def replay(node, row):
                        if not isinstance(node, game.Node):
                            return game.terminal_value(node, row)
                        if node == game.Node():
                            p = float(action)
                        else:
                            p = game.probability(policy, node, row, mode)
                        children = [replay(game.step(node, a), row) for a in game.actions(node)]
                        return (1-p)*children[0] + p*children[1]
                    expected = sum(r[-1]*replay(game.Node(), r) for r in subset) / mass
                    self.assertAlmostEqual(record["conditional_action_values_bb"][action], expected)

    def test_zero_counterfactual_and_zero_own_reach_are_distinct(self):
        policy = game.uniform_policy(self.rows)
        for key in policy:
            if key[0] == 0 and key[2] == "":
                policy[key] = 0.
        report = local.local_gaps(self.rows, policy, "identity")
        zero_cf = [r for r in report["information_sets"] if r["status"] == "zero_counterfactual_reach"]
        self.assertTrue(zero_cf)
        self.assertTrue(all(r["local_gap_bb"] is None and r["conditional_action_values_bb"] is None
                            for r in zero_cf))
        defined = [r for r in report["information_sets"] if r["on_policy_reach"] == 0
                   and r["counterfactual_reach"] > 0]
        self.assertTrue(defined)
        self.assertTrue(all(r["local_gap_bb"] is not None for r in defined))

    def test_missing_and_invalid_policy_rejected(self):
        with self.assertRaisesRegex(ValueError, "coverage"):
            local.local_gaps(self.rows, {}, "identity")
        policy = game.uniform_policy(self.rows)
        policy[next(iter(policy))] = float("nan")
        with self.assertRaisesRegex(ValueError, "probability"):
            local.local_gaps(self.rows, policy, "identity")

    def test_trained_policy_observer_and_global_separation(self):
        report = local.report(4, "combined", 2)
        self.assertEqual(len(report["policy_sha256"]), 64)
        self.assertAlmostEqual(sum(report["global_deviation_gains_bb"]), report["global_nashconv_bb"])
        self.assertTrue(all("private_cards" in r for r in report["information_sets"]))
        self.assertTrue(any(r["second_action_probability"] == 0 for r in report["information_sets"]))


if __name__ == "__main__":
    unittest.main()
