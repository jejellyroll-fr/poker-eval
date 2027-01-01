import unittest
from pathlib import Path

from native_multiway_fixture import render


class NativeMultiwayFixtureTests(unittest.TestCase):
    def test_header_matches_independent_oracle(self):
        header = Path(__file__).resolve().parents[2] / "tests/multiboard_multiway_fixture.h"
        self.assertEqual(header.read_text(), render())


if __name__ == "__main__":
    unittest.main()
