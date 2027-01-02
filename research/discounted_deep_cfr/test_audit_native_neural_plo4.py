import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from research.discounted_deep_cfr.audit_native_neural_plo4 import audit

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/sequence_form/fixtures/weighted_plo4_showdown_v1.json"
ARCHIVE = ROOT / "research/discounted_deep_cfr/results/native-neural-plo4-v1"


class NativeNeuralAuditTests(unittest.TestCase):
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
