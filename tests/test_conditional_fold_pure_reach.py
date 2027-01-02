from fractions import Fraction as F
import unittest
from unittest.mock import patch

from research.conditional_fold_plo4.pure_reach_oracle import audit, bound, outcomes
from research.conditional_fold_plo4.reach import BOARDS, evaluate_tree


class PureReachOracleTests(unittest.TestCase):
    def test_pure_outcome_uses_joint_board_prior(self):
        policy = {("root", hand): (F(1), F(0)) for hand in range(2)}
        for board in BOARDS:
            for hand in range(2):
                policy["river", board, hand] = (F(0), F(1))
                policy["facing", board, hand] = ((F(1), F(0), F(0)) if board == BOARDS[0]
                                                else (F(0), F(1), F(0)))
        value, mass, rate = evaluate_tree(policy)
        self.assertEqual((mass, rate), (F(7, 20), F(3, 7)))
        self.assertIn((value, mass, mass * rate), outcomes())

    def test_exact_envelope_matches_sequence_lp(self):
        for lower, upper in ((F(4, 5), None), (F(1, 2), F(4, 5)), (F(0), F(1)), (F(1), None)):
            for maximize in (True, False):
                with self.subTest(lower=lower, upper=upper, maximize=maximize):
                    result = audit(lower, upper, maximize)
                    self.assertGreater(result["pure_outcome_count"], 1)
        self.assertEqual(bound(F(4, 5)), F(15))
        self.assertEqual(audit(F(4, 5))["status"], "abstain")
        self.assertEqual(bound(F(4, 5), maximize=False), F(29, 10))

    def test_zero_opponent_bet_is_only_a_closed_bound(self):
        with patch("research.conditional_fold_plo4.reach.BET", (F(0), F(0))):
            result = audit(F(4, 5))
            self.assertEqual(result["status"], "abstain")
            self.assertIsNone(result["fold_rate"])

    def test_positive_mass_floor_matches_independent_envelope(self):
        for lower, upper in ((F(4, 5), None), (F(1, 2), F(4, 5))):
            for floor in (F(1, 20), F(1, 4), F(1)):
                for maximize in (True, False):
                    with self.subTest(lower=lower, floor=floor, maximize=maximize):
                        result = audit(lower, upper, maximize, floor)
                        self.assertEqual(result["status"], "infeasible" if floor == 1 else "optimal")

    def test_invalid_interval(self):
        with self.assertRaises(ValueError):
            bound(F(4, 5), F(1, 5))


if __name__ == "__main__":
    unittest.main()
