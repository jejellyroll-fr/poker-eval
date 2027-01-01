import os
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
import unittest
from unittest.mock import patch

from research.conditional_fold_plo4.oracle import BOARDS, evaluate, fixture
from research.conditional_fold_plo4.profile_comparison import compare
from research.conditional_fold_plo4.impact import impact
from research.population_calibration.root_impact_campaign import run_campaign


class ProfileComparisonTests(unittest.TestCase):
    def test_exact_witnesses_and_shift(self):
        c = compare()
        rows = fixture()
        self.assertEqual(len(rows), 4)
        self.assertEqual(c["target"], F(4, 5))
        self.assertEqual(evaluate(rows, c["fixed_policy"]), (F(-1), F(4, 5)))
        self.assertEqual(evaluate(rows, c["per_board_policy"]), (F(5), F(4, 5)))
        for key, value in (("pooled_max", F(5)), ("pooled_min", F(-1))):
            self.assertEqual(evaluate(rows, c[key]["policy"]), (value, F(4, 5)))
        shifted = tuple(replace(r, weight=r.weight * (F(1, 4) if r.key[0] == BOARDS[0] else 1))
                        for r in rows)
        self.assertEqual(evaluate(shifted, c["pooled_max"]["policy"]), (F(-35, 17), F(16, 17)))
        self.assertEqual(evaluate(shifted, c["shifted_pooled_max"]["policy"]), (F(5), F(4, 5)))
        for board in BOARDS:
            group = [r for r in rows if r.key[0] == board]
            self.assertEqual(evaluate(group, c["per_board_policy"])[1], F(4, 5))

    @unittest.skipUnless(os.environ.get("PE_POPULATION_ROBUST"), "native #558 evaluator not supplied")
    def test_native_paired_impact(self):
        result = impact(Path(os.environ["PE_POPULATION_ROBUST"]))["models"]
        self.assertAlmostEqual(result["nominal"]["paired_delta_bb"], 6)
        self.assertAlmostEqual(result["shifted"]["paired_delta_bb"], float(F(-18, 17)))
        self.assertEqual(result["shifted"]["candidate_fold_rate"], "16/17")

    @unittest.skipUnless(os.environ.get("PE_POPULATION_ROBUST"), "native #558 evaluator not supplied")
    def test_native_regression_is_detected(self):
        def incorrect_native_result(path, evaluator):
            report = run_campaign(path, evaluator)
            report["baseline"]["nominal_root_ev"] += 1
            return report

        with patch("research.conditional_fold_plo4.impact.run_campaign",
                   side_effect=incorrect_native_result):
            with self.assertRaisesRegex(ArithmeticError, "exact witness replay disagree"):
                impact(Path(os.environ["PE_POPULATION_ROBUST"]))
