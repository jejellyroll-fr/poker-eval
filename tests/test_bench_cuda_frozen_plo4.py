import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "bench_cuda_frozen_plo4", Path(__file__).resolve().parents[1] / "tools/bench_cuda_frozen_plo4.py")
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)


class CampaignTests(unittest.TestCase):
    def test_snapshot_is_independent_of_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source"
            source.write_bytes(b"first range")
            args, hashes = bench.snapshot_ranges(["@" + str(source), "literal"], root)
            source.write_bytes(b"changed")
            self.assertEqual(Path(args[0][1:]).read_bytes(), b"first range")
            self.assertEqual(args[1], "literal")
            self.assertEqual(hashes[0], bench.sha(Path(args[0][1:])))

    def test_missing_binary_keeps_summary_and_fails_campaign(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lane, cert = root / "lane", root / "cert"
            lane.write_bytes(b"lane")
            cert.write_bytes(b"cert")

            def measure(args, backend, folder):
                lane.unlink()
                return {"status": "certified", "range_hashes": ["a", "b"]}

            argv = ["bench", "--lane", str(lane), "--certifier", str(cert), "--output",
                    str(root / "out"), "--range0", "a", "--range1", "b",
                    "--backends", "cpu", "--repeats", "1"]
            with patch.object(sys, "argv", argv), patch.object(bench, "measure", side_effect=measure):
                self.assertEqual(bench.main(), 1)
            report = json.loads((root / "out/summary.json").read_text())
            self.assertFalse(report["complete"])
            self.assertIn("lane", report["integrity_errors"])
            self.assertEqual(len(report["runs"]), 1)

    def test_cross_repeat_range_drift_fails_campaign(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "binary"
            binary.write_bytes(b"binary")
            rows = [{"status": "certified", "range_hashes": [str(i), "b"]} for i in range(2)]
            argv = ["bench", "--lane", str(binary), "--certifier", str(binary),
                    "--output", str(root / "out"), "--range0", "a", "--range1", "b",
                    "--backends", "cpu", "--repeats", "2"]
            with patch.object(sys, "argv", argv), patch.object(bench, "measure", side_effect=rows):
                self.assertEqual(bench.main(), 1)
            report = json.loads((root / "out/summary.json").read_text())
            self.assertIn("ranges", report["integrity_errors"])


if __name__ == "__main__":
    unittest.main()
