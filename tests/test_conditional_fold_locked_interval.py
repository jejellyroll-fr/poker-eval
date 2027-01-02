"""Independent bounds for fixed rows combined with a fold interval."""
from fractions import Fraction as F
import unittest

from research.conditional_fold_plo4.locked_interval import report, solve_locked
from research.conditional_fold_plo4.oracle import Row, evaluate
from research.conditional_fold_plo4.weighted import fixture


class LockedIntervalTests(unittest.TestCase):
    def setUp(self):
        # Reversed action order verifies that fold is identified by name.
        self.rows = (Row('a', F(1), (F(9), F(-5), F(3)), ('raise_pot', 'fold', 'call')),
                     Row('b', F(4), (F(45), F(-5), F(15)), ('raise_pot', 'fold', 'call')))
        self.lock = ('a', (F(0), F(2, 5), F(3, 5)))

    def assert_certificate(self, rows, locks, lower, upper, result, maximize):
        certificate = result['optimality_certificate']
        multiplier = certificate['multiplier']
        sign = 1 if maximize else -1
        target = upper if multiplier >= 0 else lower
        fixed = dict(locks)
        mass = sum(row.weight for row in rows)
        signed_bound = multiplier * target * mass
        for row in rows:
            adjusted = [sign * value - multiplier * (action == 'fold')
                        for action, value in zip(row.actions, row.values)]
            if row.key in fixed:
                contribution = sum(p * v for p, v in zip(fixed[row.key], adjusted))
            else:
                contribution = max(adjusted)
            signed_bound += row.weight * contribution
        bound = sign * signed_bound / mass
        self.assertEqual(certificate['bound_kind'], 'upper' if maximize else 'lower')
        self.assertEqual(certificate['bound_bb'], bound)
        self.assertEqual(result['value_bb'], bound)
        self.assertEqual(result['optimization_residual'], 0)
        self.assertEqual(result['feasibility_residual'], 0)
        self.assertEqual(evaluate(rows, result['policy']), (bound, result['fold_rate']))
        self.assertTrue(lower <= result['fold_rate'] <= upper)

    def test_interval_with_free_residual_actions(self):
        result = solve_locked(self.rows, F(7, 10), F(4, 5), [self.lock])
        self.assertEqual(result['status'], 'optimal')
        # Raising dominates calling on b, so the minimum permitted fold
        # maximizes utility. The a lock contributes 2/5 to the fold mass.
        self.assertEqual(result['policy']['b'], (F(9, 40), F(31, 40), F(0)))
        self.assertEqual(evaluate(self.rows, result['policy']), (F(124, 25), F(7, 10)))
        minimum = solve_locked(self.rows, F(7, 10), F(4, 5), [self.lock], maximize=False)
        # Calling is cheaper than raising, but still more valuable than folding.
        # The maximum fold rate minimizes the value.
        self.assertEqual(minimum['policy']['b'], (F(0), F(9, 10), F(1, 10)))
        self.assertEqual(evaluate(self.rows, minimum['policy']), (F(-61, 25), F(4, 5)))
        self.assert_certificate(self.rows, [self.lock], F(7, 10), F(4, 5), result, True)
        self.assert_certificate(self.rows, [self.lock], F(7, 10), F(4, 5), minimum, False)
        self.assertLess(result['optimality_certificate']['multiplier'], 0)
        self.assertGreater(minimum['optimality_certificate']['multiplier'], 0)

    def test_unconstrained_and_fully_locked_certificates(self):
        all_fold = ('b', (F(0), F(1), F(0)))
        for locks, lower, upper in (([], F(0), F(1)),
                                    ([self.lock, all_fold], F(22, 25), F(22, 25))):
            for maximize in (True, False):
                result = solve_locked(self.rows, lower, upper, locks, maximize=maximize)
                self.assert_certificate(self.rows, locks, lower, upper, result, maximize)
                self.assertEqual(result['optimality_certificate']['multiplier'], 0)

    def test_locks_and_infeasibility(self):
        self.assertEqual(solve_locked(self.rows, 0, 1, [self.lock, self.lock])['status'], 'optimal')
        conflict = ('a', (F(1), F(0), F(0)))
        self.assertEqual(solve_locked(self.rows, 0, 1, [self.lock, conflict])['status'], 'infeasible')
        all_fold = ('b', (F(0), F(1), F(0)))
        self.assertEqual(solve_locked(self.rows, 0, F(1, 2), [self.lock, all_fold])['status'], 'infeasible')
        fixed = solve_locked(self.rows, F(22, 25), F(22, 25), [self.lock, all_fold])
        self.assertEqual(fixed['status'], 'optimal')
        with self.assertRaises(ValueError):
            solve_locked(self.rows, 0, 1, [('missing', (1, 0, 0))])
        with self.assertRaises(ValueError):
            solve_locked(self.rows, 0, 1, [('a', (1, 1, 0))])
        with self.assertRaises(ValueError):
            solve_locked(self.rows, F(9, 10), F(1, 2))

    def test_zero_mass_and_missing_fold(self):
        rows = (Row('blocked', F(0), (F(2),), ('call',)),)
        self.assertEqual(solve_locked(rows, 0, 1)['status'], 'abstain')
        rows = (Row('call_only', F(1), (F(2),), ('call',)),)
        self.assertEqual(solve_locked(rows, F(1, 2), 1)['status'], 'infeasible')
        self.assertEqual(solve_locked(rows, 0, 0)['value_bb'], 2)
        for maximize in (True, False):
            result = solve_locked(rows, 0, 0, maximize=maximize)
            self.assert_certificate(rows, [], 0, 0, result, maximize)

    def test_weighted_plo_fixture(self):
        rows = fixture()
        result = report()
        self.assertEqual(result, report())
        for name in ('minimum', 'maximum'):
            solution = result[name]
            self.assertEqual(solution['status'], 'optimal')
            value, rate = evaluate(rows, solution['policy'])
            self.assertEqual(value, solution['value_bb'])
            self.assertTrue(F(3, 4) <= rate <= F(17, 20))
            self.assertEqual(solution['policy'][rows[0].key], (F(4, 5), F(1, 5), F(0)))
        self.assertLessEqual(result['minimum']['value_bb'], result['maximum']['value_bb'])


if __name__ == '__main__':
    unittest.main()
