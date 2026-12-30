"""Exercise the synthetic river dry-run CLI without starting a solver."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = str(Path(sys.argv.pop(1)).resolve())


class RiverPreflightCliTests(unittest.TestCase):
    def run_cli(self, *args, cwd=None):
        result = subprocess.run([CLI, *map(str, args)], cwd=cwd, text=True,
                                capture_output=True, check=False)
        return result, json.loads(result.stdout) if result.stdout else None

    def test_asymmetric_ranges_and_budget_boundary(self):
        result, report = self.run_cli("--model", "nlhe", "--seat0-combos", 2,
                                      "--seat1-combos", 3, "--precision", "f32")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["combos"], [2, 3])
        self.assertEqual(report["slots"], 20)
        self.assertEqual(report["precision"], "f32")
        peak = report["budgeted_host_bytes"]
        self.assertEqual(self.run_cli("--seat0-combos", 2, "--seat1-combos", 3,
                                      "--precision", "f32", "--host-bytes", peak)[0].returncode, 0)
        result, report = self.run_cli("--seat0-combos", 2, "--seat1-combos", 3,
                                      "--precision", "f32", "--host-bytes", peak - 1)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(report["verdict"], "exceeds")

    def test_unknown_and_unavailable_are_indeterminate(self):
        for args in (("--traversal", "sampled"), ("--precision", "mixed"),
                     ("--device", "metal"), ("--locked-bytes", 2**64 - 1),
                     ("--locked-bytes", 2**64 - 2)):
            with self.subTest(args=args):
                result, report = self.run_cli(*args)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(report["verdict"], "indeterminate")

    def test_unified_memory_counts_shared_allocation_once(self):
        args = ("--device", "metal", "--device-available", 1, "--unified", 1,
                "--host-bytes", 16 << 30, "--thread-bytes", 8 << 30,
                "--device-extra-bytes", 8 << 30)
        result, report = self.run_cli(*args, "--shared-bytes", 8 << 30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["shared_bytes"], 8 << 30)
        result, report = self.run_cli(*args, "--shared-bytes", 0)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(report["verdict"], "exceeds")

    def test_invalid_inputs_and_no_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            for args in (("--seat0-combos", 0), ("--seat1-combos", 1327),
                         ("--host-bytes", "-1"), ("--host-bytes", "18446744073709551616"),
                         ("--unified", 2), ("--device", "unknown")):
                with self.subTest(args=args):
                    result, report = self.run_cli(*args, cwd=directory)
                    self.assertEqual(result.returncode, 1)
                    self.assertIsNone(report)
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
