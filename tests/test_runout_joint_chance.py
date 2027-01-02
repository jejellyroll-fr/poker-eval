from dataclasses import asdict, replace
from fractions import Fraction
from itertools import permutations
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.runout_strategy_reports.joint_chance import (
    JointDeal, OrderedJointDeal, next_card_distribution, next_card_joint_report,
    ordered_runout_distribution, ordered_runout_joint_report,
)
from research.runout_strategy_reports.report import Decision, Identity, ordered_runouts, report_json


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

    def test_private_width_is_consistent_across_deals_and_declared_binding(self):
        holdem = self.deal(((3, 4), (5, 6)), 1, lambda c: 1)
        omaha = self.deal(((3, 4, 7, 8), (5, 6, 9, 10)), 0, lambda c: 1)
        with self.assertRaisesRegex(ValueError, "private-card width"):
            next_card_distribution(self.board, (), [holdem, omaha])
        with self.assertRaisesRegex(ValueError, "private-card width"):
            next_card_distribution(self.board, (), [holdem], hand_card_count=4)
        with self.assertRaisesRegex(ValueError, "declared private-card width"):
            next_card_distribution(self.board, (), [holdem], hand_card_count=True)
        dead = tuple(range(15, 52))
        ordered = []
        for deal in (holdem, omaha):
            remaining = set(range(3, 15)) - set(deal.pockets[0] + deal.pockets[1])
            ordered.append(OrderedJointDeal(deal.pockets, deal.weight,
                {pair: 1 for pair in permutations(remaining, 2)}))
        with self.assertRaisesRegex(ValueError, "private-card width"):
            ordered_runout_distribution(self.board, dead, ordered)

    def test_ordered_joint_deals_against_reduced_deck_oracle(self):
        dead = tuple(range(13, 52))
        deals = []
        for pockets, weight in [(((3, 4), (5, 6)), 1), (((3, 7), (8, 9)), 3)]:
            remaining = set(range(3, 13)) - set(pockets[0] + pockets[1])
            reach = {(t, r): Fraction((t + 2 * r) % 4, 3) for t, r in permutations(remaining, 2)}
            deals.append(OrderedJointDeal(pockets, weight, reach))
        turns, rivers, reach = ordered_runout_distribution(self.board, dead, deals)
        self.assertEqual(sum(turns.values()), 1)
        self.assertTrue(all(sum(row.values()) == 1 for row in rivers.values()))
        self.assertEqual(turns[3], 0)
        for t, conditional in rivers.items():
            for r, river_chance in conditional.items():
                # Each deal has six remaining cards and 30 ordered outcomes.
                mass = sum(Fraction(d.weight, 4 * 30) for d in deals if (t, r) in d.reach_by_runout)
                exposed = sum(Fraction(d.weight, 4 * 30) * d.reach_by_runout[t, r]
                              for d in deals if (t, r) in d.reach_by_runout)
                self.assertEqual(turns[t] * river_chance, mass)
                self.assertEqual(mass * reach[t, r], exposed)
        self.assertNotEqual(reach[10, 11], reach[11, 10])
        template = Identity("tree", "family", "gen", "nlhe", (), 0, "river", self.board,
                            ("check", "bet:1"), "bb", "own_reach")
        rows = [((t, r), Decision(replace(template, board=self.board + (t, r)),
                                  (0., 1.) if t == 10 else (1., 0.), None))
                for t, r in reach]
        report = ordered_runout_joint_report(self.board, dead, template, rows, deals)
        expected = sum(Fraction(d.weight, 4 * 30) * v
                       for d in deals for v in d.reach_by_runout.values())
        bet = sum(Fraction(d.weight, 4 * 30) * v for d in deals
                  for (t, _), v in d.reach_by_runout.items() if t == 10)
        self.assertAlmostEqual(report["exposure"], float(expected))
        self.assertAlmostEqual(report["frequencies"][1], float(bet / expected))
        self.assertFalse(report["certified"])
        with self.assertRaises(ValueError):
            ordered_runout_joint_report(self.board, dead, template,
                                        [(rows[0][0], replace(rows[0][1], reach=0.5))], deals)
        for invalid in ([deals[0], deals[0]], [replace(deals[0], reach_by_runout={})],
                        [replace(deals[0], weight=-1)], []):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                ordered_runout_distribution(self.board, dead, invalid)

    def test_joint_cli_matches_api_and_rejects_conflicting_evidence(self):
        dead = tuple(range(13, 52))
        base = Identity("tree", "family", "gen", "nlhe", (), 0, "turn", self.board,
                        ("check", "bet:1"), "bb", "own_reach")
        for ordered in (False, True):
            mode = "ordered_runout" if ordered else "next_card"
            template = replace(base, street="river" if ordered else "turn")
            remaining = set(range(3, 13)) - {3, 4, 5, 6}
            legal = list(permutations(sorted(remaining), 2)) if ordered else sorted(remaining)
            pockets = ((3, 4), (5, 6))
            if ordered:
                deal = OrderedJointDeal(pockets, 1, {pair: Fraction(1, 2) for pair in legal})
                ids = list(ordered_runouts(self.board, dead, 2))
                rows = [(pair, Decision(replace(template, board=self.board + pair), (0.25, 0.75), None))
                        for pair in ids]
                expected = ordered_runout_joint_report(self.board, dead, template, rows, [deal])
                entries = [list(pair) + ["1/2"] for pair in legal]
            else:
                deal = JointDeal(pockets, 1, {card: Fraction(1, 2) for card in legal})
                ids = [p[0] for p in ordered_runouts(self.board, dead)]
                rows = [(card, Decision(replace(template, board=self.board + (card,)), (0.25, 0.75), None))
                        for card in ids]
                expected = next_card_joint_report(self.board, dead, template, rows, [deal])
                entries = [[card, "1/2"] for card in legal]
            manifest = {"schema": "pe-reach-input/v1", "mode": mode, "board": self.board,
                        "dead": dead, "template": asdict(template),
                        "joint_hand_card_count": 2,
                        "rows": [{"id": key, "decision": asdict(row)} for key, row in rows],
                        "joint_deals": [{"pockets": pockets, "weight": 1, "reach": entries}]}
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "input.json"
                path.write_text(json.dumps(manifest), encoding="utf-8")
                command = [sys.executable, "-m", "research.runout_strategy_reports", str(path)]
                result = subprocess.run(command, capture_output=True, text=True, check=True)
                self.assertEqual(json.loads(result.stdout), json.loads(report_json(expected)))
                manifest["joint_hand_card_count"] = 4
                path.write_text(json.dumps(manifest), encoding="utf-8")
                result = subprocess.run(command, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                manifest["joint_hand_card_count"] = 2
                manifest["joint_deals"][0]["reach"].append(entries[0])
                path.write_text(json.dumps(manifest), encoding="utf-8")
                result = subprocess.run(command, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn("duplicate joint reach", result.stderr)
                manifest["joint_deals"][0]["reach"].pop()
                manifest["chance_weights"] = {}
                path.write_text(json.dumps(manifest), encoding="utf-8")
                result = subprocess.run(command, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
