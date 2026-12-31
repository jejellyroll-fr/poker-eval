import copy
import json
from pathlib import Path
import unittest

from abstraction_multiboard import BOARDS, summarize, validate_board

REPORT = Path(__file__).resolve().parents[1] / "baseline/pe_abstraction_multiboard_macos_arm64.json"


class MultiboardAbstractionTests(unittest.TestCase):
    def test_recorded_boards(self):
        report = json.loads(REPORT.read_text())
        self.assertEqual([b["header"]["board_id"] for b in report["boards"]], list(BOARDS))
        self.assertEqual(len({b["header"]["board_mask"] for b in report["boards"]}), 3)
        masses = set()
        for board in report["boards"]:
            masses.add(validate_board(board["header"], board["rows"]))
            self.assertEqual(board["summary"], summarize(board["rows"]))
            self.assertTrue(board["rows"][0]["projection_lossless"])
        self.assertEqual(len(masses), 1)

    def test_mismatched_board_or_missing_policy_rejected(self):
        board = json.loads(REPORT.read_text())["boards"][0]
        rows = copy.deepcopy(board["rows"])
        rows[0]["board_mask"] = "wrong"
        with self.assertRaises(ValueError):
            validate_board(board["header"], rows)
        with self.assertRaises(ValueError):
            validate_board(board["header"], board["rows"][:-1])


if __name__ == "__main__":
    unittest.main()
