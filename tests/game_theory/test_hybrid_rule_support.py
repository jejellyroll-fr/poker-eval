import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import hybrid_rule_support as diagnostic


class HybridRuleSupportTest(unittest.TestCase):
    def test_frozen_report_and_exclusive_counts(self):
        expected = json.loads((ROOT / "research/strategy_generalization/results/hybrid-rule-support-v2.json").read_text())
        result = diagnostic.report()
        self.assertEqual(result, expected)
        self.assertEqual(result["training"]["counts"]["changed"], 1)
        self.assertEqual(result["heldout"]["counts"]["changed"], 0)
        for split in ("training", "heldout"):
            counts = result[split]["counts"]
            node_total = sum(sum(node["counts"].values()) for node in result[split]["nodes"])
            self.assertEqual(sum(counts.values()), node_total)

    def test_no_rule_is_a_control(self):
        manifest, reference, _, donor, _ = diagnostic.load_inputs(ROOT)
        result = diagnostic.support(reference, donor, manifest["board"].split(","), diagnostic.RANGES, None)
        self.assertGreater(result["counts"]["no_rule"], 0)
        self.assertEqual(result["changed_cells"], [])

    def test_identical_vectors_are_reported_before_transition(self):
        manifest, reference, _, _, _ = diagnostic.load_inputs(ROOT)
        board = manifest["board"].split(",")
        hand = diagnostic.parse_weighted_range(diagnostic.RANGES[1], "range1")[0]
        category = diagnostic.omaha_best_value(hand["cards"], board)[0]
        row = next(r for r in reference["decisions"] if r["player"] == 1)
        rule = {"actions": row["action_ids"], "category": category, "from": "absent", "to": "absent"}
        result = diagnostic.support(reference, reference, board, diagnostic.RANGES, rule)
        self.assertGreater(result["counts"]["unchanged"], 0)
        self.assertEqual(result["counts"]["from_action"], 0)

    def test_invalid_inputs_leave_no_output(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "report.json"
            with patch.object(sys, "argv", ["support", "--output", str(output)]), \
                    patch.object(diagnostic, "report", side_effect=ValueError("invalid input")):
                with self.assertRaises(ValueError):
                    diagnostic.main()
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
