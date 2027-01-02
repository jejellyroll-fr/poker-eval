from copy import deepcopy
from fractions import Fraction as F
import json
from pathlib import Path
import unittest

from research.conditional_fold_plo4 import shared_interval as interval
from research.conditional_fold_plo4.oracle import Row
from research.conditional_fold_plo4.profile_comparison import serial
from research.conditional_fold_plo4.shared_policy import solve


class SharedIntervalTests(unittest.TestCase):
    def test_exact_extrema_and_multiplier_signs(self):
        rows = [(Row((0,), F(1), (F(-5), F(1), F(7))),)]
        for maximize, expected, side in ((True, F(4), "lower"), (False, F(-7, 2), "upper")):
            result = solve(rows, F(1, 4), F(3, 4), maximize)
            certificate = interval.certify(rows, F(1, 4), F(3, 4), result["policy"], 0, maximize)
            self.assertEqual(result["objective_value_bb"], expected)
            self.assertEqual(interval.verify(rows, F(1, 4), F(3, 4), result["policy"], 0,
                                             maximize, certificate), expected)
            self.assertEqual(certificate["multipliers"][0]["side"], side)
            changed = deepcopy(certificate)
            changed["multipliers"][0]["value"] = -1
            with self.assertRaisesRegex(ValueError, "multiplier"):
                interval.verify(rows, F(1, 4), F(3, 4), result["policy"], 0, maximize, changed)

    def test_shared_constraints_and_interior(self):
        def scenario(weights):
            return tuple(Row((i,), F(w), (F(-5), F(v)), ("fold", "call"))
                         for i, (w, v) in enumerate(zip(weights, (8, -2))))
        scenarios = [scenario((1, 1)), scenario((1, 3))]
        for lo, hi in ((F(1, 4), F(1, 2)), (F(1, 2), F(1, 2)), (F(0), F(1))):
            for index in range(2):
                for maximize in (False, True):
                    result = solve(scenarios, lo, hi, maximize, objective_index=index)
                    certificate = interval.certify(scenarios, lo, hi, result["policy"], index, maximize)
                    self.assertEqual(interval.verify(scenarios, lo, hi, result["policy"], index,
                                                     maximize, certificate), result["objective_value_bb"])
        zero = [(Row((0,), F(0), (F(0),), ("fold",)),)]
        with self.assertRaisesRegex(ValueError, "abstain"):
            interval.certify(zero, 0, 1, {(0,): (1,)})

    def test_rejects_nonoptimal_and_infeasible_witnesses(self):
        rows = [(Row((0,), F(1), (F(-5), F(1), F(7))),)]
        with self.assertRaisesRegex(ValueError, "infeasible"):
            interval.certify(rows, F(1, 4), F(3, 4), {(0,): (1, 0, 0)})
        with self.assertRaisesRegex(ArithmeticError, "dual bound"):
            interval.certify(rows, F(1, 4), F(3, 4), {(0,): (F(1, 2), F(1, 2), 0)})

    def test_poker_fixture_and_recorded_report(self):
        report = interval.report()
        self.assertEqual(len(report["ranges"]), 2)
        for bounds in report["ranges"]:
            self.assertLessEqual(bounds["minimum"]["root_value_bb"], bounds["maximum"]["root_value_bb"])
            for side in ("minimum", "maximum"):
                for replay in bounds[side]["direct_scenarios"]:
                    self.assertTrue(report["lower"] <= replay["fold_rate"] <= report["upper"])
        recorded = Path(__file__).resolve().parents[1] / "research/conditional_fold_plo4/shared_interval_v1.json"
        self.assertEqual(json.loads(recorded.read_text()), serial(report))


if __name__ == "__main__":
    unittest.main()
