import itertools
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import factorial_economic_bounds as bounds


class EconomicBoundsTest(unittest.TestCase):
    def test_vertices_with_wins_losses_and_ties(self):
        masses = {"a": F(1, 2), "b": F(1, 5), "c": F(3, 10)}
        high = {"a": F(9, 20), "b": F(7, 20), "c": F(1, 5)}
        low = {"a": F(1, 4), "b": F(1, 2), "c": F(1, 4)}
        delta = {h: high[h] - low[h] for h in masses}
        signs = {"a": 1, "b": 0, "c": -1}
        pot, bet = F(12), F(6)

        def direct(probabilities):
            def advantage(hand):
                share = F(1 + signs[hand], 2)
                check = pot * share
                fold = pot
                call = check + bet * signs[hand]
                return (1 - probabilities[hand]) * fold + probabilities[hand] * call - check
            return (sum(high[h] * advantage(h) for h in masses)
                    - sum(low[h] * advantage(h) for h in masses))

        # Raw slopes rank a above b, while slopes per unit mass rank b above a.
        slopes = {h: delta[h] * (bet * signs[h] - pot * (1 - signs[h]) / 2) for h in masses}
        self.assertGreater(slopes["a"], slopes["b"])
        self.assertLess(slopes["a"] / masses["a"], slopes["b"] / masses["b"])
        for rate in (F(0), F(1, 8), F(1, 4), F(1, 2), F(3, 4), F(1)):
            vertices = []
            for free in masses:
                others = [h for h in masses if h != free]
                for values in itertools.product((F(0), F(1)), repeat=len(others)):
                    p = dict(zip(others, values))
                    p[free] = (rate - sum(masses[h] * p[h] for h in others)) / masses[free]
                    if 0 <= p[free] <= 1:
                        vertices.append(direct(p))
            self.assertEqual(bounds.economic_bounds(masses, delta, signs, pot, bet, rate),
                             (min(vertices), max(vertices)))

    def test_rejects_invalid_inputs(self):
        with self.assertRaises(ValueError):
            bounds.economic_bounds({"a": F(1)}, {"a": F(1)}, {"a": 1}, 10, 5, F(1, 2))
        with self.assertRaises(ValueError):
            bounds.economic_bounds({"a": F(1)}, {"a": F(0)}, {"a": 1}, 10, 11, F(1, 2))

    def test_frozen_development_report(self):
        fixture = MODULE / "fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
        expected = json.loads((MODULE / "results/factorial-development-economic-bounds-v1.json").read_text())
        report = bounds.build_report(fixture)
        self.assertEqual(report, expected)
        self.assertEqual(len(report["pairs"]), 24)
        for pair in report["pairs"].values():
            self.assertEqual(len(pair["bounds"]), 5)
            for rates in pair["bounds"].values():
                for interval in rates.values():
                    self.assertLessEqual(F(interval["minimum"]), F(interval["maximum"]))
                for endpoint in ("0", "1"):
                    self.assertEqual(rates[endpoint]["minimum"], rates[endpoint]["maximum"])


if __name__ == "__main__":
    unittest.main()
