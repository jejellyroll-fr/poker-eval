"""Checks for the optional discounted expert and the shared-feedback bound."""
import copy
import math
import unittest

from research.portfolio_cfr.kuhn import Campaign as Kuhn, Local, dot
from research.portfolio_cfr.plo4 import Campaign as Plo, load_game


class DiscountedExpertTests(unittest.TestCase):
    def test_discount_before_feedback_and_resume(self):
        local = Local("portfolio_hs15", 10, 4.)
        local.regrets[2] = [2., -2.]
        proposed = local.proposals()[2]
        reward = dot(proposed, [0., 2.])
        local.update([0., 2.])
        self.assertAlmostEqual(local.regrets[2][0], 2 * .5 - reward)
        self.assertAlmostEqual(local.regrets[2][1], -2 * .5 + 2 - reward)
        old = copy.deepcopy(local.regrets[2])
        proposed = local.proposals()[2]
        reward = dot(proposed, [1., -1.])
        local.update([1., -1.])
        for i, u in enumerate((1., -1.)):
            exponent = 1 + 3*.2 if old[i] >= 0 else -1 - 2*.2
            power = 2 ** exponent
            self.assertAlmostEqual(local.regrets[2][i], old[i]*power/(power+1) + u-reward)
        self.assertEqual(local.state(), Local.restore(local.state()).state())
        broken = copy.deepcopy(local.state())
        broken["regrets"][1][0] = -1
        with self.assertRaises(ValueError):
            Local.restore(broken)

    def test_reference_bound_on_adaptive_feedback(self):
        local = Local("portfolio_hs15", 300, 2.)
        total, played, reference = [0., 0.], 0., 0.
        for t in range(300):
            policy = local.policy()
            utility = [math.sin(t), 1 - 2*policy[0]]
            total = [a+b for a, b in zip(total, utility)]
            played += dot(policy, utility)
            reference += dot(local.proposals()[0], utility)
            local.update(utility)
        meta = 2 * (math.log(3)/local.eta + local.eta*300/8)
        self.assertLessEqual(reference-played, meta + 1e-8)
        self.assertLessEqual(max(total)-played, math.sqrt(sum(x*x for x in local.regrets[0])) + meta + 1e-8)

    def test_kuhn_and_plo_resume(self):
        game = load_game("a7_dry")
        for campaign, restore in ((Kuhn("portfolio_hs15", 50), Kuhn.restore),
                                  (Plo(game, "portfolio_hs15", 50), lambda snap: Plo.restore(game, snap))):
            for _ in range(17):
                campaign.step()
            resumed = restore(campaign.checkpoint())
            for _ in range(33):
                campaign.step()
                resumed.step()
            self.assertEqual(campaign.checkpoint(), resumed.checkpoint())


if __name__ == "__main__":
    unittest.main()
