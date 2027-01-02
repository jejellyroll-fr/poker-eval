import itertools
import json
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import factorial_feature_bounds as bounds
from factorial_identifiability import inspect_context, rank

FIXTURE = MODULE / "fixtures/prospective-economic-factorial-v21-physical-generation-6.json"


class FactorialFeatureBoundsTests(unittest.TestCase):
    def test_bounds_match_exhaustive_binary_responses(self):
        contexts = json.loads(FIXTURE.read_bytes())["contexts"]
        high, low = contexts[:2]
        a, b = inspect_context(high), inspect_context(low)
        hands = [hand for hand in a["opponent"] if
                 bool(set(hand) & set(a["hero"])) != bool(set(hand) & set(b["hero"]))]
        self.assertLessEqual(len(hands), 12)
        total = sum(a["opponent"].values())
        values = {kind: [] for kind in bounds.CLASSES}
        for choices in itertools.product((0, 1), repeat=len(hands)):
            delta = {kind: Fraction(0) for kind in bounds.CLASSES}
            for hand, call in zip(hands, choices):
                r = rank(hand, a["board"])
                kind = "weaker" if r < a["rank"] else "stronger" if r > a["rank"] else "tie"
                removed = int(bool(set(hand) & set(a["hero"]))) - int(bool(set(hand) & set(b["hero"])))
                delta[kind] += removed * a["opponent"][hand] * call / total
            for kind in values:
                values[kind].append(delta[kind])
        result = bounds.response_bounds(high, low)
        reverse = bounds.response_bounds(low, high)
        for kind in values:
            self.assertEqual(Fraction(result[kind]["minimum"]), min(values[kind]))
            self.assertEqual(Fraction(result[kind]["maximum"]), max(values[kind]))
            self.assertEqual(Fraction(reverse[kind]["minimum"]), -max(values[kind]))
            self.assertEqual(Fraction(reverse[kind]["maximum"]), -min(values[kind]))

    def test_frozen_report_and_digest_gate(self):
        expected = json.loads((MODULE / "results/factorial-feature-bounds-v1/report.json").read_text())
        actual = bounds.build_report(FIXTURE)
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual["pairs"]), 72)
        self.assertEqual(len(actual["negative_control_ids"]), 6)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "changed.json"
            path.write_bytes(FIXTURE.read_bytes() + b" ")
            with self.assertRaises(ValueError):
                bounds.build_report(path)


if __name__ == "__main__":
    unittest.main()
