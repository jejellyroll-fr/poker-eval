import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from independent_omaha_rank import five_card_rank, omaha_rank
from solver_profile_rows import _evaluate_five, omaha_best_value


class IndependentOmahaRankTests(unittest.TestCase):
    def test_known_hands_and_exact_omaha_card_use(self):
        self.assertEqual(five_card_rank("As 2s 3s 4s 5s".split()), (8, 5))
        self.assertEqual(five_card_rank("Ac Ad Ah As Kd".split()), (7, 14, 13))
        self.assertEqual(omaha_rank("Js Ts 9d 8h".split(), "As Ks Qs 2d 3c".split()), (8, 14))
        self.assertLess(omaha_rank("2c 3d 4h 5c".split(), "As Ks Qs Js Ts".split())[0], 8)
        with self.assertRaises(ValueError):
            omaha_rank("As 3d 4h 5c".split(), "As Ks Qs Js Ts".split())

    def test_seeded_ranks_agree_with_existing_evaluator(self):
        rng = random.Random(724)
        deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]

        def translate(rank):
            return (rank[0], *(value - 2 for value in rank[1:]))

        for _ in range(1500):
            cards = rng.sample(deck, 5)
            self.assertEqual(translate(five_card_rank(cards)), _evaluate_five(cards))
        for _ in range(40):
            cards = rng.sample(deck, 9)
            self.assertEqual(translate(omaha_rank(cards[:4], cards[4:])),
                             omaha_best_value(cards[:4], cards[4:]))


if __name__ == "__main__":
    unittest.main()
