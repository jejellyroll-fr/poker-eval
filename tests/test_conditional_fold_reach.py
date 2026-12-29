from fractions import Fraction as F
import unittest
from unittest.mock import patch

from research.conditional_fold_plo4.reach import evaluate_tree, report, solve


class ConditionalReachTests(unittest.TestCase):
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
