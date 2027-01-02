import unittest
from fractions import Fraction as F

from research.conditional_fold_plo4 import shared_policy
from research.conditional_fold_plo4.oracle import Row, evaluate, solve_group


class SharedPolicyTests(unittest.TestCase):
    def test_two_independent_equalities_force_mixing(self):
        def rows(weights):
            return tuple(Row((i,), F(w), (F(-5), F(10)), ("fold", "call"))
                         for i, w in enumerate(weights))
        scenarios = [rows((1, 1)), rows((1, 3))]
        for maximize in (True, False):
            result = shared_policy.solve(scenarios, F(1, 2), maximize=maximize)
            self.assertEqual(result["status"], "optimal")
            self.assertEqual(result["policy"], {(0,): (F(1, 2), F(1, 2)),
                                                (1,): (F(1, 2), F(1, 2))})
            self.assertEqual(result["objective_value_bb"], F(5, 2))
            for scenario in scenarios:
                self.assertEqual(evaluate(scenario, result["policy"])[1], F(1, 2))

    def test_single_scenario_matches_independent_solver(self):
        rows = (Row((0,), F(2), (F(-5), F(0), F(9))),
                Row((1,), F(3), (F(-5), F(4), F(-7))))
        for maximize in (True, False):
            for lo, hi in ((F(4, 5), F(4, 5)), (F(1, 4), F(3, 4))):
                actual = shared_policy.solve([rows], lo, hi, maximize)
                expected = solve_group(rows, lo, hi, maximize)
                self.assertEqual(actual["objective_value_bb"], expected["value_bb"])

    def test_zero_mass_and_mismatched_rows(self):
        row = Row((0,), F(1), (F(1), F(2)), ("fold", "call"))
        empty = Row((0,), F(0), row.values, row.actions)
        self.assertEqual(shared_policy.solve([[row], [empty]], F(1, 2))["status"], "abstain")
        no_fold = Row((0,), F(1), (F(1),), ("call",))
        self.assertEqual(shared_policy.solve([[no_fold]], F(1, 2))["status"], "infeasible")
        with self.assertRaisesRegex(ValueError, "must match"):
            shared_policy.solve([[row], [Row((1,), F(1), row.values, row.actions)]], F(1, 2))

    def test_poker_scenarios_replay(self):
        report = shared_policy.report()
        self.assertEqual(report["shared"]["status"], "optimal")
        self.assertTrue(all(r["fold_rate"] == F(4, 5) for r in report["direct_forward"]))
        self.assertLessEqual(report["shared"]["objective_value_bb"],
                             report["separate_optima"][0]["value_bb"])


if __name__ == "__main__":
    unittest.main()
