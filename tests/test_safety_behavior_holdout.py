import copy
import json
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(BASE))
from cross_validate_safety_selection import evaluate


class SafetyBehaviorHoldoutTest(unittest.TestCase):
    def setUp(self):
        self.matrix = {"a": {"m1": 4, "alias": 4, "m2": 0, "m3": 2},
                       "b": {"m1": 0, "alias": 0, "m2": 4, "m3": 2}}
        self.records = {m: {"behavioral_policy_hash": "sha256:" + digit * 64}
                        for m, digit in (("m1", "1"), ("alias", "1"), ("m2", "2"), ("m3", "3"))}

    def test_aliases_and_heldout_values_do_not_change_training(self):
        caps = (Fraction(4),)
        before = evaluate(self.matrix, self.records, caps)["folds"][0]
        changed = copy.deepcopy(self.matrix)
        changed["a"]["m1"] = changed["a"]["alias"] = -100
        after = evaluate(changed, self.records, caps)["folds"][0]
        self.assertEqual(before["heldout_models"], ["alias", "m1"])
        self.assertEqual(before["frozen_weights"], after["frozen_weights"])
        self.assertEqual(before["training_certificate"], after["training_certificate"])
        self.assertNotEqual(before["heldout_scores"], after["heldout_scores"])

    def test_infeasible_and_heldout_violations_are_distinct(self):
        report = evaluate(self.matrix, self.records, (Fraction(0), Fraction(2)))
        self.assertGreater(report["summary"]["0"]["infeasible_training_folds"], 0)
        self.assertGreater(report["summary"]["2"]["heldout_cap_violating_groups"], 0)
        with self.assertRaises(ValueError):
            evaluate(self.matrix, self.records, (Fraction(-1),))
        with self.assertRaises(ValueError):
            evaluate(self.matrix, {"m1": self.records["m1"]})

    def test_cli_preserves_existing_output_and_symlink(self):
        matrix = BASE / "results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            existing = root / "report.json"
            existing.write_text("frozen evidence")
            target = root / "missing.json"
            link = root / "link.json"
            link.symlink_to(target)
            for output in (existing, link):
                result = subprocess.run(
                    [sys.executable, str(BASE / "cross_validate_safety_selection.py"),
                     "--matrix", str(matrix), "--output", str(output)], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("fresh path", result.stderr)
            self.assertEqual(existing.read_text(), "frozen evidence")
            self.assertFalse(target.exists())
            self.assertEqual(list(root.glob(".minimax-*")), [])

    def test_published_report_reproduces(self):
        matrix = BASE / "results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json"
        published = BASE / "results/safety-behavior-holdout-v1/report.json"
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "report.json"
            subprocess.run([sys.executable, str(BASE / "cross_validate_safety_selection.py"),
                            "--matrix", str(matrix.relative_to(ROOT)), "--output", str(output)],
                           cwd=ROOT, check=True)
            self.assertEqual(json.loads(output.read_text()), json.loads(published.read_text()))


if __name__ == "__main__":
    unittest.main()
