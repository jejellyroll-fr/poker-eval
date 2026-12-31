"""Whole-game BR checks for nested bounded PLO4 river replacements."""
import importlib.util
import copy
import random
import unittest
from unittest.mock import patch

from research.node_lock_wave1.plo4_modes import Game, LOCK_HISTORY
from .plo4_nested_boundary import checkpoint, digest, resolve, restore, whole_game_metrics


@unittest.skipUnless(importlib.util.find_spec("scipy"), "SciPy required for sequence-form LP")
class NestedBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Game()
        # nosemgrep
        rng = random.Random(12)  # nosec B311
        for _ in range(3):
            cls.policy = tuple({
                key: tuple(x / sum(values) for x in values)
                for key, (_, actions, _) in cls.game.infos[p].items()
                for values in [[rng.random() for _ in actions]]
            } for p in (0, 1))

    def test_outer_then_nested_preserves_full_game_bound(self):
        game, baseline = self.game, self.policy
        outer = resolve(game, baseline, ("check",) * 4, "2d", "3d")
        nested = resolve(game, outer["policies"], LOCK_HISTORY, "2d", "3d")
        previous = whole_game_metrics(game, baseline)
        for result in (outer, nested):
            measured = whole_game_metrics(game, result["policies"])
            self.assertLessEqual(result["max_cap_violation"], 1e-8)
            self.assertGreaterEqual(result["objective_after"] + 1e-9, result["objective_before"])
            self.assertLessEqual(measured["br1"], previous["br1"] + 1e-8)
            self.assertAlmostEqual(measured["br0"], previous["br0"], places=8)
            self.assertLessEqual(measured["nashconv"], previous["nashconv"] + 1e-8)
            previous = measured
        for key in game.infos[0]:
            if key[3:] != ("2d", "3d") or key[2][:4] != ("check",) * 4:
                self.assertEqual(outer["policies"][0][key], baseline[0][key])
            if key[3:] != ("2d", "3d") or key[2][:len(LOCK_HISTORY)] != LOCK_HISTORY:
                self.assertEqual(nested["policies"][0][key], outer["policies"][0][key])
        self.assertEqual(nested["policies"][1], baseline[1])

    def test_unsafe_replacement_detected_by_whole_game_br(self):
        game, baseline = self.game, self.policy
        unsafe = (dict(baseline[0]), baseline[1])
        for key, (_, actions, _) in game.infos[0].items():
            if key[2:] == (LOCK_HISTORY, "2d", "3d"):
                unsafe[0][key] = tuple(float(i == 0) for i in range(len(actions)))
        self.assertGreater(whole_game_metrics(game, unsafe)["br1"],
                           whole_game_metrics(game, baseline)["br1"] + 1e-8)
        safe = resolve(game, baseline, LOCK_HISTORY, "2d", "3d")
        self.assertLessEqual(whole_game_metrics(game, safe["policies"])["br1"],
                             whole_game_metrics(game, baseline)["br1"] + 1e-8)

    def test_checkpoint_resume_and_identity(self):
        outer = resolve(self.game, self.policy, ("check",) * 4, "2d", "3d")
        initial = checkpoint(self.game, self.policy)
        saved = checkpoint(self.game, outer["policies"], initial["sha256"])
        resumed = restore(self.game, saved)
        self.assertEqual(resumed, outer["policies"])
        direct = resolve(self.game, outer["policies"], LOCK_HISTORY, "2d", "3d")
        again = resolve(self.game, resumed, LOCK_HISTORY, "2d", "3d")
        self.assertEqual(direct, again)
        changed = copy.deepcopy(saved)
        changed["body"]["parent"] = None
        with self.assertRaisesRegex(ValueError, "identity"):
            restore(self.game, changed)
        changed_game = copy.copy(self.game)
        changed_game.menu = "half_pot_raises"
        with self.assertRaisesRegex(ValueError, "identity"):
            restore(changed_game, saved)
        changed = copy.deepcopy(saved)
        changed["body"]["policies"][0][0][1] = [-1., 2.]
        changed["sha256"] = digest(changed["body"])
        with self.assertRaises(ValueError):
            restore(self.game, changed)

    def test_reject_invalid_boundary_and_policy(self):
        for history, turn, river, slack in (((), "2d", "3d", 0), (LOCK_HISTORY, "2d", "3d", -1),
                                           (LOCK_HISTORY, "As", "3d", 0)):
            with self.assertRaises(ValueError):
                resolve(self.game, self.policy, history, turn, river, slack)
        broken = (dict(self.policy[0]), self.policy[1])
        broken[0].pop(next(iter(broken[0])))
        with self.assertRaises(ValueError):
            resolve(self.game, broken, LOCK_HISTORY, "2d", "3d")
        with patch("research.cd_cfr.plo4_nested_boundary.MAX_MATRIX_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "budget"):
                resolve(self.game, self.policy, LOCK_HISTORY, "2d", "3d")


if __name__ == "__main__":
    unittest.main()
