"""Unit tests for native weighted full-chance report comparison."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "weighted_compare", Path(__file__).with_name("plo4_weighted_full_compare.py"))
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)


class CompareReports(unittest.TestCase):
    def test_digest(self):
        self.assertEqual(compare.fixture_digest(),
                         "f515dccdd9261fbc497882927cf592e1de8f49c4d3791ee0872c151d5c82bf8e")

    def test_last_report_and_invalid_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.log"
            header = "full native A iter 1 EV 3 admissible gaps 1 2 free OOP 1\n"
            target = "target reach 0.1 player0 1 0 0 0 player1 0 1 0 0\n"
            path.write_text(header + target + header.replace("iter 1", "iter 2") + target)
            self.assertEqual(compare.read_report(path, "A")["iteration"], 2)
            with self.assertRaises(ValueError):
                compare.read_report(path, "B")
            path.write_text(header + target.replace("player0 1", "player0 0"))
            with self.assertRaises(ValueError):
                compare.read_report(path, "A")
            path.write_text(header)
            with self.assertRaises(ValueError):
                compare.read_report(path, "A")


    def test_response_and_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.log"
            path.write_text("response native C iter 3 EV 4\n"
                            "target reach 0.2 player0 0 1 0 0 player1 0 1 0 0\n")
            c = compare.read_response(path, 3)
            b = dict(target_reach=0.1, ranges=[[1, 0, 0, 0], [0, 1, 0, 0]])
            self.assertEqual(compare.range_drift(b, c), [1., 0.])
            self.assertIsNone(compare.range_drift(dict(target_reach=0), c))
            with self.assertRaises(ValueError):
                compare.read_response(path, 2)


if __name__ == "__main__":
    unittest.main()
