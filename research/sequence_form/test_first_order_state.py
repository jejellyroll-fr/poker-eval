"""Small independent checks for resumable first-order reference updates."""

import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix

try:
    from . import first_order_state as ops
    from .run_first_order import run
except ImportError:
    import first_order_state as ops
    from run_first_order import run


def simplex(point, flow, rhs, initial, tolerance):
    del flow, rhs, initial, tolerance
    first = np.clip((point[0] - point[1] + 1) / 2, 0, 1)
    return np.array([first, 1 - first])


class FirstOrderTests(unittest.TestCase):
    def setUp(self):
        self.flow = csr_matrix([[1., 1.]])
        self.rhs = np.array([1.])
        self.x = np.array([.75, .25])
        self.y = np.array([.25, .75])
        self.a = np.array([[1., -1.], [-1., 1.]])

    def initialize(self, algorithm, payoff=None):
        return ops.initialize(algorithm, self.a if payoff is None else payoff,
                              self.flow, self.rhs, self.flow, self.rhs,
                              self.x, self.y, simplex, 1e-10, "synthetic/v1")

    def step(self, state, payoff=None):
        ops.advance(state, self.a if payoff is None else payoff,
                    self.flow, self.rhs, self.flow, self.rhs, simplex, 1e-10)

    def test_mirror_prox_hand_computed(self):
        state = self.initialize("mirror_prox")
        self.step(state)
        np.testing.assert_allclose(state["x"], [.5625, .4375])
        np.testing.assert_allclose(state["y"], [.1875, .8125])
        x, y = ops.solution(state)
        np.testing.assert_allclose(x, [.625, .375])
        np.testing.assert_allclose(y, [.125, .875])

    def test_egt_hand_computed(self):
        payoff = np.array([[3., 0.], [0., 0.]])
        state = self.initialize("egt", payoff)
        self.step(state, payoff)
        np.testing.assert_allclose(state["x"], [.75, .25])
        np.testing.assert_allclose(state["y"], [5 / 24, 19 / 24])
        self.assertAlmostEqual(state["mu_x"], 1.)
        self.assertAlmostEqual(state["mu_y"], 3.)

    def test_resume_matches_uninterrupted_and_rejects_other_game(self):
        for algorithm in ("mirror_prox", "egt"):
            with self.subTest(algorithm=algorithm), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "checkpoint.json"
                args = (algorithm, self.a, self.flow, self.rhs, self.flow, self.rhs,
                        self.x, self.y, simplex, 1e-10)
                expected, _ = run(*args, 6, "synthetic/v1")
                run(*args, 3, "synthetic/v1", checkpoint=path)
                actual, state = run(*args, 3, "synthetic/v1", resume=path)
                self.assertEqual(state["iteration"], 6)
                for a, b in zip(actual, expected):
                    np.testing.assert_array_equal(a, b)
                with self.assertRaises(ValueError):
                    run(*args, 1, "another-game", resume=path)
                raw = path.read_text().replace('"iteration": 3', '"iteration": -1')
                path.write_text(raw)
                with self.assertRaises(ValueError):
                    run(*args, 1, "synthetic/v1", resume=path)

    def test_zero_payoff_remains_feasible(self):
        for algorithm in ("mirror_prox", "egt"):
            payoff = np.zeros((2, 2))
            state = self.initialize(algorithm, payoff)
            self.step(state, payoff)
            for plan in ops.solution(state):
                self.assertAlmostEqual(float(plan.sum()), 1)
                self.assertGreaterEqual(float(plan.min()), 0)

    def test_resume_uses_average_flow_residual(self):
        state = self.initialize("mirror_prox")
        state["iteration"] = 100
        state["sum_x"] = 100 * self.x + np.array([5e-6, 0.])
        state["sum_y"] = 100 * self.y
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            ops.save(path, state)
            loaded = ops.load(path, self.initialize("mirror_prox"),
                              self.flow, self.rhs, self.flow, self.rhs)
            np.testing.assert_array_equal(loaded["sum_x"], state["sum_x"])

    def test_egt_resume_does_not_project_initial_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            args = ("egt", self.a, self.flow, self.rhs, self.flow, self.rhs,
                    self.x, self.y)
            run(*args, simplex, 1e-10, 2, "synthetic/v1", checkpoint=path)
            calls = []

            def counted(*values):
                calls.append(1)
                return simplex(*values)

            run(*args, counted, 1e-10, 1, "synthetic/v1", resume=path)
            self.assertEqual(len(calls), 3)

    def test_kuhn_lp_and_zero_reach_behavior(self):
        try:
            import pyspiel
            from research.sequence_form.solve import SequenceFormOracle
            from research.sequence_form.mirror_prox import _project, _saddle_gap, _uniform_realization
            from research.sequence_form.solve import _ProfilePolicy
            from open_spiel.python.algorithms import exploitability
        except ModuleNotFoundError as error:
            if error.name not in ("pyspiel", "open_spiel"):
                raise
            self.skipTest("OpenSpiel is required for the Kuhn fixture")
        game = pyspiel.load_game("kuhn_poker")
        oracle = SequenceFormOracle(game, 10000, 1000, 1000000, 1000000)
        result = oracle.solve()
        self.assertAlmostEqual(result["value_player_0"], -1 / 18, places=8)
        self.assertLess(result["duality_gap"], 1e-8)
        for player in (0, 1):
            records = [(info, record) for info, record in oracle.infosets[player].items()
                       if record["parent"] != 0]
            if not records:
                continue
            behavior = oracle._behavior_strategy(
                player, np.zeros(len(oracle.sequence_keys[player])), records)
            for info, record in records:
                self.assertEqual(behavior[info], dict.fromkeys(
                    record["actions"], 1 / len(record["actions"])))
        f0, b0, i0 = oracle._flow_matrix(0)
        f1, b1, i1 = oracle._flow_matrix(1)
        payoff = oracle._payoff_matrix()
        for algorithm in ("mirror_prox", "egt"):
            plans, _ = run(algorithm, payoff, f0, b0, f1, b1,
                           _uniform_realization(oracle, 0), _uniform_realization(oracle, 1),
                           _project, 1e-10, 3, "kuhn_poker")
            x, y = plans
            self.assertLess(np.max(np.abs(f0 @ x - b0)), 1e-7)
            self.assertLess(np.max(np.abs(f1 @ y - b1)), 1e-7)
            _, _, gap = _saddle_gap(payoff, f0, b0, f1, b1, x, y)
            profile = _ProfilePolicy(game, [oracle._behavior_strategy(0, x, i0),
                                            oracle._behavior_strategy(1, y, i1)])
            self.assertAlmostEqual(gap, 2 * exploitability.exploitability(game, profile), places=8)


if __name__ == "__main__":
    unittest.main()
