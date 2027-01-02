import itertools
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import factorial_response_frontier as frontier


def interpolate(points, rate):
    for left, right in zip(points, points[1:]):
        x, y = F(left["call_rate"]), F(left["difference"])
        xx, yy = F(right["call_rate"]), F(right["difference"])
        if x <= rate <= xx:
            return y + (rate - x) * (yy - y) / (xx - x)
    raise ValueError("rate outside frontier")


class ResponseFrontierTest(unittest.TestCase):
    def test_exact_bounds_against_vertices(self):
        opponent = {"a": F(1), "b": F(2), "c": F(1)}
        common = {"rank": (1,), "board": ("x",), "opponent": opponent}
        high = dict(common, distribution={"a": F(1, 3), "b": F(2, 3)})
        low = dict(common, distribution={"b": F(2, 3), "c": F(1, 3)})
        with patch.object(frontier, "inspect_context", side_effect=[high, low]):
            result = frontier.frontier({}, {})
        masses = [F(1, 4), F(1, 2), F(1, 4)]
        deltas = [F(1, 3), F(0), -F(1, 3)]
        for rate in (F(0), F(1, 8), F(1, 2), F(3, 4), F(1)):
            values = []
            for free in range(3):
                others = [i for i in range(3) if i != free]
                for fixed in itertools.product((F(0), F(1)), repeat=2):
                    p = dict(zip(others, fixed))
                    p[free] = (rate - sum(masses[i] * p[i] for i in others)) / masses[free]
                    if 0 <= p[free] <= 1:
                        values.append(sum(deltas[i] * p[i] for i in range(3)))
            self.assertEqual(interpolate(result["minimum"], rate), min(values))
            self.assertEqual(interpolate(result["maximum"], rate), max(values))

    def test_frozen_fixture(self):
        fixture = MODULE / "fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
        expected = json.loads((MODULE / "results/factorial-response-frontier-v1.json").read_text())
        result = frontier.build_report(fixture)
        self.assertEqual(result, expected)
        self.assertEqual(len(result["pairs"]), 72)
        self.assertEqual(len(result["negative_control_ids"]), 6)
        for pair in result["pairs"].values():
            for rate in (F(0), F(1, 2), F(1)):
                self.assertLessEqual(interpolate(pair["minimum"], rate),
                                     interpolate(pair["maximum"], rate))


if __name__ == "__main__":
    unittest.main()
