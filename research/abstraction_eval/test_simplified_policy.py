import unittest

from research.abstraction_eval import simplified_policy as simple
from research.abstraction_eval import plo_river_lift as river


class SimplifiedPolicyTest(unittest.TestCase):
    def test_rules_coverage_and_precedence(self):
        levels = [[0., 1.], [0., 1.]]
        baseline = [{(n, h): .25 for n in river.NODES[p] for h in range(2)} for p in (0, 1)]
        rules = [{"node": "open0", "min": 0., "max": 1., "probability": 1.},
                 {"node": "open0", "min": 1., "max": 1., "probability": 0.}]
        with self.assertRaisesRegex(ValueError, "overlapping"):
            simple.compile_rules(rules, levels, baseline)
        with self.assertRaisesRegex(ValueError, "uncovered"):
            simple.compile_rules(rules[:1], levels, baseline)
        profile, counts = simple.compile_rules(rules, levels, baseline, "first", "baseline")
        self.assertEqual(profile[0]["open0", 1], 1.)
        self.assertEqual(profile[1]["after1", 0], .25)
        self.assertEqual(counts, {"matched": 2, "overlap": 1, "fallback": 6})
        with self.assertRaisesRegex(ValueError, "invalid rule"):
            simple.compile_rules([dict(rules[0], probability=float("nan"))], levels, baseline)

    def test_local_losses_on_single_deal(self):
        policy = [{(n, 0): 0. for n in river.NODES[p]} for p in (0, 1)]
        rows = {(r["player"], r["node"]): r for r in simple.local_losses([(0, 0, 1., 1.)], policy)}
        self.assertEqual(rows[0, "open0"]["reach"], 1.)
        self.assertEqual(rows[0, "open0"]["action_ev_bb"], [5., 5.])
        self.assertIsNone(rows[0, "facing0"]["local_loss_bb"])
        self.assertIsNone(rows[1, "facing1"]["action_ev_bb"])
        self.assertEqual(rows[1, "after1"]["reach_weighted_loss_bb"], 10.)

    def test_paired_original_game_reports(self):
        for size in (4, 5, 6):
            with self.subTest(size=size):
                result = simple.evaluate(size, simple.example_rules())
                baseline, simplified = result["policies"]
                self.assertLess(baseline["nashconv_bb"], 1e-8)
                self.assertGreater(simplified["nashconv_bb"], 0.)
                self.assertEqual(result["coverage"], {"matched": 12, "overlap": 0, "fallback": 0})
                for policy in result["policies"]:
                    self.assertEqual(len(policy["local_actions"]), 12)
                    self.assertEqual(len(policy["counterfactual_actions"]), 12)
                    for witness, gain in zip(policy["best_response_witnesses"], policy["deviation_gains_bb"]):
                        self.assertAlmostEqual(witness["gain_bb"], gain)
                        self.assertEqual(len(witness["rows"]), 6)
                    self.assertTrue(all(r["reach_weighted_loss_bb"] >= 0 for r in policy["local_actions"]))

    def test_counterfactual_reach_includes_own_off_path_decisions(self):
        policy = [{(n, 0): 0. for n in river.NODES[p]} for p in (0, 1)]
        policy[0]["open0", 0] = 1.  # P0 always bets, so facing0 is unreachable.
        policy[1]["after1", 0] = 1.  # P1 bets if P0 checks.
        deals = [(0, 0, 1., 1.)]
        ordinary = {(r["player"], r["node"]): r for r in simple.local_losses(deals, policy)}
        counterfactual = {(r["player"], r["node"]): r for r in simple.counterfactual_losses(deals, policy)}
        self.assertIsNone(ordinary[0, "facing0"]["action_ev_bb"])
        self.assertEqual(counterfactual[0, "facing0"]["counterfactual_reach"], 1.)
        self.assertEqual(counterfactual[0, "facing0"]["action_ev_bb"], [-5., 15.])
        self.assertEqual(counterfactual[0, "facing0"]["weighted_loss_bb"], 20.)


if __name__ == "__main__":
    unittest.main()
