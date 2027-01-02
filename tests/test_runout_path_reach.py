import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from fractions import Fraction as F
from pathlib import Path

from research.runout_strategy_reports.__main__ import joint_deals
from research.runout_strategy_reports.joint_chance import ordered_runout_distribution
from research.runout_strategy_reports.path_reach import path_reach
from research.runout_strategy_reports.report import Decision, Identity

ROOT = Path(__file__).resolve().parents[1]
PREFIX = ((0, "check"), (1, "bet:1pot"))


def path(cards, a, b):
    return {"cards": list(cards), "actions": [
        {"seat": 0, "action": "check", "probability": a},
        {"seat": 1, "action": "bet:1pot", "probability": b}]}


class PathReachTests(unittest.TestCase):
    def test_product_and_identity_validation(self):
        self.assertEqual(path_reach([path((3, 4), "1/2", "2/3")], PREFIX, True), {(3, 4): F(1, 3)})
        for bad in (path((3,), -1, 1), path((3,), "NaN", 1), path((3,), True, 1),
                    path((3,), 2, 1), path((3, 4), 1, 1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                path_reach([bad], PREFIX, False)
        bad = path((3,), 1, 1)
        bad["actions"][0]["seat"] = 1
        with self.assertRaisesRegex(ValueError, "prefix"):
            path_reach([bad], PREFIX, False)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            path_reach([path((3,), 1, 1)] * 2, PREFIX, False)

    def test_ordered_deal_oracle(self):
        board, dead = (0, 1, 2), tuple(range(13, 52))
        identity = Identity("tree", "family", "generation", "plo4", PREFIX, 0,
                            "river", board, ("fold", "call"), "chips", "reach")
        rows = []
        for pockets, weight, probs in (
            ([[3, 4, 5, 6], [7, 8, 9, 10]], 1, ("1/2", "2/3")),
            ([[3, 4, 5, 7], [6, 8, 9, 11]], 3, ("1/4", "1/2"))):
            private = set(sum(pockets, []))
            legal = [(a, b) for a in range(3, 13) for b in range(3, 13)
                     if a != b and a not in private and b not in private]
            rows.append({"pockets": pockets, "weight": weight,
                         "action_paths": [path(pair, *probs) for pair in legal]})
        deals = joint_deals(rows, True, identity)
        turns, rivers, reach = ordered_runout_distribution(board, dead, deals, hand_card_count=4)
        # Card 12 is always available, card 10 is available only in the second deal.
        self.assertEqual(turns[12] * rivers[12][10], F(3, 8))
        self.assertEqual(reach[12, 10], F(1, 8))
        self.assertEqual(turns[12] * rivers[12][11], F(1, 8))
        self.assertEqual(reach[12, 11], F(1, 3))
        rows[0]["reach"] = []
        with self.assertRaisesRegex(ValueError, "exclusively"):
            joint_deals(rows, True, identity)

    def test_cli_matches_declared_reach(self):
        board, dead = (0, 1, 2), tuple(range(9, 52))
        identity = Identity("tree", "family", "generation", "nlhe", PREFIX, 0,
                            "turn", board, ("fold", "call"), "chips", "reach")
        child = replace(identity, board=board + (8,))
        data = {"schema": "pe-reach-input/v1", "mode": "next_card",
                "board": board, "dead": dead, "template": asdict(identity),
                "joint_hand_card_count": 2,
                "joint_deals": [{"pockets": [[3, 4], [5, 6]], "weight": 1,
                                 "action_paths": [path((7,), "1/2", "1/2"),
                                                  path((8,), "1/2", "1/2")]}],
                "rows": [{"id": 8, "decision": asdict(Decision(child, (0.4, 0.6), None))}]}
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "manifest.json"
            def run():
                manifest.write_text(json.dumps(data))
                return subprocess.run([sys.executable, "-m", "research.runout_strategy_reports",
                                       str(manifest)], cwd=ROOT, capture_output=True, text=True)
            result = run()
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["rows"][0]["reach"], 0.25)
            self.assertEqual(report["reach_evidence"], "product_of_declared_conditional_action_probabilities/v1")
            data["joint_deals"][0]["action_paths"].pop()
            self.assertNotEqual(run().returncode, 0)


if __name__ == "__main__":
    unittest.main()
