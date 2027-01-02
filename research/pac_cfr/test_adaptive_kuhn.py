from fractions import Fraction as F
import unittest

from research.pac_cfr.adaptive_kuhn import quantize, run


class AdaptiveKuhnTests(unittest.TestCase):
    def test_rounding_and_overflow(self):
        self.assertEqual(quantize([F(1, 2), F(3, 2)], 0, F(1)), [0, 2])
        self.assertIsNone(quantize([F(32768)], 0, F(1)))
        self.assertEqual(quantize([F(1, 3)], 2, F(1)), [F.from_float(1 / 3)])
        self.assertIsNone(quantize([F(10) ** 400], 1, F(1)))

    def test_adaptive_bound_and_payload(self):
        adaptive = run(10)
        baseline = run(10, mode='f64')
        self.assertEqual(adaptive, run(10))
        self.assertEqual(sum(adaptive['tier_commits'].values()), 120)
        self.assertGreater(adaptive['promotions'], 0)
        self.assertLess(adaptive['regret_payload_bytes'], baseline['regret_payload_bytes'])
        for result in (adaptive, baseline):
            self.assertLessEqual(F(result['nashconv']), F(result['nashconv_upper_bound']))
            self.assertLessEqual(F(result['max_block_accumulated_l1_error']),
                                 result['rounds'] * F(result['step_budget']))
        self.assertEqual(baseline['tier_commits']['f64'], 120)
        strict = run(3, step_budget=F(1, 10**12))
        self.assertGreater(strict['tier_commits']['f64'], 0)
        self.assertEqual(strict['modeled_controller_bytes'], 108)
        self.assertEqual(baseline['modeled_controller_bytes'], 0)

    def test_fail_closed(self):
        for args in ((0,), (True,), (101,)):
            with self.assertRaises(ValueError):
                run(*args)
        with self.assertRaisesRegex(ValueError, 'no precision tier'):
            run(2, step_budget=0)
        with self.assertRaises(ValueError):
            run(1, scale=0)

    def test_cumulative_budget_promotes_and_preserves_history(self):
        budget = F(1, 10**7)
        result = run(5, block_budget=budget)
        self.assertEqual(F(result['cumulative_storage_budget']), budget)
        self.assertLessEqual(F(result['max_block_accumulated_l1_error']), budget)
        self.assertGreater(result['cumulative_budget_promotions'], 0)
        self.assertGreater(result['tier_commits']['f64'], 0)
        self.assertLessEqual(F(result['nashconv']), F(result['nashconv_upper_bound']))
        with self.assertRaisesRegex(ValueError, 'no precision tier'):
            run(2, block_budget=0)
        with self.assertRaises(ValueError):
            run(1, block_budget=-1)


if __name__ == '__main__':
    unittest.main()
