from fractions import Fraction as F
import unittest

from research.conditional_fold_plo4.joint_reach import (
    BOARDS, facing_rows, forward, joint_prior, report)
from research.conditional_fold_plo4.oracle import evaluate, solve_group
from research.conditional_fold_plo4.weighted import fixture
from tests.test_conditional_fold_weighted import dual_bound


class JointReachTests(unittest.TestCase):
    def setUp(self):
        self.prior = joint_prior()
        self.check = {(b, i): F(1) for b, i, j, w, e in self.prior}
        self.bet = {(b, j): F(1) for b, i, j, w, e in self.prior}

    def test_reference_matches_weighted_fixture(self):
        rows = facing_rows(self.prior, self.check, self.bet)
        reference = fixture()
        self.assertEqual(sum(p[3] for p in self.prior), 1)
        self.assertEqual([(r.key, r.weight, r.values) for r in rows],
                         [(r.key, r.weight / 5, r.values) for r in reference])

    def test_private_bet_changes_conditional_equity(self):
        self.bet = {k: F(1, 3) if k[1] == 0 else v for k, v in self.bet.items()}
        rows = facing_rows(self.prior, self.check, self.bet)
        self.assertEqual(rows[0].weight, F(9, 95))
        # The first hand's winning pair is downweighted from 9 to 3.
        self.assertEqual(rows[0].values, (F(-5), F(-5), F(-15)))
        self.assertEqual(rows[1].values, fixture()[1].values)

    def test_pair_forward_matches_conditional_solution_and_dual(self):
        result = report()
        self.assertEqual(result["resolved"]["value_bb"],
                         dual_bound(facing_rows(self.prior, result["check"], result["bet"]), F(4, 5), 50))
        self.assertEqual(result["resolved_forward"],
                         dict(root_value_bb=F(157, 38), facing_mass=F(221, 380), fold_rate=F(4, 5)))
        rows = facing_rows(self.prior, result["check"], result["bet"])
        policy = result["resolved"]["policy"]
        value, rate = evaluate(rows, policy)
        self.assertEqual(rate, result["resolved_forward"]["fold_rate"])
        self.assertEqual(value, result["resolved"]["value_bb"])
        self.assertEqual(result["per_board_forward"]["fold_rate"], F(4, 5))

    def test_unreachable_and_invalid_policies(self):
        zero = dict.fromkeys(self.bet, F(0))
        rows = facing_rows(self.prior, self.check, zero)
        self.assertEqual(solve_group(rows, F(4, 5))["status"], "abstain")
        policy = {r.key: (F(1), F(0), F(0)) for r in rows}
        self.assertIsNone(forward(self.prior, self.check, zero, policy)["fold_rate"])
        with self.assertRaises(ValueError):
            facing_rows(self.prior, {}, self.bet)
        with self.assertRaises(ValueError):
            facing_rows(self.prior, self.check, dict.fromkeys(self.bet, F(2)))
        with self.assertRaises(ValueError):
            forward(self.prior, self.check, zero, {})


if __name__ == "__main__":
    unittest.main()
