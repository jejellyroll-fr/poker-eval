"""Checks the recorded runtime evidence and optionally the native driver."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from benchmarks.solver.river_runtime_memory import run_case

REPORT = Path(__file__).resolve().parents[1] / "benchmarks/solver/river_runtime_memory_macos_arm64.json"
BINARY = os.environ.get("PE_PLO4_LANE_A")


class RiverRuntimeMemory(unittest.TestCase):
    def test_recorded_accounting(self):
        report = json.loads(REPORT.read_text())
        self.assertEqual(report["schema"], "river-runtime-memory/v1")
        self.assertEqual(len(report["rows"]), 24)
        self.assertEqual(len({(r["tree"], r["combos_per_seat"], r["precision"])
                              for r in report["rows"]}), 24)
        for row in report["rows"]:
            with self.subTest(tree=row["tree"], width=row["combos_per_seat"], precision=row["precision"]):
                self.assertEqual(row["estimated_host_peak_bytes"],
                                 sum(row[key] for key in ("estimated_storage_bytes",
                                     "estimated_span_peak_bytes", "estimated_scratch_bytes",
                                     "estimated_thread_bytes", "estimated_terminal_bytes")))
                self.assertEqual(row["storage_allowance_headroom_bytes"],
                                 row["estimated_storage_bytes"] + row["estimated_span_peak_bytes"]
                                 - row["measured_storage_bytes"])
                self.assertGreaterEqual(row["storage_allowance_headroom_bytes"], 0)
                self.assertEqual(row["rss_minus_host_estimate_bytes"],
                                 row["process_peak_rss_bytes"] - row["estimated_host_peak_bytes"])
                self.assertTrue(row["budget_boundary_verified"] and row["guard_refused"])

    @unittest.skipUnless(BINARY, "set PE_PLO4_LANE_A to the built native driver")
    def test_native_boundaries(self):
        with tempfile.TemporaryDirectory() as cwd:
            for precision in ("f64", "fixed16"):
                row = run_case(Path(BINARY).resolve(strict=True), "multi_size_raise", 32, precision, cwd)
                self.assertTrue(row["guard_refused"])
                self.assertGreaterEqual(row["storage_allowance_headroom_bytes"], 0)
            self.assertEqual(list(Path(cwd).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
