import copy
import json
import tempfile
import unittest
from pathlib import Path

from research.strategy_interop.evaluate_neural_transfer import check_source_export, fixture_split
from research.strategy_interop.summarize_neural_transfer import summarize


class NeuralTransferTest(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1] / "sequence_form" / "fixtures"
        self.source = json.loads((root / "weighted_nlhe_river_v1.json").read_text())
        self.board = json.loads((root / "weighted_nlhe_river_heldout_board_v1.json").read_text())
        self.ranges = json.loads((root / "weighted_nlhe_river_heldout_ranges_v1.json").read_text())

    def test_splits(self):
        self.assertEqual(fixture_split(self.source, self.board)["shared_private_hands"], 4)
        self.assertTrue(fixture_split(self.source, self.ranges)["all_private_hands_held_out"])
        same = copy.deepcopy(self.source)
        same["game"]["board_cards"] = [card.lower() for card in reversed(same["game"]["board_cards"])]
        with self.assertRaises(ValueError):
            fixture_split(self.source, same)
        changed = copy.deepcopy(self.board)
        changed["parameters"]["potSize"] += 1
        with self.assertRaises(ValueError):
            fixture_split(self.source, changed)

    def test_source_export_must_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "policy.json"
            path.write_text(json.dumps([{"player": 0, "information_state": "x", "actions": [
                {"action": 1, "probability": 0.25}, {"action": 2, "probability": 0.75}]}]))
            check_source_export({(0, "x"): {1: 0.25, 2: 0.75}}, path)
            with self.assertRaises(ValueError):
                check_source_export({(0, "x"): {1: 0.5, 2: 0.5}}, path)

    def test_summary_requires_distinct_matching_runs(self):
        run = {"algorithm": "nfsp", "config": {"seed": 1, "episodes": 10}, "source_fixture_sha256": "a",
               "training_seconds": 1, "source_costs": {"peak_rss_native": 2, "peak_rss_unit": "KiB",
               "checkpoint_bytes": 4}, "peak_rss_native": 3, "peak_rss_unit": "bytes", "targets": [
                   {"fixture": {"fixture_sha256": "b"}, "split": {}, "exploitability": 2,
                    "policy_export_seconds": 1, "network_forward_seconds": 1, "exact_br_seconds": 1}]}
        second = copy.deepcopy(run)
        second["config"]["seed"] = 2
        second["targets"][0]["exploitability"] = 4
        result = summarize([run, second])
        self.assertEqual(result["targets"][0]["metrics"]["exploitability"]["mean"], 3)
        self.assertEqual(result["training_peak_rss_bytes"]["mean"], 2048)
        with self.assertRaises(ValueError):
            summarize([run, run])
        second["config"]["episodes"] = 11
        with self.assertRaises(ValueError):
            summarize([run, second])


if __name__ == "__main__":
    unittest.main()
