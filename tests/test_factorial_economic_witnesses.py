import copy
import json
import sys
import unittest
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import factorial_economic_witnesses as witnesses


class EconomicWitnessTest(unittest.TestCase):
    def test_primal_dual_and_tampering(self):
        inputs = ({"a": F(1, 4), "b": F(1, 2), "c": F(1, 4)},
                  {"a": F(1, 2), "b": F(0), "c": F(-1, 2)},
                  {"a": 1, "b": 0, "c": -1})
        for maximize in (False, True):
            witness = witnesses.make_witness(*inputs, F(10), F(5), F(1, 2), maximize)
            witnesses.verify_witness(inputs, F(10), F(5), F(1, 2), maximize, witness)
            altered = copy.deepcopy(witness)
            altered["contrast_chips"] = "999"
            with self.assertRaisesRegex(ValueError, "primal and dual"):
                witnesses.verify_witness(inputs, F(10), F(5), F(1, 2), maximize, altered)
            altered = copy.deepcopy(witness)
            altered["calls"]["unknown"] = "1"
            with self.assertRaisesRegex(ValueError, "unknown"):
                witnesses.verify_witness(inputs, F(10), F(5), F(1, 2), maximize, altered)

    def test_frozen_witnesses(self):
        fixture = MODULE / "fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
        bounds = MODULE / "results/factorial-development-economic-bounds-v1.json"
        expected = json.loads((MODULE / "results/factorial-development-economic-witnesses-v1.json").read_text())
        report = witnesses.build_report(fixture, bounds)
        self.assertEqual(report, expected)
        self.assertEqual(len(report["pairs"]), 24)


if __name__ == "__main__":
    unittest.main()
