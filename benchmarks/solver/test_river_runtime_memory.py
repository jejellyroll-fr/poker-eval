import json
from pathlib import Path
import unittest

from river_runtime_memory import TREE_COUNTS, account_storage

DATA = Path(__file__).with_name("river_runtime_memory_attribution_macos_arm64.json")


class RiverRuntimeMemoryTests(unittest.TestCase):
    def test_retained_metadata_is_not_double_counted(self):
        pre = {"storage_bytes": 100, "span_peak_bytes": 20}
        metrics = {"storage_bytes": 110, "storage_memory": {
            "retained_strategy_bytes": 80, "metadata_bytes": 30,
            "staging_bytes": 20, "allocator_overhead_bytes": 5}}
        result = account_storage(pre, metrics)
        self.assertEqual(result["measured_components"]["other_storage_bytes"], 5)
        self.assertEqual(result["storage_allowance_headroom_bytes"], 10)
        metrics["storage_memory"]["metadata_bytes"] = 81
        with self.assertRaises(ValueError):
            account_storage(pre, metrics)
        metrics["storage_memory"]["metadata_bytes"] = 30
        metrics["storage_bytes"] = 121
        with self.assertRaises(ValueError):
            account_storage(pre, metrics)

    def test_published_measurements(self):
        report = json.loads(DATA.read_text())
        self.assertEqual(report["schema"], "river-runtime-memory/v2")
        self.assertEqual(len(report["rows"]), 24)
        for row in report["rows"]:
            with self.subTest(tree=row["tree"], width=row["combos_per_seat"],
                              precision=row["precision"]):
                counts = TREE_COUNTS[row["tree"]]
                self.assertEqual(row["tree_counts"], counts)
                self.assertEqual(row["exact_slots"], counts["actions"] * row["combos_per_seat"])
                self.assertEqual(sum(row["estimated_host_components"].values()),
                                 row["estimated_host_peak_bytes"])
                self.assertEqual(sum(row["storage_accounting"]["measured_components"].values()),
                                 row["measured_storage_bytes"])
                self.assertEqual(row["rss_minus_host_estimate_bytes"],
                                 row["process_peak_rss_bytes"] - row["estimated_host_peak_bytes"])
                self.assertGreaterEqual(row["storage_allowance_headroom_bytes"], 0)
                self.assertTrue(row["guard_refused"] and row["budget_boundary_verified"])


if __name__ == "__main__":
    unittest.main()
