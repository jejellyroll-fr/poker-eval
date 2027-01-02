import copy
import json
import tempfile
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
    def test_certificate_metadata_is_checked(self):
        cert = json.loads(REPORT.read_text())["splits"][0]["checkpoints"][0]["certificate"]
        with patch.object(comparison, "verify", return_value=cert):
            comparison.check_certificate(None, None, cert)
            for field in ("nodes", "information_states", "lp_agreement_tolerance"):
                altered = copy.deepcopy(cert)
                altered[field] = None
                with self.assertRaisesRegex(ValueError, "metadata mismatch"):
                    comparison.check_certificate(None, None, altered)

    def test_local_binary_and_build_must_match(self):
        manifest, fixture_hash = comparison.load_manifest(FIXTURE)
        report = json.loads(REPORT.read_text())
        with tempfile.TemporaryDirectory() as temp, patch.object(comparison, "audit_transfer"):
            binary = Path(temp) / "native"
            binary.write_bytes(b"other binary")
            with self.assertRaisesRegex(ValueError, "binary or build identity"):
                comparison.audit_report(report, manifest, fixture_hash, TRANSFER.read_bytes(), binary)
            with patch.object(comparison, "sha", side_effect=[report["transfer_sha256"], report["binary_sha256"]]), \
                    patch.object(comparison, "build_identity", return_value=None):
                with self.assertRaisesRegex(ValueError, "binary or build identity"):
                    comparison.audit_report(report, manifest, fixture_hash, TRANSFER.read_bytes(), binary)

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
