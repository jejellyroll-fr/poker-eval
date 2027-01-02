import copy
import importlib.util
import itertools
import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_DIR = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE_DIR))
import factorial_identifiability as audit

FIXTURE = MODULE_DIR / "fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
REPORT = MODULE_DIR / "results/factorial-identifiability-v1/report.json"
DIGEST = "840720cba3f617bfacd508570b6451ebedabf6c1193ef7c234d0f1879347cdd2"


class IdentifiabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE.read_bytes())
        cls.high, cls.low = cls.fixture["contexts"][:2]

    def test_exact_conditional_mass_and_response_bound(self):
        a, b = audit.inspect_context(self.high), audit.inspect_context(self.low)
        da, db = a["distribution"], b["distribution"]
        hands = sorted(set(da) | set(db))
        tv = sum(abs(da.get(h, 0) - db.get(h, 0)) for h in hands) / 2
        differences = [abs(sum((da.get(h, 0) - db.get(h, 0)) * x
                               for h, x in zip(hands, bits)))
                       for bits in itertools.product((0, 1), repeat=len(hands))]
        self.assertEqual(max(differences), tv)
        self.assertEqual(Fraction(audit.compare_pair(self.high, self.low)
                                  ["conditional_combo_total_variation"]), tv)
        self.assertEqual(sum(da.values()), 1)
        self.assertEqual(sum(db.values()), 1)

    def test_rejects_mismatched_and_corrupt_contexts(self):
        for field, value in (("pot", -1), ("hero_rank", [0]), ("raw_removed_range_mass", 0),
                             ("compatible_opponent_mass", 0), ("board", "AcAcAcAcAc")):
            bad = copy.deepcopy(self.low)
            bad[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit.compare_pair(self.high, bad)
        with self.assertRaises(ValueError):
            audit.compare_pair(self.low, self.high)

    def test_range_validation(self):
        board = audit.cards(self.high["board"], 5)
        for rows in ([], [{"hand": "AcAdAhAs", "weight": "-1"}],
                     [{"hand": "AcAdAhAs", "weight": "0"}],
                     [{"hand": "AcAdAhAs", "weight": "1"}] * 2):
            with self.assertRaises(ValueError):
                audit.parse_range(rows, board)

    def test_nonfinite_or_nonnumeric_mass_cannot_bypass_validation(self):
        for field in ("compatible_opponent_mass", "raw_removed_range_mass"):
            for value in (float("nan"), float("inf"), -float("inf"), True, "0", 10**400):
                bad = copy.deepcopy(self.high)
                bad[field] = value
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    audit.inspect_context(bad)

    def test_coverage_rejects_empty_missing_and_leaking_splits(self):
        contexts = self.fixture["contexts"]
        counts = self.fixture["counts"]
        audit.validate_coverage(contexts, counts)
        with self.assertRaisesRegex(ValueError, "every split"):
            audit.validate_coverage([], counts)
        missing = [c for c in contexts if not (
            c["split"] == "final_test" and c["design_slot"] == "negative_abstention_control_slot")]
        with self.assertRaisesRegex(ValueError, "every split"):
            audit.validate_coverage(missing, counts)
        leaking = copy.deepcopy(contexts)
        leaking[0]["board_family_id"] = next(c["board_family_id"] for c in contexts
                                             if c["split"] == "final_test")
        with self.assertRaisesRegex(ValueError, "overlaps splits"):
            audit.validate_coverage(leaking, counts)
        with self.assertRaisesRegex(ValueError, "declared coverage"):
            audit.validate_coverage(contexts, {**counts, "materialized_contexts": 0})

    def test_physical_isolation_rejects_renamed_suits_and_scaled_ranges(self):
        first = {"split": "development", "board": "2c3d4h5s6c", "hero_seat": 0,
                 "range1_rows": [{"hand": "AcKdQhJs", "weight": "1"}]}
        second = {"split": "final_test", "board": "2d3c4h5s6d", "hero_seat": 0,
                  "range1_rows": [{"hand": "AdKcQhJs", "weight": "2"}]}
        with self.assertRaisesRegex(ValueError, "suit-isomorphic board"):
            audit.validate_physical_split_isolation([first, second])
        second["board"] = "7c8d9hTsJc"
        with self.assertRaisesRegex(ValueError, "weighted opponent range"):
            audit.validate_physical_split_isolation([first, second])
        second["split"] = "development"
        audit.validate_physical_split_isolation([first, second])
        audit.validate_physical_split_isolation(self.fixture["contexts"])

    def test_frozen_report_and_digest_gate(self):
        with self.assertRaises(ValueError):
            audit.build_report(FIXTURE, "0" * 64)
        report = audit.build_report(FIXTURE, DIGEST)
        self.assertEqual(report, json.loads(REPORT.read_bytes()))
        self.assertEqual(len(report["pairs"]), 72)
        self.assertEqual(len(report["negative_control_ids"]), 6)
        for row in report["summary"].values():
            self.assertEqual(row["pairs"], row["positive_combo_tv"])


if __name__ == "__main__":
    unittest.main()
