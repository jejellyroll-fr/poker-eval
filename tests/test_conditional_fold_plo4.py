import unittest
from fractions import Fraction as F
from itertools import product

from research.conditional_fold_plo4.oracle import (
    BOARDS, Row, evaluate, fixed_policy_export, fixture, solve_by_board, solve_group,
)


class ConditionalFoldTests(unittest.TestCase):
    def test_pooled_and_board_targets_are_distinct(self):
        rows = fixture()
        self.assertEqual(len(rows), 4)
        uniform = {r.key: (F(4, 5), F(1, 5), F(0)) for r in rows}
        varied = {r.key: ((F(2, 5), F(3, 5), F(0)) if r.key[0] == BOARDS[0]
                          else (F(9, 10), F(1, 10), F(0))) for r in rows}
        self.assertEqual(evaluate(rows, uniform)[1], F(4, 5))
        self.assertEqual(evaluate(rows, varied)[1], F(4, 5))
        self.assertEqual(evaluate(fixture((1, 1)), varied)[1], F(13, 20))
        for board, expected in zip(BOARDS, (F(2, 5), F(9, 10))):
            self.assertEqual(evaluate([r for r in rows if r.key[0] == board], varied)[1], expected)
        pooled = solve_group(rows, F(4, 5))
        low = solve_group(rows, F(4, 5), maximize=False)
        self.assertEqual(evaluate(rows, pooled["policy"]), (pooled["value_bb"], F(4, 5)))
        self.assertEqual(evaluate(rows, low["policy"]), (low["value_bb"], F(4, 5)))
        boards = solve_by_board(rows, F(4, 5))
        self.assertTrue(all(b["fold_rate"] == F(4, 5) for b in boards.values()))
        per_board_value = (boards[BOARDS[0]]["value_bb"] + 4 * boards[BOARDS[1]]["value_bb"]) / 5
        self.assertLessEqual(low["value_bb"], per_board_value)
        self.assertGreaterEqual(pooled["value_bb"], per_board_value)

    def test_exact_vertices_match_independent_grid_bound(self):
        rows = (Row(("a",), F(1), (F(0), F(10)), ("fold", "call")),
                Row(("b",), F(4), (F(0), F(1)), ("fold", "call")))
        result = solve_group(rows, F(7, 10))
        self.assertEqual(result["value_bb"], F(21, 10))
        self.assertEqual(result["policy"][("b",)], (F(7, 8), F(1, 8)))
        interval = solve_group(rows, F(1, 2), F(4, 5))
        for a, b in product((F(i, 8) for i in range(9)), repeat=2):
            policy = {("a",): (a, 1-a), ("b",): (b, 1-b)}
            value, fold = evaluate(rows, policy)
            if F(1, 2) <= fold <= F(4, 5):
                self.assertLessEqual(value, interval["value_bb"])

    def test_blockers_zero_mass_and_infeasible(self):
        rows = fixture(dead=("Kc",))
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r.key[1] == 1 for r in rows))
        self.assertEqual(solve_group(fixture((0, 0)), F(1, 2))["status"], "abstain")
        no_fold = (Row(("x",), F(1), (F(3),), ("call",)),)
        self.assertEqual(solve_group(no_fold, F(1, 2))["status"], "infeasible")
        self.assertEqual(solve_group(no_fold, 0)["value_bb"], 3)
        with self.assertRaises(ValueError):
            fixture(dead=("3d",))
        with self.assertRaises(ValueError):
            solve_group(rows, F(4, 5), F(1, 5))
        with self.assertRaises(ValueError):
            solve_group((rows[0], rows[0]), 0)
        policy = {r.key: (F(4, 5), F(1, 5), F(0)) for r in rows}
        self.assertEqual(fixed_policy_export("fixed_per_combo", rows, policy), policy)
        for kind in ("pooled", "per_board", "descriptive"):
            with self.assertRaises(ValueError):
                fixed_policy_export(kind, rows, policy)
        with self.assertRaises(ValueError):
            fixed_policy_export("fixed_per_combo", rows, {})

    def test_changed_exposure_recomputes_constraint(self):
        rows = fixture((1, 1))
        old = {r.key: ((F(2, 5), F(3, 5), F(0)) if r.key[0] == BOARDS[0]
                       else (F(9, 10), F(1, 10), F(0))) for r in rows}
        self.assertEqual(evaluate(rows, old)[1], F(13, 20))
        result = solve_group(rows, F(4, 5))
        self.assertEqual(evaluate(rows, result["policy"])[1], F(4, 5))


if __name__ == "__main__":
    unittest.main()
