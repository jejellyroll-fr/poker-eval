"""Validate DDCFR curve evidence without the optional research runtime."""
import unittest

from research.ddcfr.reproduce import curve


class CurveTests(unittest.TestCase):
    def test_valid_curve(self):
        rows = [{"KuhnPoker/iters": "1", "KuhnPoker/conv": "0.5"},
                {"KuhnPoker/iters": "3", "KuhnPoker/conv": "0.1"}]
        self.assertEqual(curve(rows, "KuhnPoker"), {1: .5, 3: .1})

    def test_reject_incomplete_nonfinite_and_reordered_rows(self):
        first = {"KuhnPoker/iters": "1", "KuhnPoker/conv": "0.5"}
        for rows in ([], [first, first], [first, dict(first, **{"KuhnPoker/iters": "0"})],
                     [dict(first, **{"KuhnPoker/conv": "nan"})],
                     [dict(first, **{"KuhnPoker/conv": "inf"})],
                     [dict(first, **{"KuhnPoker/conv": ""})],
                     [dict(first, **{"KuhnPoker/conv": "-1"})]):
            with self.subTest(rows=rows), self.assertRaises(SystemExit):
                curve(rows, "KuhnPoker")


if __name__ == "__main__":
    unittest.main()
