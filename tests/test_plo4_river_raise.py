import unittest
from unittest.mock import patch

from research.node_lock_wave1.plo4 import Betting, shares, FLOP
from research.node_lock_wave1.plo4_river_raise import betting_tree, solve
from research.node_lock_wave1.plo4_river_verify import evaluate
from research.node_lock_wave1.plo4_full_modes import FullGame


class RiverRaiseTest(unittest.TestCase):
    def test_pot_limit_raise_and_terminal_payoff(self):
        state = Betting()
        for action in ("check",) * 5 + ("bet_pot",):
            state = state.apply(action)
        self.assertEqual(state.street, 2)
        self.assertEqual(state.pot, 20)
        self.assertEqual(state.actions()["call"], 10)
        # Call 10, then raise the resulting pot of 30.
        self.assertEqual(state.actions()["raise_pot"], 40)
        raised = state.apply("raise_pot")
        self.assertEqual(raised.pot, 60)
        self.assertEqual(raised.actions(), {"fold": 0, "call": 30})
        terminal = raised.apply("call")
        self.assertEqual(terminal.pot, 90)
        self.assertEqual(terminal.payoff(1), (45, -45))
        self.assertEqual(terminal.payoff(0.5), (0, 0))

    def test_tree_declares_raise_only_on_river(self):
        seen = []

        def visit(node):
            if node[0] == "terminal":
                return
            _, _, street, history, actions, children = node
            if "raise_pot" in actions:
                self.assertEqual(street, 2)
                seen.append(history)
            for child in children:
                visit(child)

        visit(betting_tree())
        self.assertIn(("check",) * 5 + ("bet_pot",), seen)

    def test_independent_lp_and_frozen_response(self):
        result = solve()
        self.assertEqual(result["ordered_deals"], 16)
        self.assertEqual(result["fixture_sha256"],
                         "3b5cd5b7222f7fcd5d71edf3e02740a3830cfe9c436d49b55b7c2c3199875cf5")
        for mode, value in (("A", -5), ("B", -7.5), ("C", -5)):
            self.assertAlmostEqual(result["modes"][mode]["root_oop_ev_bb"], value)
        self.assertAlmostEqual(result["modes"]["B"]["target_path_probability"], 0.5)
        self.assertAlmostEqual(result["modes"]["C"]["admissible_oop_gain_bb"], 0)
        for mode in ("A", "B"):
            self.assertAlmostEqual(result["modes"][mode]["gap_bb"], 0)

    def test_fold_controls_and_conditional_turn_values(self):
        for folds, root, turn in (((0.55, 0.55), -7.25, -9.5),
                                  ((0.8, 0.8), -6., -7.)):
            with self.subTest(folds=folds):
                result = solve(details=True, folds=folds)
                self.assertAlmostEqual(result["modes"]["B"]["root_oop_ev_bb"], root)
                self.assertAlmostEqual(result["conditional_turn_after_checks"]["B"]["2d"], turn)
                self.assertAlmostEqual(result["conditional_turn_after_checks"]["B"]["2s"], -5.)
                self.assertAlmostEqual(result["modes"]["C"]["root_oop_ev_bb"], -5.)
                for mode in ("A", "B"):
                    for card, value in result["conditional_turn_after_checks"][mode].items():
                        for response in result["conditional_turn_best_responses"][mode][card]:
                            self.assertAlmostEqual(response, value)
                rows = result["information_sets"]["B"]
                from research.node_lock_wave1.plo4_modes import is_lock
                targets = [row for row in rows if is_lock((
                    row["player"], row["hand"], row["history"], row["turn"], row["river"]))]
                self.assertTrue(targets)
                for row in targets:
                    self.assertEqual(row["actions"], ("fold", "call", "raise_pot"))
                    for actual, expected in zip(row["conditional_action_ev"], (-5., -15., -45.)):
                        self.assertAlmostEqual(actual, expected)

    def test_tie_and_unreachable_lock(self):
        a = ("Ac", "Qh", "Jc", "Th")
        b = ("Ah", "Qc", "Jh", "Tc")
        self.assertEqual(shares(a, b, (*FLOP, "2s", "3s")), 0.5)
        self.assertAlmostEqual(evaluate(((a,), (b,)), ("2s",), ("3s",), ({}, {}),
                                        prefix=("check",) * 6), 0.)
        result = solve(folds=(1., 1.))
        self.assertEqual(result["modes"]["B"]["target_path_probability"], 0.)
        self.assertAlmostEqual(result["modes"]["A"]["root_oop_ev_bb"],
                               result["modes"]["B"]["root_oop_ev_bb"])

    def test_verification_rejects_payoff_and_replay_mutations(self):
        matrices = FullGame.matrices

        def wrong_payoff(game):
            payoff, flows = matrices(game)
            payoff = payoff.tolil()
            payoff[0, 0] += 1
            return payoff.tocsr(), flows

        with patch.object(FullGame, "matrices", wrong_payoff):
            with self.assertRaises((ArithmeticError, RuntimeError)):
                solve()

        original = FullGame.evaluate

        def skipped_propagation(game, policies):
            root, infos, paths = original(game, policies)
            return root + 1, infos, paths

        with patch.object(FullGame, "evaluate", skipped_propagation):
            with self.assertRaises(ArithmeticError):
                solve()

    def test_verification_rejects_baseline_read(self):
        with patch("research.node_lock_wave1.plo4_river_raise.independent_evaluate",
                   return_value=-5.):
            with self.assertRaises(ArithmeticError):
                solve()

    def test_repeated_solves_are_isolated(self):
        first = solve()
        solve(folds=(0.55, 0.55))
        self.assertEqual(first, solve())

    def test_all_street_raises(self):
        streets = set()

        def visit(node):
            if node[0] == "terminal":
                return
            _, _, street, _, actions, children = node
            if "raise_pot" in actions:
                streets.add(street)
            for child in children:
                visit(child)

        visit(betting_tree(all_street_raises=True))
        self.assertEqual(streets, {0, 1, 2})
        river = solve()
        result = solve(all_street_raises=True)
        self.assertEqual(result["schema"], "plo4-all-street-raises/v1")
        for actual, baseline in zip(result["sequences"], river["sequences"]):
            self.assertGreater(actual, baseline)
        for mode, value in (("A", -5), ("B", -7.5), ("C", -5)):
            self.assertAlmostEqual(result["modes"][mode]["root_oop_ev_bb"], value)
        self.assertAlmostEqual(result["modes"]["B"]["target_path_probability"], 0.5)


if __name__ == "__main__":
    unittest.main()
