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

    def test_self_consistent_but_wrong_fixture_is_rejected(self):
        board = json.loads(REPORT.read_text())["boards"][0]
        header, rows = copy.deepcopy((board["header"], board["rows"]))
        header["board_mask"] = "000000000000001f"
        for row in rows:
            row["board_mask"] = header["board_mask"]
        with self.assertRaisesRegex(ValueError, "board identity"):
            validate_board(header, rows)
        for field in ("game", "fixture", "quality", "projection", "texture_scope"):
            header = copy.deepcopy(board["header"])
            header[field] = "different fixture"
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "fixture contract"):
                validate_board(header, board["rows"])
        for field, value in (("deck", 1), ("rules", 1), ("street_mask", 2),
                             ("range_combos_per_player", 64),
                             ("projection_weighting", "uniform_rows")):
            rows = copy.deepcopy(board["rows"])
            for row in rows:
                row[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_board(board["header"], rows)

    def test_policy_storage_must_match_declared_dimensions(self):
        board = json.loads(REPORT.read_text())["boards"][0]
        rows = copy.deepcopy(board["rows"])
        rows[0]["policy_table_bytes"] -= 64
        rows[0]["total_abstraction_bytes"] -= 64
        with self.assertRaisesRegex(ValueError, "table dimensions"):
            validate_board(board["header"], rows)
        rows = copy.deepcopy(board["rows"])
        rows[0]["abstract_exploitability_chips_per_hand"] += 1
        with self.assertRaisesRegex(ValueError, "identity reference"):
            validate_board(board["header"], rows)

    def test_invalid_metadata_and_measurements_are_rejected(self):
        board = json.loads(REPORT.read_text())["boards"][0]
        mutations = {"policy_id": 99, "lossy": True, "fingerprint_fnv1a64": "bad",
                     "original_exploitability_pct_pot": float("nan"),
                     "abstract_exploitability_chips_per_hand": float("inf"),
                     "projection_max_error": 1.1}
        for field, value in mutations.items():
            rows = copy.deepcopy(board["rows"])
            rows[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_board(board["header"], rows)
        rows = copy.deepcopy(board["rows"])
        rows[0]["bucket_distribution"][:2] = [-1, 3]
        with self.assertRaises(ValueError):
            validate_board(board["header"], rows)

    def test_memory_limits_require_nonnegative_integer_byte_counts(self):
        board = json.loads(REPORT.read_text())["boards"][0]
        for value in (-1, 0.5, True, float("nan")):
            rows = copy.deepcopy(board["rows"])
            rows[0]["model_resident_bytes"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_board(board["header"], rows)
        rows = copy.deepcopy(board["rows"])
        rows[0]["model_resident_bytes"] = -1
        rows[0]["policy_table_bytes"] = rows[0]["total_abstraction_bytes"] + 1
        with self.assertRaises(ValueError):
            validate_board(board["header"], rows)


if __name__ == "__main__":
    unittest.main()
