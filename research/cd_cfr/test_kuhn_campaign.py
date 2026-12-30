import os
from fractions import Fraction as F
import unittest

from .kuhn_campaign import KEYS, counterfactual, global_gap, load_scheduler, run, snapshot_for


class KuhnCampaignTests(unittest.TestCase):
    def test_exact_oracle_controls(self):
        uniform = dict.fromkeys(KEYS, F(1, 2))
        self.assertEqual(global_gap(uniform), F(11, 12))
        equilibrium = dict(uniform)
        for player, history, probabilities in (
            (0, "", (F(1, 3), 0, 1)), (0, "pb", (0, F(2, 3), 1)),
            (1, "p", (F(1, 3), 0, 1)), (1, "b", (0, F(1, 3), 1)),
        ):
            for card, value in enumerate(probabilities):
                equilibrium[player, card, history] = F(value)
        self.assertEqual(global_gap(equilibrium), 0)
        regrets, reach = counterfactual(uniform)
        for key in KEYS:
            self.assertEqual(sum(regrets[key]) / 2, 0)
            self.assertGreaterEqual(reach[key], 0)

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_native_scheduling_and_replay(self):
        lib = load_scheduler(os.environ["PE_CD_CFR_LIBRARY"])
        uniform = run(lib, "uniform", rounds=20)
        scheduled = run(lib, "scheduled", rounds=20)
        stale = run(lib, "stale", rounds=20)
        self.assertEqual(uniform["updates"], 20 * len(KEYS))
        self.assertEqual(scheduled["updates"], 80)
        self.assertEqual(scheduled["best_nashconv"], stale["best_nashconv"])
        self.assertGreater(stale["recertifications"], 0)
        self.assertTrue(all(scheduled["visits"]))
        for result in (uniform, scheduled, stale):
            policy = {(r["player"], r["card"], r["history"]): F(r["bet_probability"])
                      for r in result["best_policy"]}
            self.assertEqual(global_gap(policy), F(result["best_nashconv"]))
            self.assertEqual(snapshot_for(policy, result["best_snapshot"]["policy_version"])
                             .strategy_hash, result["best_snapshot"]["strategy_hash"])
        stopped = run(lib, "scheduled", rounds=100, time_budget=1e-12)
        self.assertEqual(stopped["termination"], "time_budget")
        self.assertEqual(stopped["iterations_completed"], 1)
        self.assertIsNotNone(stopped["best_policy"])


if __name__ == "__main__":
    unittest.main()
