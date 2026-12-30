import unittest
from itertools import combinations

from plo4_range_evidence import compatible_mass, range_hash, sample_range


class RangeEvidenceTests(unittest.TestCase):
    def test_mass_matches_pair_enumeration(self):
        hands = [sum(1 << c for c in cards) for cards in combinations(range(8), 4)]
        self.assertEqual(compatible_mass(hands),
                         sum(not (a & b) for a in hands for b in hands))

    def test_native_hash(self):
        hands = sample_range("Ks9d4c2hTs", 19000, 11)
        self.assertEqual(len(hands), 19000)
        self.assertEqual(range_hash(hands),
                         "sha256:d1f42ed921e64b91198dbc7cbe504e02a8e953d7ad2181c89c97bd1dea2456b0")

    def test_invalid_board(self):
        with self.assertRaises(ValueError):
            sample_range("KsKs4c2hTs", 10, 11)


if __name__ == "__main__":
    unittest.main()
