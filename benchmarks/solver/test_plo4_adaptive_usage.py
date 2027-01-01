"""Optional native integration test for adaptive usage in the matrix."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.environ.get("PE_PLO4_LANE_A") and os.environ.get("PE_PLO4_CERTIFY"),
                     "set PE_PLO4_LANE_A and PE_PLO4_CERTIFY")
class AdaptiveUsageTest(unittest.TestCase):
    def test_matrix_reports_usage_only_for_adaptive(self):
        script = Path(__file__).with_name("plo4_time_to_target.py")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "matrix.json"
            subprocess.run(
                [sys.executable, str(script), "--matrix",
                 "--solver", os.environ["PE_PLO4_LANE_A"],
                 "--certify", os.environ["PE_PLO4_CERTIFY"],
                 "--spot", "k9_certified", "--methods", "cfr_plus",
                 "--combos", "128", "--seeds", "11", "--precisions", "f64,adaptive",
                 "--backends", "cpu_ref", "--simd-kernels", "scalar", "--threads", "1",
                 "--traversals", "full-vector", "--targets", "3000",
                 "--iterations", "200", "--interval", "20", "--warmups", "0",
                 "--repeats", "1", "--output", str(output)],
                check=True, capture_output=True, text=True,
            )
            cells = {c["precision"]: c for c in json.loads(output.read_text())["cells"]}
        self.assertTrue(all(c["valid"] for c in cells.values()))
        usage = cells["adaptive"]["runs"][0]["adaptive_usage"]
        total = sum(usage[k] for k in ("fixed16_commits", "f32_commits", "f64_commits"))
        self.assertGreater(total, 0)
        self.assertGreater(usage["controller_bytes"], 0)
        self.assertLessEqual(usage["f64_fallbacks"], usage["f64_commits"])
        self.assertIsNone(cells["f64"]["runs"][0]["adaptive_usage"])
        self.assertAlmostEqual(
            cells["adaptive"]["metrics"]["adaptive_f64_commit_fraction"]["median"],
            usage["f64_commits"] / total,
        )


if __name__ == "__main__":
    unittest.main()
