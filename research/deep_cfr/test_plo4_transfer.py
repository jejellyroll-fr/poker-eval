import copy
import json
import unittest
from pathlib import Path

from research.deep_cfr.evaluate_plo4_transfer import split


class Plo4TransferTest(unittest.TestCase):
    def test_board_and_range_splits(self):
        fixtures = Path(__file__).resolve().parents[1] / "sequence_form" / "fixtures"
        read = lambda name: json.loads((fixtures / name).read_text())
        source = read("weighted_plo4_showdown_v1.json")
        board = read("weighted_plo4_heldout_board_v1.json")
        ranges = read("weighted_plo4_heldout_ranges_v1.json")
        for street in ("turn", "river"):
            self.assertEqual(split(source, board, street)["shared_private_hands"], 4)
            self.assertTrue(split(source, ranges, street)["all_private_hands_held_out"])
            with self.assertRaises(ValueError):
                split(source, source, street)
        changed = copy.deepcopy(board)
        changed["parameters"]["numHoleCards"] = 5
        with self.assertRaises(ValueError):
            split(source, changed, "turn")


if __name__ == "__main__":
    unittest.main()
