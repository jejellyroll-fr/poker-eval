import unittest
from fractions import Fraction as F

from research.conditional_fold_plo4 import shared_policy, shared_ranges
from research.conditional_fold_plo4.oracle import Row, evaluate


class SharedRangeTests(unittest.TestCase):
    def test_scenario_specific_extrema(self):
        actions = ("fold", "call", "raise_pot")
        rows = [[Row((0,), F(1), (F(0), F(1), F(3)), actions)],
                [Row((0,), F(1), (F(0), F(8), F(2)), actions)]]
        for index, expected in enumerate(((F(1, 2), F(3, 2)), (F(1), F(4)))):
            for maximize, bound in zip((False, True), expected):
                result = shared_policy.solve(rows, F(1, 2), maximize=maximize, objective_index=index)
                self.assertEqual(result["objective_value_bb"], bound)
                proof = shared_ranges.certify(rows, F(1, 2), result["policy"], index, maximize)
                self.assertEqual(proof["bound_bb"], bound)
                self.assertEqual(evaluate(rows[index], result["policy"]), (bound, F(1, 2)))
                self.assertEqual(evaluate(rows[1-index], result["policy"])[1], F(1, 2))
        for index in (-1, 2, True):
            with self.assertRaises(ValueError):
                shared_policy.solve(rows, F(1, 2), objective_index=index)
        with self.assertRaisesRegex(ArithmeticError, "dual bound"):
            shared_ranges.certify(rows, F(1, 2), {(0,): (F(1, 2), F(1, 2), F(0))}, 0, True)

    def test_root_witnesses_satisfy_all_scenarios(self):
        report = shared_ranges.report()
        self.assertEqual(len(report["ranges"]), 2)
        prior, upstream, rows = shared_policy.fixture_scenarios()
        from research.conditional_fold_plo4.joint_reach import forward
        for index, interval in enumerate(report["ranges"]):
            self.assertLessEqual(interval["minimum"]["root_value_bb"], interval["maximum"]["root_value_bb"])
            for side in ("minimum", "maximum"):
                endpoint = interval[side]
                self.assertEqual(endpoint["dual_certificate"]["bound_bb"], endpoint["conditional_value_bb"])
                for scenario, ((check, bet), scenario_rows) in enumerate(zip(upstream, rows)):
                    self.assertEqual(evaluate(scenario_rows, endpoint["policy"])[1], F(4, 5))
                    direct = forward(prior, check, bet, endpoint["policy"])
                    self.assertEqual(direct, endpoint["direct_scenarios"][scenario])
                    if scenario == index:
                        self.assertEqual(direct["root_value_bb"], endpoint["root_value_bb"])


if __name__ == "__main__":
    unittest.main()
