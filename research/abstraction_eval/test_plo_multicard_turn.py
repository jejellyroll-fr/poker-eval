import unittest
from tests import plo4_blocked_oracle as oracle

from research.abstraction_eval import plo_multicard_turn as multi
from research.abstraction_eval import plo_turn_quality as game


class MulticardTurnTests(unittest.TestCase):
    def test_pot_limit_four_matches_existing_fixture(self):
        actual = multi.make_deals(game.HANDS)
        expected = game.deals()
        self.assertEqual(len(actual), len(expected))
        for a, b in zip(actual, expected):
            self.assertEqual(a[:5], b[:5])
            self.assertAlmostEqual(a[-1], b[-1])

    def test_all_sizes_have_legal_normalized_deals(self):
        for size in (4, 5, 6):
            hands = multi.fixture(size)
            for seat in hands:
                for hand in seat:
                    self.assertEqual(len(set(hand)), size)
                    self.assertFalse(set(hand).intersection(game.FLOP))
            rows = multi.make_deals(hands)
            self.assertAlmostEqual(sum(row[-1] for row in rows), 1.)
            for i, j, turn, river, share, weight in rows:
                cards = (*game.FLOP, turn, river, *hands[0][i], *hands[1][j])
                self.assertEqual(len(set(cards)), len(cards))
                self.assertIn(share, (0., .5, 1.))
                self.assertGreater(weight, 0.)
                board = (*game.FLOP, turn, river)
                a, b = (oracle.omaha(hands[p][index], board) for p, index in enumerate((i, j)))
                self.assertEqual(share, 1. if a > b else 0. if a < b else .5)

    def test_internal_and_original_responses_and_strict_coverage(self):
        rows = multi.make_deals(multi.fixture(5))
        for mode in game.MODES:
            result = game.train(rows, mode, (1, 10))[-1]
            self.assertEqual(result["missing_policy_rows"], 0)
            self.assertLessEqual(result["abstract_nashconv_bb"],
                                 result["original_nashconv_bb"] + 1e-8)
            if mode == "identity":
                self.assertAlmostEqual(result["abstract_nashconv_bb"],
                                       result["original_nashconv_bb"])
        with self.assertRaises(KeyError):
            game.evaluate(rows, {})
        with self.assertRaises(ValueError):
            multi.fixture(7)


if __name__ == "__main__":
    unittest.main()
