import unittest
from fractions import Fraction as F

from research.pac_cfr.kuhn_regret_certificate import run, sqrt_upper


class KuhnRegretCertificateTests(unittest.TestCase):
    def test_square_root_rounds_outward(self):
        for value in (F(0), F(4), F(1, 3), F(1, 10**30), F(12345, 7)):
            upper = sqrt_upper(value)
            self.assertGreaterEqual(upper * upper, value)
            if value:
                self.assertLess((upper - F(1, 10**9)) ** 2, value)
            else:
                self.assertEqual(upper, 0)
        with self.assertRaises(ValueError):
            sqrt_upper(-1)

    def test_global_bounds_under_feedback_and_storage_errors(self):
        for rounds, epsilon, quantum in ((1, 0, None), (4, 0, None),
                                         (20, "1/100", "1/1000"),
                                         (12, "1/3", "1/4")):
            with self.subTest(rounds=rounds, epsilon=epsilon, quantum=quantum):
                result = run(rounds, epsilon, quantum)
                bounds = list(map(F, result["player_cumulative_regret_bounds"]))
                regrets = list(map(F, result["player_external_regrets"]))
                self.assertTrue(all(max(0, r) <= b for r, b in zip(regrets, bounds)))
                self.assertEqual(F(result["nashconv"]), sum(regrets) / rounds)
                self.assertLessEqual(F(result["nashconv"]), F(result["nashconv_upper_bound"]))

    def test_invalid_inputs(self):
        for args in ((0, 0, None), (101, 0, None), (1, -1, None), (1, 0, 0)):
            with self.assertRaises(ValueError):
                run(*args)


if __name__ == "__main__":
    unittest.main()
