import json
import sys
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import safety_semantic_holdout as holdout


class SafetySemanticHoldoutTests(unittest.TestCase):
    def test_categories_and_action_families(self):
        self.assertEqual([holdout.category_band(i) for i in range(9)],
                         ["low", "low", "middle", "middle", "middle",
                          "high", "high", "high", "high"])
        self.assertEqual(holdout.action_family("call-all-in"), "call")
        self.assertEqual(holdout.action_family("raise:0.5"), "raise")
        with self.assertRaises(ValueError):
            holdout.category_band(9)

    def test_frozen_report_reproduces_with_native_evidence(self):
        expected = json.loads((ROOT / "research/strategy_generalization/results/"
                               "safety-semantic-holdout-v1/report.json").read_text())
        rebuilt = holdout.run(ROOT)
        holdout.validate_frozen_report(expected, rebuilt)
        self.assertEqual(expected["training_solutions"]["regret_0.6"]["status"], "infeasible")
        self.assertEqual(expected["training_solutions"]["regret_1.5"]["status"], "optimal")
        self.assertTrue(any(row["changed_cells"] for row in expected["heldout_policies"].values()))
        self.assertTrue(all(all(row["native_certificate_sha256"].values())
                            for row in expected["heldout_policies"].values()))

    def test_numeric_drift_and_identity(self):
        import copy
        frozen = json.loads((ROOT / "research/strategy_generalization/results/"
                             "safety-semantic-holdout-v1/report.json").read_text())
        rebuilt = copy.deepcopy(frozen)
        rebuilt["training_ev"]["r0"][next(iter(rebuilt["training_ev"]["r0"]))] += 1e-10
        holdout.validate_frozen_report(frozen, rebuilt)
        rebuilt["heldout_tree"] = "different"
        with self.assertRaises(ValueError):
            holdout.validate_frozen_report(frozen, rebuilt)

    def test_solver_edge_cases(self):
        from safety_constrained_selection import solve, verify_certificate
        for scale in (Fraction(1, 10**12), 1, 10**12):
            matrix = {"a": {"x": -scale, "y": -3*scale},
                      "b": {"x": -3*scale, "y": -scale},
                      "dominated": {"x": -4*scale, "y": -4*scale}}
            prior = {"x": Fraction(1, 2), "y": Fraction(1, 2)}
            limits = [{"type": "max_regret", "value": scale}]
            result = solve(matrix, prior, limits)
            self.assertTrue(verify_certificate(matrix, prior, limits, result))
            self.assertEqual(result["weights"], {"a": "1/2", "b": "1/2", "dominated": "0"})
            self.assertEqual(solve(matrix, prior, [{"type": "max_regret", "value": 0}])["status"], "infeasible")
        with self.assertRaises(ValueError):
            solve({"a": {"x": float("inf")}}, {"x": 1}, [])
        with self.assertRaises(ValueError):
            solve({"a": {"x": 1}}, {"x": 1}, [{"type": "min_ev", "model": "x", "value": float("nan")}])
        from minimax_json import decode_json_object
        with self.assertRaises(ValueError):
            decode_json_object(b'{"a":{"x":1,"x":2}}')

    def test_native_certificate_is_exact_and_bound_to_current_ev(self):
        import copy
        from verify_hybrid_semantic_native import validate_joint_certificate
        directory = ROOT / "research/strategy_generalization/results/hybrid-semantic-transfer-v1"
        report = json.loads((directory / "report.json").read_text())
        policy = json.loads((directory / "policies/baseline-target_solver.json").read_text())
        cert = json.loads((directory / "certificates/baseline-target_solver.json").read_text())
        expected = report["heldout_baseline_ev"]["target_solver"]
        args = (report["heldout_tree"], report["heldout_ranges"], policy["board"])
        validate_joint_certificate(policy, cert, *args, expected)
        for field, value in (("mode", "approximate"), ("converged", False)):
            invalid = copy.deepcopy(cert)
            invalid[field] = value
            with self.assertRaises(ValueError):
                validate_joint_certificate(policy, invalid, *args, expected)
        for value in (float("nan"), expected + 1):
            with self.assertRaises(ValueError):
                validate_joint_certificate(policy, cert, *args, value)

    def test_supplemental_audit_reproduces(self):
        import safety_semantic_audit as audit
        data = ROOT / "research/strategy_generalization/results"
        source = json.loads((data / "safety-semantic-holdout-v1/report.json").read_text())
        expected = json.loads((data / "safety-semantic-audit-v1/report.json").read_text())
        expected.pop("source_report_sha256")
        actual = audit.analyze(source)
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual["prior_sensitivity"]), 9)
        self.assertTrue(actual["frontier"]["generators"])
        self.assertEqual(actual["constraints"][-1]["type"], "min_ev")

    def test_joint_policy_rejects_reordered_actions_and_wrong_ranges(self):
        import copy
        from hybrid_semantic_transfer import apply_rule, joint_policy
        from solver_profiles import canonical_profile_hash
        _, reference, donor = holdout.load_heldout(ROOT)
        invalid = copy.deepcopy(donor)
        row = next(r for r in invalid["decisions"] if r["player"] == 0 and len(r["action_ids"]) > 1)
        row["action_ids"].reverse()
        row["probabilities"].reverse()
        invalid["strategy_hash"] = canonical_profile_hash(invalid)
        with self.assertRaises(ValueError):
            joint_policy(reference, reference, invalid)
        with self.assertRaises(ValueError):
            apply_rule(reference, donor, reference["board"], holdout.HELD_RANGES[::-1], None)

    def test_invalid_frozen_mixture_rejected(self):
        matrix = {"r0": {"m": 0.0}, "r1": {"m": 1.0}}
        with self.assertRaises(ValueError):
            holdout.score(matrix, {"status": "optimal", "weights": {"r0": "2", "r1": "-1"}},
                          "r0", Fraction(1))
        self.assertIsNone(holdout.score(matrix, {"status": "infeasible"}, "r0", Fraction(1)))


if __name__ == "__main__":
    unittest.main()
