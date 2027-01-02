import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import audit_safety_root_ev as audit


class SafetyRootAuditTest(unittest.TestCase):
    def test_training_opponent_hash_and_context(self):
        manifest, _, _, _, training = audit.load_inputs(ROOT)
        audit.validate_training_opponents(manifest, training, audit.RANGES)
        broken = copy.deepcopy(training)
        name = next(iter(broken["model_provenance"]))
        broken["model_provenance"][name]["policy_hash"] = "stale"
        with self.assertRaisesRegex(ValueError, "provenance hash"):
            audit.validate_training_opponents(manifest, broken, audit.RANGES)
        broken = copy.deepcopy(training)
        broken["opponent_model_policy_documents"][name]["board"][0] = "2c"
        with self.assertRaises(ValueError):
            audit.validate_training_opponents(manifest, broken, audit.RANGES)

    def test_native_scope_and_report_coverage(self):
        folder = MODULE / "results/safety-semantic-holdout-v1"
        path = next((folder / "certificates").glob("*.json"))
        cert = json.loads(path.read_text())
        saved = json.loads((folder / "policies" / path.name).read_text())
        tree = {"tree_hash": cert["tree_hash"], "board": ",".join(saved["board"])}
        audit.validate_native_certificate(cert, saved, saved, tree)
        for field, value in (("schema", "other"), ("board", "2c3c4c5c6c"), ("mode", "sampled")):
            broken = copy.deepcopy(cert)
            broken[field] = value
            with self.assertRaisesRegex(ValueError, "identity or scope"):
                audit.validate_native_certificate(broken, saved, saved, tree)
        broken = copy.deepcopy(cert)
        broken["exactness_scope"]["all_legal_deviations"] = 1
        with self.assertRaisesRegex(ValueError, "identity or scope"):
            audit.validate_native_certificate(broken, saved, saved, tree)
        report = json.loads((folder / "report.json").read_text())
        report["training_ev"]["extra"] = {}
        with self.assertRaisesRegex(ValueError, "candidate coverage"):
            audit.audit(ROOT, report)


if __name__ == "__main__":
    unittest.main()
