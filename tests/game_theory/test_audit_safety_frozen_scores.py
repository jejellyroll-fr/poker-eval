import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import audit_safety_frozen_scores as audit
import audit_safety_root_ev as root_audit

REPORT = ROOT / "research/strategy_generalization/results/safety-semantic-holdout-v1/report.json"


class FrozenSafetyAuditTest(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(REPORT.read_text())

    def test_archived_scores_and_certificates(self):
        self.assertEqual(audit.audit(self.report)["constrained_scenarios"], 5)

    def test_root_ev_reconstruction(self):
        counts = root_audit.audit(ROOT, self.report)["counts"]
        self.assertEqual(counts["training"], 40)
        self.assertEqual(counts["heldout"], 10)
        self.assertEqual(counts["native_certificates"], 10)

    def test_root_ev_rejects_forged_values_and_missing_evidence(self):
        broken = copy.deepcopy(self.report)
        model = next(iter(broken["training_ev"]["r0"]))
        broken["training_ev"]["r0"][model] += 1
        with self.assertRaisesRegex(ValueError, "root EV differs"):
            root_audit.audit(ROOT, broken)
        broken = copy.deepcopy(self.report)
        broken["heldout_policies"]["r0"]["native_certificate_sha256"]["target_solver"] = None
        with self.assertRaisesRegex(ValueError, "certificate omitted"):
            root_audit.audit(ROOT, broken)

    def test_root_ev_rejects_extra_candidate_and_certificate_entries(self):
        broken = copy.deepcopy(self.report)
        broken["training_ev"]["unexpected"] = {}
        with self.assertRaisesRegex(ValueError, "candidate coverage"):
            root_audit.audit(ROOT, broken)
        broken = copy.deepcopy(self.report)
        broken["heldout_policies"]["r0"]["native_certificate_sha256"]["unexpected"] = None
        with self.assertRaisesRegex(ValueError, "certificate coverage"):
            root_audit.audit(ROOT, broken)

    def test_rejects_matrix_and_score_tampering(self):
        broken = copy.deepcopy(self.report)
        broken["training_ev"]["r0"][next(iter(broken["training_ev"]["r0"]))] += 1
        with self.assertRaisesRegex(ValueError, "digest"):
            audit.audit(broken)
        broken = copy.deepcopy(self.report)
        scenario = next(k for k, v in broken["heldout_scores"].items() if v is not None)
        model = next(iter(broken["heldout_scores"][scenario]))
        broken["heldout_scores"][scenario][model]["ev_chips"] = "999"
        with self.assertRaisesRegex(ValueError, "score mismatch"):
            audit.audit(broken)

    def test_rejects_invalid_training_certificate(self):
        solution = self.report["training_solutions"]["regret_1.5"]
        solution["dual"]["upper_bound_chips"] = "999"
        with self.assertRaisesRegex(ValueError, "duality gap"):
            audit.audit(self.report)

    def test_rejects_forged_baselines_even_with_matching_heldout_scores(self):
        for name in ("nominal_pure", "pure_minimax", "mixed_minimax"):
            with self.subTest(name=name):
                broken = copy.deepcopy(self.report)
                solution = broken["training_baselines"][name]
                solution["weights"] = {c: str(int(c == "r0")) for c in broken["training_ev"]}
                broken["heldout_baseline_scores"][name] = audit.score_independently(
                    broken["heldout_ev"], solution, broken["training_nominal_pure"], None)
                with self.assertRaisesRegex(ValueError, "baseline"):
                    audit.audit(broken)

    def test_rejects_missing_baseline(self):
        del self.report["training_baselines"]["mixed_minimax"]
        del self.report["heldout_baseline_scores"]["mixed_minimax"]
        with self.assertRaisesRegex(ValueError, "baseline identity"):
            audit.audit(self.report)

    def test_rejects_missing_scenarios_and_false_metadata(self):
        broken = copy.deepcopy(self.report)
        for key in ("training_constraints", "training_solutions", "heldout_scores"):
            del broken[key]["regret_0.1"]
        with self.assertRaisesRegex(ValueError, "scenario mismatch"):
            audit.audit(broken)
        broken = copy.deepcopy(self.report)
        broken["training_solutions"]["regret_1.5"]["ev_floors_chips"] = {}
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            audit.audit(broken)
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            json.loads('{"a": 1, "a": 2}', object_pairs_hook=audit.unique_object)


if __name__ == "__main__":
    unittest.main()
