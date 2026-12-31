import importlib.util
import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import factorial_split_audit as audit

FIXTURE = MODULE / "fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
REPORT = MODULE / "results/factorial-split-audit-v1/report.json"


class SplitAuditTests(unittest.TestCase):
    def test_suit_permutations_order_and_weight_scale(self):
        board = ("Ac", "Kd", "Qh", "Js", "2c")
        swap = dict(zip("cdhs", "hsdc"))
        changed = tuple(audit.mapped(board, swap)[i:i+2] for i in range(0, 10, 2))
        self.assertEqual(audit.board_key(board), audit.board_key(changed))
        rows = ((("Ac", "Kd", "Qh", "Js"), Fraction(1)),
                (("2c", "3d", "4h", "5s"), Fraction(2)))
        permuted = tuple((tuple(audit.mapped(h, swap)[i:i+2] for i in range(0, 8, 2)), w * 7)
                         for h, w in reversed(rows))
        self.assertEqual(audit.range_key(rows), audit.range_key(permuted))

    def test_conflicts_only_across_splits(self):
        records = {"a": ("development", {"board": "x"}),
                   "b": ("development", {"board": "x"}),
                   "c": ("validation", {"board": "y"})}
        self.assertEqual(audit.find_conflicts(records), [])
        records["c"] = ("validation", {"board": "x"})
        conflict = audit.find_conflicts(records)
        self.assertEqual(conflict[0]["contexts_by_split"], {"development": ["a", "b"], "validation": ["c"]})

    def test_frozen_report_and_digest(self):
        report = audit.build_report(FIXTURE)
        self.assertEqual(report, json.loads(REPORT.read_text()))
        self.assertEqual(report["status"], "NO_EXACT_CROSS_SPLIT_CONFLICTS")
        self.assertEqual(report["context_counts"], dict.fromkeys(audit.SPLITS, 50))


if __name__ == "__main__":
    unittest.main()
