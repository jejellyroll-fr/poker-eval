"""Integration contract for checkpoint-sampled PLO4 storage accounting."""
import json
import os
import subprocess
import unittest


@unittest.skipUnless(os.environ.get("PE_PLO4_LANE_A"), "set PE_PLO4_LANE_A to the native executable")
class StoragePeakTest(unittest.TestCase):
    def test_native_checkpoint_peak(self):
        for precision in ("f64", "adaptive"):
            with self.subTest(precision=precision):
                result = subprocess.run(
                    [os.environ["PE_PLO4_LANE_A"], "--board", "Ks9d4c2hTs",
                     "--combos", "64", "--iterations", "20",
                     "--exploitability-interval", "10", "--precision", precision],
                    check=True, capture_output=True, text=True,
                )
                report = json.loads(result.stdout)
                metrics = report["metrics"]
                checkpoints = report["checkpoints"]
                self.assertGreater(len(checkpoints), 0)
                self.assertEqual(metrics["storage_peak_scope"], "exact_br_checkpoints_and_final")
                self.assertEqual(
                    metrics["sampled_peak_storage_bytes"],
                    max([metrics["storage_bytes"]] + [c["storage_bytes"] for c in checkpoints]),
                )
                for checkpoint in checkpoints:
                    self.assertGreater(checkpoint["storage_bytes"], 0)
                    tiers = checkpoint["adaptive_tier_blocks"]
                    self.assertEqual(set(tiers), {"fixed16", "f32", "f64"})
                    if precision == "adaptive":
                        self.assertGreater(sum(tiers.values()), 0)
                    else:
                        self.assertEqual(sum(tiers.values()), 0)


if __name__ == "__main__":
    unittest.main()
