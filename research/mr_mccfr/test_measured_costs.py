import math
import unittest

from .measured_costs import measure, profile


class MeasuredCostTests(unittest.TestCase):
    def test_profile_and_comparison(self):
        costs = profile(8, 12, 2)
        self.assertEqual([len(c) for c in costs], [2, 2])
        self.assertTrue(all(math.isfinite(x) and x > 0 for c in costs for x in c))
        result = measure(8, 12, 1)
        self.assertEqual(set(result["samples"]), {"plain", "fixed", "proxy", "measured"})
        for mode in ("proxy", "measured"):
            vectors = result["samples"][mode][0]["probabilities"]
            self.assertEqual(sum(v["draws"] for v in vectors), 12)
            self.assertTrue(all(min(v["p"]) >= .01 and sum(v["p"]) <= 1 for v in vectors))


if __name__ == "__main__":
    unittest.main()
