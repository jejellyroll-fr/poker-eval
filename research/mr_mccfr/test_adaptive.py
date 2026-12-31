"""Conditional unbiasedness and deterministic allocation replay."""
from fractions import Fraction as F
import json
import random
import unittest
from .adaptive import Allocator
from .estimator import estimate
from .test_estimator import LEVELS, Draw


class AdaptiveTests(unittest.TestCase):
    def test_past_only_conditional_mean(self):
        a = Allocator(block=3)
        for t in range(12):
            p = a.probabilities()
            self.assertAlmostEqual(sum(p), .6)
            # Integrate the correction choice for each fixed current deal.
            for row in LEVELS:
                samples = [Allocator.restore(a.state()).sample(
                            lambda j,l: row[l], 0, Draw(z))[0]
                           for z in (p[0]/2, p[0]+p[1]/2, (1+sum(p))/2)]
                for k in range(2):
                    self.assertAlmostEqual(sum(w*s[k] for w,s in
                        zip((p[0], p[1], 1-sum(p)), samples)), float(row[2][k]))
            a.sample(lambda j,l: LEVELS[j][l], t % 3, random.Random(t))

    def test_checkpoint_and_block_freeze(self):
        a = Allocator(block=4)
        rng = random.Random(360)
        level = lambda j,l: LEVELS[j][l]
        initial = a.probabilities()
        a.sample(level, 0, rng)
        self.assertEqual(a.probabilities(), initial)
        b = Allocator.restore(json.loads(json.dumps(a.state())))
        state = rng.getstate()
        rng2 = random.Random()
        rng2.setstate(state)
        for i in range(20):
            self.assertEqual(a.sample(level, i % 3, rng), b.sample(level, i % 3, rng2))
        self.assertEqual(a.state(), b.state())
        bad = a.state()
        bad["position"] = 100
        with self.assertRaises(ValueError):
            Allocator.restore(bad)

    def test_validation(self):
        for kw in ({"floor": 0}, {"budget": .01}, {"costs": (1, 0)}, {"block": 0}):
            with self.assertRaises(ValueError):
                Allocator(**kw)


if __name__ == "__main__":
    unittest.main()
