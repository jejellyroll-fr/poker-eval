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


if __name__ == "__main__":
    unittest.main()
