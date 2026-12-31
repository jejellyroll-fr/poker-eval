"""Numerical checks of the matched proper-score objectives."""
import importlib.util
import unittest

AVAILABLE = bool(importlib.util.find_spec("numpy") and importlib.util.find_spec("sklearn"))
if AVAILABLE:
    import numpy as np
    from .objective_ablation import fit_mlp, forward, objective_gradient, sigmoid


@unittest.skipUnless(AVAILABLE, "optional numerical dependencies unavailable")
class ObjectiveTests(unittest.TestCase):
    def test_score_function_matches_pathwise_and_finite_difference(self):
        nodes, weights = np.polynomial.hermite.hermgauss(60)
        noise = (np.sqrt(2) * nodes)[:, None]
        weights = weights / np.sqrt(np.pi)
        sigma, mu, label = .7, .4, 1.
        mus, labels = np.full(len(nodes), mu), np.full(len(nodes), label)
        path = weights @ objective_gradient(mus, labels, noise, sigma, "pathwise")
        score = weights @ objective_gradient(mus, labels, noise, sigma, "policy_gradient")

        def loss(m):
            return weights @ ((sigmoid(m + sigma * noise[:, 0]) - label)**2)

        finite = (loss(mu + 1e-5) - loss(mu - 1e-5)) / 2e-5
        self.assertAlmostEqual(path, finite, places=9)
        self.assertAlmostEqual(score, finite, places=9)

    def test_training_is_repeatable_and_modes_differ(self):
        x = np.arange(48, dtype=float).reshape(12, 4) / 48
        y = np.arange(12) % 2
        a = fit_mlp(x, y, "policy_gradient", 7, steps=10)
        b = fit_mlp(x, y, "policy_gradient", 7, steps=10)
        c = fit_mlp(x, y, "supervised", 7, steps=10)
        np.testing.assert_array_equal(forward(x, *a)[0], forward(x, *b)[0])
        self.assertFalse(np.allclose(forward(x, *a)[0], forward(x, *c)[0]))
        with self.assertRaises(ValueError):
            objective_gradient(np.array([0.]), np.array([1.]), np.zeros((1, 1)), 0., "pathwise")


if __name__ == "__main__":
    unittest.main()
