from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from matched_fit_transfer import evaluate


class MatchedFitTransferTests(unittest.TestCase):
    def test_matched_diagnostic_is_deterministic_and_fail_closed(self) -> None:
        first = evaluate()
        second = evaluate()
        self.assertEqual(first, second)
        self.assertEqual(first["node_count"], 20)
        self.assertEqual(first["candidate_family"],
                         "weighted-made-category-argmax-v1")
        self.assertEqual(first["tuning_attempts"], 0)
        self.assertIn("diagnostic", first["selection"])
        for node in first["nodes"]:
            self.assertEqual(node["target_fit"]["coverage"], 1.0)
            self.assertEqual(node["source_transfer"]["coverage"], 1.0)
            self.assertEqual(node["complexity"]["features"], 1)
            self.assertEqual(node["complexity"]["rules"],
                             len(node["common_categories"]))
            self.assertEqual(node["action_mapping"], {
                str(action): action
                for action in range(len(node["action_ids"]))
            })
        self.assertIn("no policy composition", first["limitations"][0])
        self.assertIn("fixed-opponent", first["limitations"][1])


if __name__ == "__main__":
    unittest.main()
