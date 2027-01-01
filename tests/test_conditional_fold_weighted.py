"""Independent bounds for the unequal-equity PLO4 control."""
from fractions import Fraction as F
import unittest

from research.conditional_fold_plo4.weighted import BOARDS, compare, fixture
from research.conditional_fold_plo4.oracle import evaluate, solve_group


def dual_bound(rows, target, fold_bonus):
    # For any feasible policy, the bonus contributes exactly bonus * target.
    total = sum(r.weight for r in rows)
    return sum(r.weight * max(q + (fold_bonus if a == "fold" else 0)
                              for a, q in zip(r.actions, r.values))
               for r in rows) / total - fold_bonus * target


class WeightedConditionalFoldTests(unittest.TestCase):
    def test_private_blockers_and_weighted_equity(self):
        rows = fixture()
        self.assertEqual(len(rows), 4)
        self.assertEqual([r.weight for r in rows], [F(15, 19), F(4, 19), F(60, 19), F(16, 19)])
        # Compatible pair weights are 9, 6, 4. The fourth pair shares Tc.
        # On 3d the first hand wins 9/15 of its hidden-opponent mass.
        # On 2c it wins both compatible pairs. The second hand loses on both.
        self.assertEqual([r.values for r in rows],
                         [(-5, 3, 9), (-5, -15, -45), (-5, 15, 45), (-5, -15, -45)])
        self.assertEqual(sum(r.weight for r in rows), 5)

    def test_primal_witnesses_meet_independent_dual_bounds(self):
        rows, target = fixture(), F(4, 5)
        pooled = solve_group(rows, target)
        self.assertEqual(evaluate(rows, pooled["policy"]), (F(5), target))
        self.assertEqual(dual_bound(rows, target, 50), F(5))
        board_values = []
        for board, bonus in zip(BOARDS, (14, 50)):
            group = [r for r in rows if r.key[0] == board]
            result = solve_group(group, target)
            value, rate = evaluate(group, result["policy"])
            self.assertEqual(rate, target)
            self.assertEqual(value, dual_bound(group, target, bonus))
            board_values.append(value)
        self.assertEqual(board_values, [F(-11, 5), F(5)])
        self.assertEqual((board_values[0] + 4 * board_values[1]) / 5, F(89, 25))
        self.assertGreater(pooled["value_bb"], F(89, 25))

    def test_report_is_reproducible(self):
        first, second = compare(), compare()
        self.assertEqual(first, second)
        self.assertEqual(first["per_board_value_and_rate"], (F(89, 25), F(4, 5)))
        self.assertEqual(len(first["fixture_sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
