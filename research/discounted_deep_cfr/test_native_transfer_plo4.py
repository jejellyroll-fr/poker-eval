import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from research.discounted_deep_cfr import native_transfer_plo4 as comparison

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/sequence_form/fixtures/plo4_transfer_v1.json"
RESULTS = ROOT / "research/discounted_deep_cfr/results"
TRANSFER = RESULTS / "plo4-transfer-v1.json"
REPORT = RESULTS / "native-plo4-transfer-v1.json"


class NativeTransferTest(unittest.TestCase):
    def test_archived_certificates_and_summary(self):
        manifest, fixture_hash = comparison.load_manifest(FIXTURE)
        report = json.loads(REPORT.read_text())
        self.assertEqual(comparison.audit_report(report, manifest, fixture_hash, TRANSFER.read_bytes()), 28)

    def test_rejects_mismatched_policy_and_summary(self):
        manifest, fixture_hash = comparison.load_manifest(FIXTURE)
        report = json.loads(REPORT.read_text())
        source = TRANSFER.read_bytes()
        with patch.object(comparison, "audit_transfer"):
            broken = copy.deepcopy(report)
            broken["splits"][0]["checkpoints"][0]["policy"][0]["actions"][0]["probability"] += 0.1
            with self.assertRaisesRegex(ValueError, "policy hash mismatch"):
                comparison.audit_report(broken, manifest, fixture_hash, source)
            broken = copy.deepcopy(report)
            broken["summary"][0]["native"][0]["pot_fraction"] += 0.1
            with self.assertRaisesRegex(ValueError, "summary mismatch"):
                comparison.audit_report(broken, manifest, fixture_hash, source)
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                comparison.audit_report(report, manifest, fixture_hash, source + b" ")


if __name__ == "__main__":
    unittest.main()
