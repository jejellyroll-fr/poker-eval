"""Omaha range boundaries preserve private-card width."""
import unittest
from unittest.mock import patch

from pokereval import PokerEval


class OmahaWidth(unittest.TestCase):
    def setUp(self):
        self.poker = PokerEval()

    def expand(self, game, definitions, dead=()):
        return self.poker._expand_player_ranges(game, [definitions], [], list(dead))[0]

    def test_short_tokens_rejected_even_in_mixed_or_blocked_lists(self):
        for game in ("omaha", "omaha8", "o", "o8", "omaha5", "omaha85",
                     "omaha6", "omaha86", "o5", "o6"):
            for bad in ("AA", "AsKs", "AKs"):
                with self.subTest(game=game, bad=bad):
                    with self.assertRaises(ValueError):
                        self.expand(game, ["AcKdQhJs", bad], ("As",))

    def test_concrete_width_and_blockers(self):
        for game, pocket in (("omaha", "KcKd9c9d"), ("omaha8", "AcAdKhQs"),
                             ("omaha5", "AsKsQd3c9h"), ("omaha86", "AsKsQd3c9hTc")):
            with self.subTest(game=game):
                self.assertEqual(len(self.expand(game, [pocket])), 1)
                with self.assertRaises(ValueError):
                    self.expand(game, [pocket], (pocket[:2],))
        self.assertEqual(len(self.expand("holdem", ["AA"])), 6)

    def test_rejects_malformed_native_expansion(self):
        with patch.object(self.poker, "omaha_hands", return_value=[
            ["As", "Ks", "Qh", "Jc"], ["Ac", "Kd"]
        ]):
            with self.assertRaisesRegex(ValueError, "private-card width"):
                self.expand("omaha", ["AAxx"])

    def test_supported_suit_suffixes(self):
        for suffix, count in (("ts", 48), ("qs", 4), ("rb", 24)):
            with self.subTest(suffix=suffix):
                hands = self.expand("omaha", ["AKQJ" + suffix])
                self.assertEqual(len(hands), count)
                self.assertTrue(all(bin(mask).count("1") == 4 for mask in hands))

    def test_partially_suited_patterns(self):
        for pattern in ("AsKQJ", "AsKdQx"):
            with self.subTest(pattern=pattern):
                hands = self.expand("omaha", [pattern])
                self.assertEqual(len(hands), len(self.poker.omaha_hands(pattern)))
                self.assertTrue(all(bin(mask).count("1") == 4 for mask in hands))

    def test_rank_pattern_and_weight(self):
        hands = self.expand("omaha", ["AAxx{50%}"])
        self.assertGreater(len(hands), 6)
        self.assertTrue(all(weight == .5 for _, weight in hands))


if __name__ == "__main__":
    unittest.main()
