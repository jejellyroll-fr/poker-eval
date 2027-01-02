from fractions import Fraction as F
import unittest
from unittest.mock import patch

from research.conditional_fold_plo4.reach import build, evaluate_tree, report, solve
from research.conditional_fold_plo4.oracle import BOARDS


class ConditionalReachTests(unittest.TestCase):
    def test_joint_board_prior_in_flow_and_forward(self):
        keys, _, _, numerator, denominator = build()
        for board, expected in zip(BOARDS, (F(3, 20), F(1, 5))):
            mass = sum(denominator[k] for k in keys
                       if k[0] == "facing" and k[1] == board and k[3] == "fold")
            self.assertEqual(mass, expected)
        policy = {("root", hand): (F(1), F(0)) for hand in range(2)}
        for board in BOARDS:
            for hand in range(2):
                policy["river", board, hand] = (F(0), F(1))
                policy["facing", board, hand] = ((F(1), F(0), F(0)) if board == BOARDS[0]
                                                else (F(0), F(1), F(0)))
        _, mass, rate = evaluate_tree(policy)
        self.assertEqual(mass, F(7, 20))
        self.assertEqual(rate, F(3, 7))
        self.assertEqual(sum(numerator[k] for k in keys if k[0] == "facing" and k[1] == BOARDS[0]), F(3, 20))

    def test_exact_on_path_witnesses(self):
        high = solve(minimum_mass=F(1, 20))
        low = solve(maximize=False, minimum_mass=F(1, 20))
        self.assertEqual((high["value_bb"], high["facing_mass"]), (F(43, 3), F(1, 20)))
        self.assertEqual((low["value_bb"], low["facing_mass"]), (F(29, 10), F(7, 20)))
        for result in (high, low):
            self.assertEqual(evaluate_tree(result["policy"]),
                             (result["value_bb"], result["facing_mass"], F(4, 5)))

    def test_zero_denominator_and_infeasible_floor(self):
        self.assertEqual(solve()["status"], "abstain")
        self.assertEqual(solve(minimum_mass=F(1))["status"], "infeasible")
        with patch("research.conditional_fold_plo4.reach.BET", (F(0), F(0))):
            self.assertEqual(solve()["status"], "abstain")
            self.assertEqual(solve(minimum_mass=F(1, 20))["status"], "infeasible")
        with self.assertRaises(ValueError):
            solve(F(4, 5), F(1, 5))

    def test_reference_weights_do_not_survive_changed_reach(self):
        result = report()
        self.assertEqual(result["reference_fold_rate"], F(4, 5))
        self.assertEqual(result["shifted_reference_fold_rate"], F(88, 95))
        self.assertEqual(result["interval"]["fold_rate"], F(1, 2))


if __name__ == "__main__":
    unittest.main()
