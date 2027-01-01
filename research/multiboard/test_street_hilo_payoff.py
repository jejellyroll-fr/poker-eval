"""Independent awards used by the native three-street PLO4 HiLo test."""

import unittest

from native_cards_fixture import cases
from showdown import showdown


class StreetHiloPayoffTests(unittest.TestCase):
    def test_check_short_side_pot_and_fold(self):
        _, variant, deal = cases()[4]
        deck = [rank + suit for rank in "23456789TJQKA" for suit in "cdhs"]
        cases_to_check = (
            ([10, 10, 10], [], [18, 8, 4]),
            ([60, 35, 60], [], [101, 27, 27]),
            ([10, 35, 35], [0], [0, 60, 20]),
        )
        for contributions, folded, expected in cases_to_check:
            with self.subTest(contributions=contributions, folded=folded):
                result = showdown(deck, deal["private"], [], deal["boards"],
                                  contributions, folded, 0, variant)
                self.assertEqual(result["awards"], expected)
                self.assertEqual(sum(expected), sum(contributions))


if __name__ == "__main__":
    unittest.main()
