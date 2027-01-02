from fractions import Fraction as F
import random
import unittest
from .estimator import estimate, moments, probabilities, regret, summarize

LEVELS = (
    ((F(1), F(2)), (F(2), F(0)), (F(4), F(-1))),
    ((F(-2), F(1)), (F(-1), F(3)), (F(1), F(2))),
    ((F(0), F(-1)), (F(2), F(-2)), (F(0), F(4))),
)
P = (F(1,3), F(1,4))

class Draw:
    def __init__(self, value):
        self.value = value
    def random(self):
        return self.value

class EstimatorTest(unittest.TestCase):
    def test_exact_conditional_mean_variance_and_regret(self):
        result = moments(LEVELS, P)
        self.assertEqual(result["mean"], result["target"])
        samples, weights = [], []
        for i in range(len(LEVELS)):
            for z, prob in ((F(1,6), P[0]), (F(1,2), P[1]), (F(9,10), 1-sum(P))):
                samples.append(estimate(lambda j,l: LEVELS[j][l], i, P, Draw(z)))
                weights.append(prob/len(LEVELS))
        for a in range(2):
            mean = sum(w*s[a] for w,s in zip(weights,samples))
            var = sum(w*(s[a]-mean)**2 for w,s in zip(weights,samples))
            self.assertEqual(mean, result["target"][a])
            self.assertEqual(var, result["variance"][a])
        policy = [F(2,5), F(3,5)]
        expected = regret(result["target"], policy)
        for a in range(2):
            self.assertEqual(sum(w*regret(s,policy)[a] for w,s in zip(weights,samples)), expected[a])

    def test_lazy_levels_and_wrong_correction(self):
        calls = []
        def level(i, l):
            calls.append(l)
            return LEVELS[i][l]
        estimate(level, 0, P, Draw(F(9,10)))
        self.assertEqual(calls, [0])
        calls.clear()
        estimate(level, 0, P, Draw(F(1,2)))
        self.assertEqual(calls, [0,1,2])
        # Omitting the inverse-probability factor fails the exact identity.
        bad = sum(LEVELS[0][0][0] + p*(LEVELS[0][l][0]-LEVELS[0][l-1][0])
                  for l,p in enumerate(P, 1))
        self.assertNotEqual(bad, LEVELS[0][2][0])

    def test_frozen_policy_intervals(self):
        target = float(moments(LEVELS, P)["target"][0])
        # nosemgrep
        rng = random.Random(360)  # nosec B311
        covered = 0
        for _ in range(200):
            samples = [estimate(lambda j,l: LEVELS[j][l], rng.randrange(len(LEVELS)), P, rng)
                       for _ in range(200)]
            mean, variance = summarize(samples)
            covered += abs(float(mean[0])-target) <= 1.96 * (float(variance[0])/200)**0.5
        # Diagnostic for this bounded fixture and fixed seed, not a coverage theorem.
        self.assertGreaterEqual(covered, 175)

    def test_centered_variance_and_integer_means(self):
        rows = [((10**12,), (10**12,), (10**12+i,)) for i in (0, 1)]
        m = moments(rows, (F(1,3), F(1,3)))
        self.assertEqual(m["mean"], [F(2*10**12+1, 2)])
        self.assertGreater(m["variance"][0], 0)
        mean, var = summarize([[1], [2]])
        self.assertEqual(mean, [F(3,2)])
        self.assertEqual(var, [F(1,2)])
        for rows in ([[1, 2], [3]], [[1], [float("nan")]]):
            with self.assertRaises(ValueError):
                summarize(rows)
        with self.assertRaises(ValueError):
            regret([1, 2], [float("nan"), 1])

    def test_invalid_probabilities(self):
        for p in ((0, 0.5), (0.8, 0.4), (float("nan"), 0.1)):
            with self.assertRaises(ValueError):
                probabilities(p)
        with self.assertRaises(ValueError):
            regret([1, 2], [0.2, 0.2])

    def test_invalid_sample_values_and_draws(self):
        for values, draw, message in (
            (((float("nan"),), (1,), (2,)), .9, "base"),
            (((1,), (float("inf"),), (2,)), .5, "correction"),
            (((1,), (2,), (float("nan"),)), .5, "correction"),
            (((1,), (2, 3), (4,)), .5, "shape"),
            (((1,), (2,), (3,)), 1., "draw"),
            (((1,), (2,), (3,)), float("nan"), "draw"),
            (((1e308,), (-1e308,), (1e308,)), .5, "estimate"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                estimate(lambda i, l: values[l], 0, P, Draw(draw))

if __name__ == "__main__":
    unittest.main()
