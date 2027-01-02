import itertools
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import hybrid_shapley_attribution as shapley


class ShapleyTest(unittest.TestCase):
    def test_interactions_match_permutation_average(self):
        values = {s: F(i * i - 2 * i) for i, s in enumerate(shapley.SUBSETS)}
        result = shapley.attribution(values)
        expected = dict.fromkeys("ABC", F(0))
        for order in itertools.permutations("ABC"):
            subset = ""
            for p in order:
                next_subset = "".join(sorted(subset + p))
                expected[p] += (values[next_subset] - values[subset]) / 6
                subset = next_subset
        self.assertEqual(result["shapley"], expected)
        self.assertEqual(sum(expected.values()), values["ABC"] - values[""])
        with self.assertRaises(ValueError):
            shapley.attribution({"": 0})

    def test_frozen_native_bound_matrix(self):
        source = MODULE / "results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json"
        expected = json.loads((MODULE / "results/hybrid-shapley-attribution-v1.json").read_text())
        self.assertEqual(shapley.build_report(source), expected)


if __name__ == "__main__":
    unittest.main()
