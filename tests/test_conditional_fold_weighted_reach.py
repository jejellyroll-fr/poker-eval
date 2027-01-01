"""Exact forward checks for weighted PLO4 upstream sensitivity."""
from dataclasses import replace
from fractions import Fraction as F
import unittest

from research.conditional_fold_plo4.oracle import evaluate, solve_group
from research.conditional_fold_plo4.weighted import BOARDS, fixture
from research.conditional_fold_plo4.weighted_reach import facing_rows, forward, report
from tests.test_conditional_fold_weighted import dual_bound


class WeightedReachTests(unittest.TestCase):
    def test_upstream_shift_changes_feasibility_and_resolve(self):
        models = report()["models"]
        self.assertEqual(models["reference"]["reference_witness"],
                         dict(root_value_bb=F(5), facing_mass=F(1), fold_rate=F(4, 5)))
        shifted = models["shifted"]
        self.assertEqual(shifted["reference_witness"],
                         dict(root_value_bb=F(107, 19), facing_mass=F(17, 20), fold_rate=F(13, 17)))
        self.assertEqual(shifted["resolved_witness"],
                         dict(root_value_bb=F(157, 38), facing_mass=F(17, 20), fold_rate=F(4, 5)))
        rows = facing_rows(fixture(), shifted["check"], shifted["opponent_bet"])
        solution = solve_group(rows, F(4, 5))
        self.assertEqual(solution["value_bb"], dual_bound(rows, F(4, 5), 50))
        self.assertEqual(solution["value_bb"], 5)

    def test_duplicate_or_negative_prior_cannot_distort_exposure(self):
        rows = fixture()
        policy = solve_group(rows, F(4, 5))["policy"]
        check = dict.fromkeys((r.key for r in rows), F(1))
        bet = dict.fromkeys(BOARDS, F(1))
        for invalid in (rows + (rows[0],), (replace(rows[0], weight=F(-1)), *rows[1:]),
                        (replace(rows[0], actions=("a", "b", "c", "d"), values=(0, 0, 0, 0)), *rows[1:])):
            with self.subTest(rows=invalid):
                with self.assertRaisesRegex(ValueError, "invalid"):
                    facing_rows(invalid, check, bet)
                with self.assertRaisesRegex(ValueError, "invalid"):
                    evaluate(invalid, policy)
                with self.assertRaisesRegex(ValueError, "invalid"):
                    solve_group(invalid, F(4, 5))

    def test_zero_facing_mass_abstains_and_checks_probabilities(self):
        rows = fixture()
        policy = solve_group(rows, F(4, 5))["policy"]
        check = dict.fromkeys((r.key for r in rows), F(1))
        bet = dict.fromkeys(BOARDS, F(0))
        result = forward(rows, check, bet, policy)
        self.assertIsNone(result["fold_rate"])
        self.assertEqual(result["facing_mass"], 0)
        self.assertEqual(solve_group(facing_rows(rows, check, bet), F(4, 5))["status"], "abstain")
        with self.assertRaises(ValueError):
            facing_rows(rows, {}, bet)
        with self.assertRaises(ValueError):
            facing_rows(rows, check, dict.fromkeys(BOARDS, F(2)))


if __name__ == "__main__":
    unittest.main()
