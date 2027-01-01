import gzip
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from benchmarks.solver import plo_wide_extended_targets as extended


class ExtendedTargetsTests(unittest.TestCase):
    def test_remaining_boards_recorded(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "benchmarks/baseline/plo_wide_extended_remaining_boards.json.gz", "rt") as source:
            report = json.load(source)
        self.assertEqual(report["checkpoints"], [256, 512, 1024, 2048])
        self.assertEqual(report["repeats"], 3)
        self.assertEqual({(c["hole_cards"], c["board"]) for c in report["cases"]},
                         {(w, b) for w in (5, 6) for b in extended.hs.wide.BOARDS[1:]})
        for case in report["cases"]:
            data = extended.hs.wide.fixture(case["board"], case["hole_cards"], 2000)
            digest = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            self.assertEqual(case["fixture_sha256"], digest)
            self.assertEqual(set(case["methods"]), set(extended.hs.METHODS))
            for method, result in case["methods"].items():
                self.assertEqual(len(result["runs"]), 3)
                self.assertEqual(extended.hs.wide.summarize(result["runs"]), case["summaries"][method])
                for run in result["runs"]:
                    self.assertEqual([r["iteration"] for r in run["checkpoints"]], report["checkpoints"])
                    for target, hit in run["targets_pot_fraction"].items():
                        expected = next((r for r in run["checkpoints"]
                                         if r["exploitability_bb"] <= float(target) * 10), None)
                        self.assertEqual(hit is None, expected is None)
                        if hit is not None:
                            self.assertEqual(hit["iteration"], expected["iteration"])

    def test_invalid_selections_fail_before_work(self):
        for widths, boards, checkpoints, repeats in (
                ((4,), extended.hs.wide.BOARDS[:1], (1,), 1),
                ((5, 5), extended.hs.wide.BOARDS[:1], (1,), 1),
                ((5,), ("invalid",), (1,), 1),
                ((5,), extended.hs.wide.BOARDS[:1], (2, 1), 1),
                ((5,), extended.hs.wide.BOARDS[:1], (10001,), 1),
                ((5,), extended.hs.wide.BOARDS[:1], (1,), 0)):
            with self.assertRaises(ValueError):
                extended.run("missing", widths, boards, checkpoints, repeats)

    def test_cases_use_same_fixture_and_schedule(self):
        calls = []

        def fake(library, data, n, method, checkpoints, repeats):
            calls.append((data, n, method, checkpoints, repeats))
            return {"runs": [{"targets_pot_fraction": {}, "checkpoints": []}]}

        with patch.object(extended.hs, "isolated", side_effect=fake), \
                patch.object(extended.hs.wide, "summarize", return_value={}):
            report = extended.run(__file__, (5,), extended.hs.wide.BOARDS[:1], (1, 2), 3)
        self.assertEqual(len(report["cases"]), 1)
        self.assertEqual([call[2] for call in calls], list(extended.hs.METHODS))
        self.assertTrue(all(call[0] == calls[0][0] and call[1] == 2000
                            and call[3:] == ((1, 2), 3) for call in calls))
        self.assertEqual(len(report["cases"][0]["fixture_sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
