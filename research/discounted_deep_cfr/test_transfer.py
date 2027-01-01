import copy
import json
import os
import subprocess  # nosec B404: local test execution
import sys
import tempfile
import unittest
from pathlib import Path
import pyspiel

from research.discounted_deep_cfr.evaluate_transfer import check_export, moments, split


class TransferTest(unittest.TestCase):
    @unittest.skipUnless("universal_poker" in pyspiel.registered_names(), "requires OpenSpiel ACPC")
    def test_weighted_training_and_transfer_round_trip(self):
        root = Path(__file__).resolve().parents[2]
        fixtures = root / "research/sequence_form/fixtures"
        script = root / "research/discounted_deep_cfr"
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            env = dict(os.environ, PYTHONPATH=os.pathsep.join(
                filter(None, (str(root), os.environ.get("PYTHONPATH")))))
            def execute(arguments):
                subprocess.run([sys.executable, *map(str, arguments)], cwd=root, env=env,  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
                               check=True, stdout=subprocess.DEVNULL, timeout=120)
            for seed in (1, 2):
                execute([script / "reproduce.py", "--variant", "discounted", "--fixture",
                         fixtures / "weighted_nlhe_river_v1.json", "--iterations", 2,
                         "--traversals", 12, "--train-steps", 1, "--value-steps", 1,
                         "--average-steps", 3, "--hidden-size", 16, "--seed", seed,
                         "--output", directory / str(seed)])
            execute([script / "evaluate_transfer.py", "--artifact", directory / "1",
                     "--artifact", directory / "2", "--source-fixture",
                     fixtures / "weighted_nlhe_river_v1.json", "--target-fixture",
                     fixtures / "weighted_nlhe_river_heldout_board_v1.json", "--output", directory / "evaluation"])
            summary = json.loads((directory / "evaluation/summary.json").read_text())
            self.assertEqual(len(summary["runs"]), 2)
            self.assertIn("average_and_export_seconds", summary["runs"][0]["source_costs"])

    def test_splits(self):
        fixtures = Path(__file__).resolve().parents[1] / "sequence_form" / "fixtures"
        source = json.loads((fixtures / "weighted_nlhe_river_v1.json").read_text())
        board = json.loads((fixtures / "weighted_nlhe_river_heldout_board_v1.json").read_text())
        ranges = json.loads((fixtures / "weighted_nlhe_river_heldout_ranges_v1.json").read_text())
        self.assertEqual(split(source, board)["shared_private_hands"], 4)
        self.assertTrue(split(source, ranges)["all_private_hands_held_out"])
        with self.assertRaises(ValueError):
            split(source, source)
        changed = copy.deepcopy(board)
        changed["parameters"]["potSize"] += 1
        with self.assertRaises(ValueError):
            split(source, changed)

    def test_export_and_moments(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "policy.json"
            path.write_text(json.dumps([{"player": 0, "information_state": "x", "actions": [
                {"action": 1, "probability": 1.0}]}]))
            check_export({(0, "x"): {1: 1.0}}, path)
            with self.assertRaises(ValueError):
                check_export({(0, "x"): {1: 0.5}}, path)
        self.assertEqual(moments([1, 3])["mean"], 2)


if __name__ == "__main__":
    unittest.main()
