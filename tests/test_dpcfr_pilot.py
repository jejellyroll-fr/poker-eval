"""Optional OpenSpiel tests for the DPCFR averaging-policy pilot."""
import math
import unittest

try:
    import pyspiel
except ImportError:
    pyspiel = None

if pyspiel is not None:
    from research.learned_schedules.dpcfr import (
        PredictiveReference, action, model_hash, run, validate_model, verify_replay)


@unittest.skipIf(pyspiel is None, "optional OpenSpiel research dependencies unavailable")
class DpcfrTests(unittest.TestCase):
    def model(self):
        return {"schema": "pe-dpcfr-gamma-tree/v1", "algorithm": "pcfr_plus", "block": 10,
                "feature": "progress", "threshold": 0.5, "left": 2., "right": 10.}

    def test_action_and_validation(self):
        model = self.model()
        self.assertEqual(action(model, 1, 100, 1., 1.), 2.)
        self.assertEqual(action(model, 90, 100, 0.1, 1.), 10.)
        self.assertEqual(len(model_hash(model)), 64)
        for bad in (-1., float("nan"), 31.):
            with self.assertRaises(ValueError):
                validate_model({**model, "left": bad})
        with self.assertRaises(ValueError):
            action(model, 0, 100, 1., 1.)

    def test_gamma_changes_only_averaging(self):
        game = pyspiel.load_game("kuhn_poker")
        fixed, other = PredictiveReference(game), PredictiveReference(game)
        for _ in range(20):
            fixed.step(2.)
            other.step(10.)
        self.assertEqual(fixed.regrets, other.regrets)
        self.assertEqual(fixed.predictions, other.predictions)
        self.assertNotEqual(fixed.averages, other.averages)
        self.assertTrue(math.isfinite(fixed.gap()))
        with self.assertRaises(ValueError):
            fixed.step(float("nan"))

    def test_baselines_and_checkpoint_completeness(self):
        fixed = run("kuhn_poker", 20, "pcfr_plus")
        heuristic = run("kuhn_poker", 20, "hs15")
        self.assertNotEqual(fixed["curve"], heuristic["curve"])
        result = run("kuhn_poker", 20, "learned", self.model())
        result["curve"].pop()
        with self.assertRaisesRegex(ValueError, "checkpoints"):
            verify_replay(result, self.model())

    def test_replay_and_tamper(self):
        model = self.model()
        result = run("kuhn_poker", 20, "learned", model)
        self.assertEqual(verify_replay(result, model)["checkpoints"], 2)
        with self.assertRaises(ValueError):
            verify_replay(result, {**model, "right": 3.})
        result["curve"][0]["exploitability"] += 0.1
        with self.assertRaises(ValueError):
            verify_replay(result, model)


if __name__ == "__main__":
    unittest.main()
