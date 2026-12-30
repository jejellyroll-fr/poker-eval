import unittest
from unittest.mock import patch

from benchmarks.solver import plo_wide_extended_targets as extended


class ExtendedTargetsTests(unittest.TestCase):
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
