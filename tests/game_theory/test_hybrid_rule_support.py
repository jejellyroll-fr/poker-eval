import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import hybrid_rule_support as diagnostic


class HybridRuleSupportTest(unittest.TestCase):
    def test_frozen_report_and_exclusive_counts(self):
        expected = json.loads((ROOT / "research/strategy_generalization/results/hybrid-rule-support-v1.json").read_text())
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


if __name__ == "__main__":
    unittest.main()
