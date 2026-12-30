import os
from fractions import Fraction as F
import unittest

from .kuhn_campaign import KEYS, counterfactual, global_gap, load_scheduler, run, snapshot_for
from .kuhn_ablations import summarize


class KuhnCampaignTests(unittest.TestCase):
    def test_summary_preserves_censoring(self):
        row = {"total_seconds": 4, "seconds": {"certification": 1, "scheduling": 2},
               "best_nashconv": "1/10", "targets": {"1/10": {"first_checkpoint": {"seconds": 3}}}}
        censored = {**row, "targets": {"1/10": {"first_checkpoint": None}}}
        self.assertEqual(summarize([row, censored])["targets"]["1/10"],
                         {"hits": 1, "runs": 2, "median_seconds": None})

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
        for options in ({"priority_model": "flat"}, {"priority_model": "inverted"},
                        {"minimum_visits": 3}, {"max_wait_epochs": 2}, {"interval": 1}):
            result = run(lib, "scheduled", rounds=12, **options)
            policy = {(r["player"], r["card"], r["history"]): F(r["bet_probability"])
                      for r in result["best_policy"]}
            self.assertEqual(global_gap(policy), F(result["best_nashconv"]))
            self.assertTrue(all(result["visits"]))
        for options in ({"priority_model": "bad"}, {"minimum_visits": 0}, {"max_wait_epochs": 0}):
            with self.assertRaises(ValueError):
                run(lib, "scheduled", **options)


if __name__ == "__main__":
    unittest.main()
