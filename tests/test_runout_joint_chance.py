from dataclasses import replace
from fractions import Fraction
import unittest

from research.runout_strategy_reports.joint_chance import (
    JointDeal, next_card_distribution, next_card_joint_report,
)
from research.runout_strategy_reports.report import Decision, Identity, ordered_runouts


class JointChanceTests(unittest.TestCase):
    board = (0, 1, 2)

    def deal(self, pockets, weight, reach):
        legal = set(range(52)) - set(self.board) - set(pockets[0] + pockets[1])
        return JointDeal(pockets, weight, {c: reach(c) for c in legal})

    def test_public_and_private_card_counts(self):
        self.assertEqual(len(list(ordered_runouts(self.board))), 49)
        self.assertEqual(len(list(ordered_runouts(self.board, (3, 4)))), 47)
        self.assertEqual(len(list(ordered_runouts(self.board, (3, 4, 5, 6)))), 45)
        self.assertEqual(len(list(ordered_runouts(self.board, (3, 4, 5, 6), 2))), 45 * 44)

    def test_weighted_asymmetric_deals_and_reach(self):
        deals = [self.deal(((3, 4), (5, 6)), 1, lambda c: Fraction(1, 4)),
                 self.deal(((3, 7), (8, 9)), 3, lambda c: Fraction(c % 3, 2))]
        chance, reach = next_card_distribution(self.board, (), deals)
        self.assertEqual(sum(chance.values()), 1)
        self.assertEqual(chance[3], 0)
        self.assertEqual(chance[5], Fraction(3, 4 * 45))
        self.assertEqual(chance[8], Fraction(1, 4 * 45))
        self.assertEqual(reach[5], Fraction(5 % 3, 2))
        for card in chance:
            mass = sum(Fraction(d.weight, 4 * 45) for d in deals if card in d.reach_by_card)
            exposure = sum(Fraction(d.weight, 4 * 45) * d.reach_by_card[card]
                           for d in deals if card in d.reach_by_card)
            self.assertEqual(chance[card], mass)
            self.assertEqual(chance[card] * reach[card], exposure)

    def test_report_uses_chance_and_reach_once(self):
        deals = [self.deal(((3, 4), (5, 6)), 1, lambda c: Fraction(1, 4)),
                 self.deal(((3, 7), (8, 9)), 3, lambda c: Fraction(3, 4))]
        template = Identity("tree", "family", "gen", "nlhe", (), 0, "turn", self.board,
                            ("check", "bet:1"), "bb", "own_reach")
        rows = [(c, Decision(replace(template, board=self.board + (c,)),
                             (0., 1.) if c == 5 else (1., 0.), None))
                for c in range(3, 52)]
        report = next_card_joint_report(self.board, (), template, rows, deals)
        self.assertAlmostEqual(report["exposure"], 5 / 8)
        self.assertAlmostEqual(report["frequencies"][1], (3 / (4 * 45) * 3 / 4) / (5 / 8))
        self.assertFalse(report["certified"])
        with self.assertRaises(ValueError):
            next_card_joint_report(self.board, (), template,
                                   [(5, replace(rows[2][1], reach=0.5))], deals)

    def test_reject_incomplete_or_invalid_deals(self):
        deal = self.deal(((3, 4), (5, 6)), 1, lambda c: 1)
        for invalid in ([deal, deal], [replace(deal, weight=-1)],
                        [replace(deal, weight=float("nan"))],
                        [replace(deal, pockets=((3, 4), (4, 6)))],
                        [replace(deal, reach_by_card={})],
                        [replace(deal, reach_by_card={c: 2 for c in deal.reach_by_card})], []):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                next_card_distribution(self.board, (), invalid)


if __name__ == "__main__":
    unittest.main()
