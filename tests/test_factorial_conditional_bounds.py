import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))

import factorial_conditional_bounds as bounds
from factorial_identifiability import inspect_context

FIXTURE = MODULE / "fixtures/prospective-economic-factorial-v21-physical-generation-6.json"


class ConditionalBoundsTest(unittest.TestCase):
    def test_interval_and_reverse(self):
        self.assertEqual(bounds.interval([Fraction(-1, 3), Fraction(1, 4), Fraction(1, 12)]),
                         {"minimum": "-1/3", "maximum": "1/3"})
        high, low = json.loads(FIXTURE.read_bytes())["contexts"][:2]
        a, b = inspect_context(high), inspect_context(low)
        tv = sum(abs(a["distribution"].get(h, 0) - b["distribution"].get(h, 0))
                 for h in set(a["distribution"]) | set(b["distribution"])) / 2
        result = bounds.conditional_bounds(high, low)
        reverse = bounds.conditional_bounds(low, high)
        self.assertEqual(Fraction(result["total_call_probability_difference"]["maximum"]), tv)
        self.assertEqual(Fraction(result["total_call_probability_difference"]["minimum"]), -tv)
        for kind in bounds.CLASSES:
            self.assertEqual(Fraction(result["call_and_showdown_class_difference"][kind]["minimum"]),
                             -Fraction(reverse["call_and_showdown_class_difference"][kind]["maximum"]))

    def test_frozen_report(self):
        expected = json.loads((MODULE / "results/factorial-conditional-bounds-v1.json").read_text())
        actual = bounds.build_report(FIXTURE)
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual["pairs"]), 72)
        self.assertEqual(len(actual["negative_control_ids"]), 6)


if __name__ == "__main__":
    unittest.main()
