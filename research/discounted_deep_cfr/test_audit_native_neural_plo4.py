import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from research.discounted_deep_cfr.audit_native_neural_plo4 import audit
from research.discounted_deep_cfr.compare_native_neural_plo4 import validate_resources

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/sequence_form/fixtures/weighted_plo4_showdown_v1.json"
ARCHIVE = ROOT / "research/discounted_deep_cfr/results/native-neural-plo4-v1"


class NativeNeuralAuditTests(unittest.TestCase):
    def test_resource_measurements_must_fit_the_process_wall(self):
        native = {"peak_worker_rss_native": 100, "peak_child_rss_native": 50, "peak_rss_unit": "bytes"}
        point = {"native_process_seconds": 0.4, "independent_verification_seconds": 0.1}
        self.assertEqual(validate_resources("native", native, point, 0.6)["worker"], 100)
        for invalid in (-1, float("nan"), float("inf"), 1):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "timing"):
                validate_resources("native", native, {**point, "native_process_seconds": invalid}, 0.6)
        with self.assertRaisesRegex(ValueError, "memory"):
            validate_resources("native", {**native, "peak_child_rss_native": -1}, point, 0.6)
        neural = {"peak_rss_native": 100, "peak_rss_unit": "KiB"}
        timing = {"solve_seconds": 0.4, "policy_export_seconds": 0.1, "certification_seconds": 0.2}
        with self.assertRaisesRegex(ValueError, "timing"):
            validate_resources("neural", neural, timing, 0.6)
        self.assertEqual(validate_resources("neural", neural, timing, 0.8)["unit"], "KiB")

    def test_summary_memory_and_source_certificate_are_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "results"
            shutil.copytree(ARCHIVE, folder)
            summary_path = folder / "summary.json"
            original = json.loads(summary_path.read_text())
            summary = json.loads(summary_path.read_text())
            summary["runs"]["native"][0]["memory"]["worker"] += 1
            summary_path.write_text(json.dumps(summary))
            with self.assertRaisesRegex(ValueError, "memory differs"):
                audit(FIXTURE, folder)
            summary = original
            report_path = folder / "native-1/report.json"
            report = json.loads(report_path.read_text())
            report["checkpoints"][0]["independent_check"]["profile_value_player_0"] += 1
            report_path.write_text(json.dumps(report))
            summary["runs"]["native"][0]["report_sha256"] = hashlib.sha256(report_path.read_bytes()).hexdigest()
            summary_path.write_text(json.dumps(summary))
            with self.assertRaisesRegex(ValueError, "certificate differs"):
                audit(FIXTURE, folder)


if __name__ == "__main__":
    unittest.main()
