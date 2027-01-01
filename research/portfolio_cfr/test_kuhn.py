import copy
from fractions import Fraction
import math
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from research.portfolio_cfr.kuhn import (Campaign, Local, KEYS, dot, equal_time, gap, run, traverse)
from unittest.mock import patch
from research.cd_cfr import kuhn_campaign as reference

class PortfolioTest(unittest.TestCase):
    def test_invalid_benchmark_budgets_fail_before_solving(self):
        with patch("research.portfolio_cfr.kuhn.Campaign", side_effect=AssertionError):
            for target, interval in ((float("nan"), 1), (float("inf"), 1), (0., 1),
                                     (.1, 0), (.1, 1.5), (.1, True)):
                with self.subTest(target=target, interval=interval), self.assertRaises(ValueError):
                    run("portfolio", 10, 1., 1., target, interval)
            for seconds in (0, -1, float("nan"), float("inf"), True):
                with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                    equal_time("portfolio", 10, 1., 1., seconds)

    def test_shared_feedback_and_bound(self):
        horizon = 300
        local = Local("portfolio", horizon, 4.)
        # nosemgrep
        rng = random.Random(21)  # nosec B311
        action_total = [0., 0.]
        played_total = reference_total = 0.
        for t in range(horizon):
            played = local.policy()
            ref = local.proposals()[0]
            # Adaptive adversary observes the played policy.
            u = [rng.uniform(-1, 1), 2*played[0]-1]
            for a in range(2):
                action_total[a] += u[a]
            played_total += dot(played, u)
            reference_total += dot(ref, u)
            local.update(u)
        regret = max(action_total)-played_total
        ref_regret = max(action_total)-reference_total
        meta_bound = 4*(math.log(2)/local.eta + local.eta*horizon/8)
        rm_bound = math.sqrt(sum(x*x for x in local.regrets[0])) + 1e-8
        self.assertLessEqual(ref_regret, rm_bound)
        self.assertLessEqual(regret, ref_regret + meta_bound + 1e-8)
        self.assertLessEqual(regret, rm_bound + meta_bound + 1e-8)

    def test_updates_recenter_for_each_expert(self):
        x = Local("portfolio", 10, 4.)
        x.update([0., 2.])
        self.assertEqual(x.regrets, [[-1., 1.], [0., 1.]])
        x.regrets[0] = [3., 1.]
        x.regrets[1] = [0., 2.]
        x.update([2., -2.])
        self.assertEqual(x.regrets, [[4., -2.], [4., 2.]])

    def test_shared_traversal_matches_independent_reference(self):
        c = Campaign("portfolio", 200)
        for _ in range(8):
            c.step()
        policy = {k: c.locals[k].policy() for k in KEYS}
        values, reach = traverse(policy, 1., 1.)
        delta, ref_reach = reference.counterfactual({k: Fraction(p[1]) for k,p in policy.items()})
        for k in KEYS:
            center = dot(policy[k], values[k])
            for a in range(2):
                self.assertAlmostEqual(values[k][a]-center, float(delta[k][a]), places=12)
            self.assertAlmostEqual(reach[k], float(ref_reach[k]), places=12)
        self.assertAlmostEqual(gap(policy, 1., 1.), float(reference.global_gap(
            {k: Fraction(p[1]) for k,p in policy.items()})), places=12)

    def test_checkpoint_exact_resume_and_reject_tampering(self):
        for mode in ("rm", "rmplus", "portfolio"):
            c = Campaign(mode, 500)
            for _ in range(73):
                c.step()
            snap = c.checkpoint()
            resumed = Campaign.restore(snap)
            for _ in range(50):
                c.step()
                resumed.step()
            self.assertEqual(c.checkpoint(), resumed.checkpoint())
            bad = copy.deepcopy(snap)
            bad["body"]["bet"] = 2.
            with self.assertRaises(ValueError):
                Campaign.restore(bad)

    def test_weights_zero_reach_and_numeric_limits(self):
        x = Local("portfolio", 10, 1.)
        x.log_weights = [0., -math.log(3)]
        self.assertAlmostEqual(x.weights()[0], .75)
        x.regrets = [[1., 0.], [0., 1.]]
        old = copy.deepcopy(x.regrets)
        x.update([0., 0.])
        self.assertEqual(x.regrets, old)
        tiny = Local("rm", 1, 1e-15)
        with self.assertRaises(ValueError):
            tiny.update([0., 2e-15])
        with self.assertRaises(ValueError):
            Campaign("rm", 1, 1e308, 1e308)

    def test_quality_and_invalid_feedback(self):
        c = Campaign("portfolio", 1000)
        for _ in range(1000):
            c.step()
        self.assertLess(gap(c.frozen(), 1., 1.), 0.02)
        x = Local("portfolio", 2, 1.)
        for u in ([0., 2.], [float("nan"), 0.], [0.]):
            with self.assertRaises(ValueError):
                x.update(u)
        self.assertEqual(x.rounds, 0)
        with self.assertRaises(ValueError):
            Local("portfolio", 0, 1.)

if __name__ == "__main__":
    unittest.main()
