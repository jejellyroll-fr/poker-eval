import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import factorial_economic_bounds as bounds
import factorial_shared_size_response as shared


class SharedSizeResponseTest(unittest.TestCase):
    def test_mean_matches_vertex_enumeration(self):
        inputs = ({"a": F(1, 4), "b": F(1, 2), "c": F(1, 4)},
                  {"a": F(1, 2), "b": F(0), "c": F(-1, 2)},
                  {"a": 1, "b": 0, "c": -1})
        sizes = (F(1, 4), F(1))
        independent = {}
        for size in sizes:
            lo, hi = bounds.economic_bounds(*inputs, F(10), 10 * size, F(1, 2))
            independent[str(size)] = {"minimum": lo, "maximum": hi}
        report = shared.shared_endpoints(inputs, F(10), sizes, independent)
        # Vertices of the probability box intersected by the rate constraint
        # have at most one fractional call probability.
        values = []
        masses = inputs[0]
        for pivot in masses:
            others = [h for h in masses if h != pivot]
            for mask in range(1 << len(others)):
                calls = {h: F((mask >> i) & 1) for i, h in enumerate(others)}
                calls[pivot] = (F(1, 2) - sum(masses[h] * p for h, p in calls.items())) / masses[pivot]
                if 0 <= calls[pivot] <= 1:
                    values.append(sum(shared.evaluate(inputs, F(10), 10 * s, calls)[0]
                                      for s in sizes) / len(sizes))
        self.assertEqual(F(report["minimum"]["mean_contrast_chips"]), min(values))
        self.assertEqual(F(report["maximum"]["mean_contrast_chips"]), max(values))
        with self.assertRaisesRegex(ValueError, "invalid sizes"):
            shared.shared_endpoints(inputs, F(10), (F(1), F(1)), independent)

    def test_frozen_development_report(self):
        fixture = MODULE / "fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
        result = MODULE / "results/factorial-development-shared-size-response-v1.json"
        report = shared.build_report(fixture, MODULE / "results/factorial-development-economic-bounds-v1.json")
        self.assertEqual(report, json.loads(result.read_text()))
        self.assertEqual(len(report["pairs"]), 24)


if __name__ == "__main__":
    unittest.main()
