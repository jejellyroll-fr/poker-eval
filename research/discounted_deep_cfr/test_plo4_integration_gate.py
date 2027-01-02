import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research.discounted_deep_cfr import plo4_integration_gate as gate


class IntegrationGateTests(unittest.TestCase):
    def test_frozen_report_reproduces(self):
        report = gate.build()
        expected = json.loads((gate.RESULTS / "plo4-integration-gate-v1.json").read_text())
        self.assertEqual(report, expected)
        self.assertEqual(report["decision"], "NO_GO")
        self.assertEqual(report["verified_policy_hash_counts"], {"time": 48, "transfer": 84})
        self.assertEqual(sum(g["target_hits"] for g in report["groups"]), 0)

    def test_invalid_certificates_are_rejected(self):
        good = {"sequence_form_exploitability": 0.2, "openspiel_exploitability": 0.2}
        gate.check_certificate(good, 0.1, 2)
        for cert, quality, pot in ((good, 0.2, 2), (good, 0.1, 0),
                                   ({**good, "openspiel_exploitability": 0.3}, 0.1, 2),
                                   ({**good, "sequence_form_exploitability": float("nan")}, 0.1, 2)):
            with self.assertRaises(ValueError):
                gate.check_certificate(cert, quality, pot)

    def test_missing_and_duplicate_runs_are_rejected(self):
        with self.assertRaises(ValueError):
            gate.identities([])
        rows = [{"variant": v, "baseline": b, "seed": s}
                for v in gate.VARIANTS for b in gate.BASELINES for s in gate.SEEDS]
        gate.identities(rows)
        with self.assertRaises(ValueError):
            gate.identities(rows + [rows[0]])

    def test_publication_never_overwrites_evidence_or_follows_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"
            gate.publish_report(output, {"decision": "NO_GO"})
            original = output.read_bytes()
            with self.assertRaises(FileExistsError):
                gate.publish_report(output, {"decision": "changed"})
            self.assertEqual(output.read_bytes(), original)
            target = root / "absent.json"
            link = root / "link.json"
            link.symlink_to(target)
            with self.assertRaises(FileExistsError):
                gate.publish_report(link, {})
            self.assertFalse(target.exists())
            self.assertEqual(list(root.glob(".gate-*")), [])

    def test_changed_evidence_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "evidence.json").write_text("{}")
            with patch.object(gate, "EVIDENCE", {"example": ("evidence.json", "0" * 64)}):
                with self.assertRaises(ValueError):
                    gate.read_evidence(root)


if __name__ == "__main__":
    unittest.main()
