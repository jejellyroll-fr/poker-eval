import unittest
from pathlib import Path
from native_settlement_fixture import render


class NativeSettlementFixtureTests(unittest.TestCase):
    def test_header_matches_oracle(self):
        path = Path(__file__).resolve().parents[2] / "tests/multiboard_settlement_fixture.h"
        self.assertEqual(path.read_text(), render())


if __name__ == "__main__":
    unittest.main()
