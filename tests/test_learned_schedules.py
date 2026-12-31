"""Offline tests for schedule validation, replay and frozen inference."""

import tempfile
import unittest
from pathlib import Path

import numpy as np

from research.learned_schedules.provider import LearnedDCFR, Replay, load_model, validate
from research.learned_schedules.run import fixed


class ScheduleTests(unittest.TestCase):
    def test_replay_identity_and_cursor(self):
        replay = Replay("dcfr", [(1.5, 0., 2.), (2., -1., 3.)])
        self.assertEqual(replay.at(1), (1.5, 0., 2.))
        checkpoint = replay.checkpoint(2)
        self.assertEqual(replay.resume(checkpoint), 2)
        other = Replay("dcfr", [(1.5, 0., 2.), (2., -1., 4.)])
        with self.assertRaises(ValueError):
            other.resume(checkpoint)
        for t in (0, 3, True):
            with self.assertRaises(ValueError):
                replay.at(t)
        self.assertEqual(Replay("pcfr_plus", [(2.,), (3.,)]).at(2), (3.,))

    def test_validation(self):
        self.assertEqual(validate("dcfr", (1.5, -2., 15.)), (1.5, -2., 15.))
        for algorithm, params in (("dcfr", (-1, 0, 2)), ("dcfr", (1, float("nan"), 2)),
                                  ("pcfr_plus", (-1,)), ("other", (1,))):
            with self.assertRaises(ValueError):
                validate(algorithm, params)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.pkl"
            path.write_bytes(b"not the pinned model")
            with self.assertRaises(ValueError):
                load_model(path)

    def test_frozen_network_and_iteration_index(self):
        weights = {}
        for layer, shape in (("feature_model.0", (64, 2)),
                             ("feature_model.2", (64, 64)),
                             ("abg_model.0", (3, 64)), ("tau_model.0", (5, 64))):
            prefix = "policy.cfr_net." + layer
            weights[prefix + ".weight"] = np.zeros(shape)
            weights[prefix + ".bias"] = np.zeros(shape[0])
        model = LearnedDCFR(weights)
        params, tau = model.action(1, 10, -1., -1.)
        self.assertEqual(params, (2.5, -2.5, 2.5))
        self.assertEqual(tau, 1)
        weights["policy.cfr_net.feature_model.0.weight"][0, 0] = 1
        weights["policy.cfr_net.feature_model.2.weight"][0, 0] = 1
        weights["policy.cfr_net.abg_model.0.weight"][0, 0] = 1
        self.assertEqual(model.action(1, 10, -1., -1.)[0][0], 2.5)
        self.assertGreater(model.action(2, 10, -1., -1.)[0][0], 2.5)
        with self.assertRaises(ValueError):
            model.action(1, 10, -1., -12.)

    def test_project_schedules(self):
        self.assertEqual(fixed("dcfr", 1, 10), (1.5, 0., 2.))
        self.assertEqual(fixed("hs15", 10, 10), (4., -3., 10.))
        self.assertEqual(fixed("hs30", 20, 10), (4., -3., 25.))


if __name__ == "__main__":
    unittest.main()
