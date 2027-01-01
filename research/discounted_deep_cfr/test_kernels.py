import math
import unittest

from research.discounted_deep_cfr.kernels import (
    advantages, baseline_values, bootstrap_target, discount, predictive_strategy,
    regret_match, sampling_policy, strategy_loss_weight,
)


class DiscountedKernelTests(unittest.TestCase):
    def test_control_variate_is_unbiased_and_can_reduce_variance(self):
        strategy = (0.25, 0.75)
        sampling = sampling_policy(strategy, 0.4, True)
        truth = (2.0, -1.0)
        expected = advantages(strategy, truth)
        for baseline in ((0.0, 0.0), (1.5, -0.5), truth):
            estimates = [advantages(strategy, baseline_values(baseline, sampling, i, truth[i]))
                         for i in range(2)]
            mean = [sum(sampling[i] * estimates[i][a] for i in range(2)) for a in range(2)]
            for actual, target in zip(mean, expected):
                self.assertAlmostEqual(actual, target)
            if baseline == truth:
                for estimate in estimates:
                    for actual, target in zip(estimate, expected):
                        self.assertAlmostEqual(actual, target)

    def test_bootstrap_and_prediction_use_clipped_previous_values(self):
        self.assertEqual(discount(1, 2), 0)
        self.assertAlmostEqual(discount(3, 2), 0.8)
        target = bootstrap_target([4, -2, 1], [-1, 2, -2], 3, 2)
        for actual, expected in zip(target, (2.2, 2, -1.2)):
            self.assertAlmostEqual(actual, expected)
        strategy = predictive_strategy([4, -2, 1], [-1, 2, -2], 3, 2)
        self.assertAlmostEqual(strategy[0], 2.2 / 4.2)
        self.assertAlmostEqual(strategy[1], 2 / 4.2)
        self.assertEqual(strategy[2], 0)
        self.assertEqual(regret_match([-1, 0]), (0.5, 0.5))

    def test_validation_and_weights(self):
        self.assertEqual(sampling_policy((0, 1), 0.2, False), (0, 1))
        self.assertTrue(all(p > 0 for p in sampling_policy((0, 1), 0.2, True)))
        self.assertAlmostEqual(strategy_loss_weight(5, 10, 2), 0.25)
        for call in (lambda: sampling_policy([0.1, 0.1], 0.2, True),
                     lambda: baseline_values([1], [1], 0, math.nan),
                     lambda: baseline_values([1, 2], [0, 1], 0, 1),
                     lambda: bootstrap_target([1], [1, 2], 2, 1),
                     lambda: discount(0, 2)):
            with self.assertRaises(ValueError):
                call()

    def test_argmax_fallback_uses_unclipped_values_and_stable_ties(self):
        self.assertEqual(regret_match((-4, -1, -2), "argmax"), (0, 1, 0))
        self.assertEqual(regret_match((0, 0, 0), "argmax"), (1, 0, 0))
        self.assertEqual(regret_match((1, 3), "argmax"), (0.25, 0.75))
        self.assertEqual(predictive_strategy((0, 0), (-3, -1), 2, 2, "argmax"), (0, 1))
        with self.assertRaises(ValueError):
            regret_match((0, 0), "unknown")

    def test_large_finite_regrets_still_form_a_distribution(self):
        self.assertEqual(regret_match((1e308, 1e308, -1e308)), (0.5, 0.5, 0.0))
        self.assertEqual(regret_match((1e308, 5e307)), (2 / 3, 1 / 3))


if __name__ == "__main__":
    unittest.main()
