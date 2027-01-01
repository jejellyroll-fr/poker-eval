import importlib.util
import json
import sys
import tempfile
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
        self.assertEqual(report["historical_conflicts"], [])

    def test_historical_board_conflict_and_digest_guard(self):
        source = json.loads((FIXTURE.parent / audit.HISTORICAL["v2"][0]).read_text())
        board = audit.cards(source["contexts"][0]["board"], 5)
        records = {"new": ("validation", {"board": audit.digest(audit.board_key(board)),
                                           "opponent_weighted_range": "unused"})}
        conflicts = audit.historical_conflicts(records, FIXTURE.parent)
        self.assertTrue(any(c["historical_generation"] == "v2" and c["kind"] == "board"
                            for c in conflicts))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / audit.HISTORICAL["v2"][0]
            path.write_text("{}")
            with self.assertRaises(ValueError):
                audit.historical_conflicts(records, Path(directory))


if __name__ == "__main__":
    unittest.main()
