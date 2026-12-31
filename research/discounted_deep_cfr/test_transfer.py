import copy
import json
import tempfile
import unittest
from pathlib import Path

from research.discounted_deep_cfr.evaluate_transfer import check_export, moments, split


class TransferTest(unittest.TestCase):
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
