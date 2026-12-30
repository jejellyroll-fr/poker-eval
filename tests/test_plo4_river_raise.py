import unittest

from research.node_lock_wave1.plo4 import Betting
from research.node_lock_wave1.plo4_river_raise import betting_tree, solve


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
        result = solve(all_street_raises=True)
        self.assertEqual(result["fixture_sha256"],
                         "54a9dc378d72aef0e55851223d5a7e130397dcd45448c59e00980c52381afec7")
        for mode, value in (("A", -5), ("B", -7.5), ("C", -5)):
            self.assertAlmostEqual(result["modes"][mode]["root_oop_ev_bb"], value)
        self.assertAlmostEqual(result["modes"]["B"]["target_path_probability"], 0.5)


if __name__ == "__main__":
    unittest.main()
