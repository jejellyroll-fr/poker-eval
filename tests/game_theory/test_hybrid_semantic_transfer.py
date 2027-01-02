import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import hybrid_semantic_transfer as transfer
from hybrid_oracle_independent import RANGES, load_inputs
from verify_hybrid_semantic_native import verify

DATA = ROOT / "research/strategy_generalization/results/hybrid-semantic-transfer-v1"
HELD_RANGES = (
    "AcAdKsQd:2,AsKhJdJh:1,KcKdTs9h:0.5,8c8d6h6s:1",
    "AsAdQcQs:1,KhKcJcJd:2,TdTs8s8h:1,6c6d4h4s:0.5",
)


class HybridSemanticTransferTests(unittest.TestCase):
    def test_independent_rank_disagreement_is_rejected(self):
        manifest, reference, _, _, report = load_inputs(ROOT)
        with patch.object(transfer, "omaha_rank", return_value=(0,)):
            with self.assertRaisesRegex(ValueError, "independent traversal disagrees"):
                transfer.evaluate(manifest, reference, reference,
                                  report["opponent_model_policy_documents"], RANGES)

    def test_rules_change_only_matching_cells(self):
        manifest, reference, _, donor, _ = load_inputs(ROOT)
        original = copy.deepcopy(reference)
        board = manifest["board"].split(",")
        rules = transfer.candidate_rules(reference, donor, board, RANGES)
        self.assertTrue(rules)
        policy, changed = transfer.apply_rule(reference, donor, board, RANGES, rules[0])
        self.assertTrue(changed)
        self.assertEqual(reference, original)
        expected = {(cell["node"], cell["combo"]) for cell in changed}
        donor_rows = transfer._rows(donor)
        for row in policy["decisions"]:
            before = transfer._rows(reference)[row["node"]]
            for combo in range(policy["combo_width"]):
                actual = [v[combo] for v in row["probabilities"]]
                source = donor_rows[row["node"]] if (row["node"], combo) in expected else before
                self.assertEqual(actual, [v[combo] for v in source["probabilities"]])

    def test_invalid_identity_is_rejected(self):
        manifest, reference, _, donor, _ = load_inputs(ROOT)
        donor = copy.deepcopy(donor)
        donor["strategy_hash"] = "stale"
        with self.assertRaises(ValueError):
            transfer.apply_rule(reference, donor, manifest["board"].split(","), RANGES, None)

    def test_frozen_report_and_native_certificates(self):
        report = json.loads((DATA / "report.json").read_text())
        regenerated = transfer.run(ROOT, HELD_RANGES)
        regenerated["heldout_joint_policy_hashes"] = {
            key: value["strategy_hash"]
            for key, value in regenerated.pop("heldout_joint_policies").items()
        }
        transfer.compare_rebuilt(report, regenerated)
        self.assertEqual(verify(report, DATA), json.loads((DATA / "native-check.json").read_text()))
        with tempfile.TemporaryDirectory() as temporary:
            copied = Path(temporary) / "data"
            shutil.copytree(DATA, copied)
            path = copied / "certificates/selected-target_solver.json"
            certificate = json.loads(path.read_text())
            certificate["policy_value"]["chips"][1] += 1
            path.write_text(json.dumps(certificate))
            with self.assertRaises(ValueError):
                verify(report, copied)

    def test_composition_and_coverage(self):
        from solver_profiles import canonical_profile_hash
        manifest, reference, _, donor, _ = load_inputs(ROOT)
        board = manifest["board"].split(",")
        rule = transfer.candidate_rules(reference, donor, board, RANGES)[0]
        coverage = transfer.rule_coverage(reference, donor, board, RANGES, rule)
        _, changes = transfer.apply_rule(reference, donor, board, RANGES, rule)
        self.assertEqual(coverage["transition_cells"], len(changes))
        invalid = copy.deepcopy(donor)
        row = next(r for r in invalid["decisions"] if r["player"] == 0 and len(r["action_ids"]) > 1)
        row["action_ids"].reverse()
        row["probabilities"].reverse()
        invalid["strategy_hash"] = canonical_profile_hash(invalid)
        with self.assertRaises(ValueError):
            transfer.joint_policy(reference, reference, invalid)
        with self.assertRaises(ValueError):
            transfer.apply_rule(reference, donor, board, RANGES[::-1], None)

    def test_training_audit_and_native_evidence(self):
        import hybrid_semantic_audit as audit
        from certify_hybrid_semantic_audit import verify
        folder = ROOT / "research/strategy_generalization/results/hybrid-semantic-audit-v1"
        expected = json.loads((folder / "report.json").read_text())
        transfer.compare_rebuilt(expected, audit.analyze(ROOT))
        self.assertEqual(len(expected["candidates"]), 64)
        self.assertTrue(expected["candidates"][expected["selected_with_budget"]]["within_budget"])
        self.assertEqual(verify(expected, folder / "certificates"), 56)


if __name__ == "__main__":
    unittest.main()
