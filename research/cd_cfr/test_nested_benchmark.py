import copy
import importlib.util
import unittest
from unittest.mock import patch

from .nested_benchmark_adapter import initial, solve, verify
from .plo4_nested_boundary import checkpoint
from research.node_lock_wave1.plo4_modes import Game


@unittest.skipUnless(importlib.util.find_spec("scipy"), "SciPy required for sequence-form LP")
class NestedBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Game()

    def test_collection_rejects_dirty_source_before_creating_output(self):
        from . import nested_benchmark
        from .nested_benchmark import collect, source_commit
        with patch.object(nested_benchmark.subprocess, "check_output", return_value=" M source.py\n"):
            with self.assertRaisesRegex(ValueError, "clean"):
                source_commit()
            with self.assertRaisesRegex(ValueError, "clean"):
                collect("unused-output-directory", "test CPU")
        with patch.object(nested_benchmark.subprocess, "check_output", side_effect=["", "abc\n"]):
            self.assertEqual(source_commit(), "abc")

    def test_nested_and_relaxed_certificates(self):
        nested = verify(self.game, solve("nested", self.game))
        relaxed = verify(self.game, solve("relaxed", self.game))
        self.assertTrue(nested["safety_checked"])
        self.assertFalse(relaxed["safety_checked"])
        self.assertGreater(relaxed["whole_game_stages"][-1]["br1"],
                           relaxed["whole_game_stages"][0]["br1"])

    def test_reject_mode_substitution(self):
        artifact = solve("relaxed", self.game)
        with self.assertRaisesRegex(ValueError, "mode differs"):
            verify(self.game, artifact, expected_mode="outer")

    def test_reject_broken_chain_and_outside_change(self):
        artifact = solve("outer", self.game)
        broken = copy.deepcopy(artifact)
        broken["stages"][1]["body"]["parent"] = None
        with self.assertRaises(ValueError):
            verify(self.game, broken)
        modified = initial(self.game)
        key = next(iter(modified[0]))
        modified[0][key] = tuple(float(i == 0) for i in range(len(modified[0][key])))
        artifact["stages"][1] = checkpoint(self.game, modified, artifact["stages"][0]["sha256"])
        with self.assertRaisesRegex(ValueError, "outside boundary"):
            verify(self.game, artifact)


if __name__ == "__main__":
    unittest.main()
