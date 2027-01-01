"""Exact side-pot settlement and blocker metamorphic checks."""
from fractions import Fraction as F
import random  # nosec B311
import unittest

from .operator import Hand
from .side_pots import direct_side_pots, layers, sparse_side_pots


def hand(start, rank, weight=1):
    return Hand(sum(1 << (start + i) for i in range(4)), F(weight), rank)


class SidePotTests(unittest.TestCase):
    def test_layers_and_uncalled_refund(self):
        pots, refunds = layers((5, 10, 20), (False, False, False))
        self.assertEqual(pots, ((15, (0, 1, 2)), (10, (1, 2))))
        self.assertEqual(refunds, (0, 0, 10))
        ranges = [[hand(0, 3)], [hand(4, 2)], [hand(8, 1)]]
        for seat, net in enumerate((10, 0, -10)):
            result = sparse_side_pots(ranges, (5, 10, 20), (False,) * 3, seat)
            self.assertEqual(result[0], (1, net + (5, 10, 20)[seat], net))
            self.assertEqual(result, direct_side_pots(ranges, (5, 10, 20), (False,) * 3, seat))

    def test_ties_and_folded_blockers(self):
        ranges = [[hand(0, 3)], [hand(4, 3)], [hand(8, 3)]]
        for seat, net in enumerate((0, 0, 0)):
            self.assertEqual(sparse_side_pots(ranges, (5, 10, 20), (False,) * 3, seat)[0][2], net)
        folded = (True, False, False)
        for seat, net in enumerate((-5, F(5, 2), F(5, 2))):
            self.assertEqual(sparse_side_pots(ranges, (5, 10, 20), folded, seat)[0][2], net)
        # A folded hand still removes an otherwise legal triple.
        ranges[0] = [hand(4, 9)]
        self.assertEqual(sparse_side_pots(ranges, (5, 10, 20), folded, 2)[0], (0, 0, 0))

    def test_weighted_asymmetric_oracle_and_conservation(self):
        # nosemgrep
        rng = random.Random(35820)  # nosec B311
        for _ in range(12):
            ranges = []
            for n in (3, 4, 5):
                masks = set()
                while len(masks) < n:
                    masks.add(sum(1 << i for i in rng.sample(range(20), 4)))
                ranges.append([Hand(m, F(1 + i % 4, 7), rng.randrange(3))
                               for i, m in enumerate(sorted(masks))])
            invested = (F(3, 2), 3, 5)
            folded = (False, bool(rng.randrange(2)), False)
            total = F(0)
            for seat in range(3):
                result = sparse_side_pots(ranges, invested, folded, seat)
                self.assertEqual(result, direct_side_pots(ranges, invested, folded, seat))
                total += sum(h.weight * row[2] for h, row in zip(ranges[seat], result))
            self.assertEqual(total, 0)

    def test_invalid_layers(self):
        for invested, folded in (((-1, 2, 3), (False,) * 3),
                                 ((1, 2, 3), (True,) * 3),
                                 ((1, 2, 3), (False, False, True)),
                                 ((1, 3, 3), (False, True, True))):
            with self.assertRaises(ValueError):
                layers(invested, folded)

    def test_folded_seat_cannot_receive_an_uncalled_refund(self):
        ranges = [[hand(0, 3)], [hand(4, 2)], [hand(8, 1)]]
        for settle in (sparse_side_pots, direct_side_pots):
            with self.assertRaisesRegex(ValueError, "folded seat"):
                settle(ranges, (1, 2, 3), (False, False, True))


if __name__ == "__main__":
    unittest.main()
