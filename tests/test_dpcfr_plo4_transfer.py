"""Checks for the bounded frozen-policy PLO4 transfer experiment."""
import itertools
import json
import unittest

try:
    from research.learned_schedules.plo4_transfer import (
        MODEL, MODEL_SHA256, RiverReference, model_hash, run, verify)
    from research.cd_cfr.plo_river_campaign import SPOTS, exact_gap, fixture, traversal
    AVAILABLE = True
except ImportError:
    AVAILABLE = False


@unittest.skipUnless(AVAILABLE, "optional OpenSpiel research dependencies unavailable")
class RiverTransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = fixture(json.loads(SPOTS.read_text())["spots"][0], 3)
        cls.model = json.loads(MODEL.read_text())

    def test_initial_update_matches_independent_action_differences(self):
        n = self.game["hands"]
        differences = traversal(self.game, [0.5] * (4 * n))
        solver = RiverReference(self.game)
        solver.step(2.)
        for i in list(range(n)) + list(range(2 * n, 3 * n)):
            d = differences[i] / 2
            self.assertAlmostEqual(solver.regrets[i][0], max(0., -d))
            self.assertAlmostEqual(solver.regrets[i][1], max(0., d))

    def test_gap_matches_exhaustive_pure_responses(self):
        game = self.game
        n = game["hands"]
        p = [0.25, 0.75, 0.5, 0.75, 0.25, 0.5, 0.5, 0.25, 0.75, 0.25, 0.5, 0.75]
        half, bet = float(game["half"]), float(game["bet"])

        def value(profile):
            total = 0.
            for i, j, weight, sign in game["pairs"]:
                x, y, z, w = (profile[i], profile[n+j], profile[2*n+i], profile[3*n+j])
                show, called = sign * half, sign * (half + bet)
                total += weight / game["mass"] * (
                    x * ((1-w)*half+w*called) + (1-x)*((1-y)*show+y*((1-z)*-half+z*called)))
            return total

        best0, best1 = [], []
        for pure in itertools.product((0., 1.), repeat=2*n):
            a, b = p.copy(), p.copy()
            a[:n], a[2*n:3*n] = pure[:n], pure[n:]
            b[n:2*n], b[3*n:] = pure[:n], pure[n:]
            best0.append(value(a))
            best1.append(-value(b))
        self.assertAlmostEqual(float(exact_gap(game, p)), max(best0) + max(best1))
        solver = RiverReference(game)
        for i, probability in enumerate(p):
            solver.averages[i] = [1-probability, probability]
        self.assertAlmostEqual(solver.gap(), (max(best0) + max(best1)) / 2)

    def test_frozen_model_and_replay(self):
        self.assertEqual(model_hash(self.model), MODEL_SHA256)
        result = run(self.game, "learned", self.model, horizon=20)
        self.assertEqual(verify(self.game, result, self.model), 2)
        result["curve"][0]["exploitability"] += 1.
        with self.assertRaises(ValueError):
            verify(self.game, result, self.model)

    def test_gamma_changes_only_averages(self):
        a, b = RiverReference(self.game), RiverReference(self.game)
        for _ in range(12):
            a.step(2.)
            b.step(20.)
        self.assertEqual(a.regrets, b.regrets)
        self.assertEqual(a.predictions, b.predictions)
        self.assertNotEqual(a.averages, b.averages)


if __name__ == "__main__":
    unittest.main()
