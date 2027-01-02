import copy
import importlib.util
import random
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "safety_constrained_selection",
    ROOT / "research/strategy_generalization/safety_constrained_selection.py",
)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


class SafetySelectionTests(unittest.TestCase):
    def setUp(self):
        self.matrix = {"A": {"x": 10, "y": 0}, "B": {"x": 0, "y": 10}}
        self.prior = {"x": 0.75, "y": 0.25}

    def test_exact_optimum_and_certificate(self):
        constraints = [{"type": "max_regret", "value": 6}]
        result = module.solve(self.matrix, self.prior, constraints)
        self.assertEqual(result["weights"], {"A": "3/5", "B": "2/5"})
        self.assertEqual(Fraction(result["nominal_ev_chips"]), Fraction(11, 2))
        self.assertTrue(module.verify_certificate(self.matrix, self.prior, constraints, result))
        for field in ("weights", "dual", "constraint_slack_chips"):
            bad = copy.deepcopy(result)
            if field == "weights":
                bad[field]["A"] = "1"
            elif field == "dual":
                bad[field]["upper_bound_chips"] = "999"
            else:
                bad[field]["x"] = "999"
            with self.assertRaises(ValueError):
                module.verify_certificate(self.matrix, self.prior, constraints, bad)

    def test_joint_infeasible_and_reference_downside(self):
        constraints = [{"type": "max_regret", "value": 6},
                       {"type": "max_downside", "model": "x", "reference": "A", "value": 2}]
        self.assertEqual(module.solve(self.matrix, self.prior, constraints)["status"], "infeasible")
        result = module.solve(self.matrix, self.prior, [
            {"type": "min_ev", "model": "y", "value": 5},
            {"type": "max_downside", "model": "x", "reference": "A", "value": 5}])
        self.assertEqual(result["weights"], {"A": "1/2", "B": "1/2"})

    def test_degenerate_dominated_duplicate_models_and_negative_ev(self):
        matrix = {"A": {"x": -2, "y": -2}, "B": {"x": -2, "y": -2},
                  "C": {"x": -4, "y": -4}}
        result = module.solve(matrix, self.prior, [{"type": "max_regret", "value": 0}])
        self.assertEqual(result["nondominated_candidates"], ["A"])
        self.assertEqual(result["nominal_ev_chips"], "-2")
        self.assertEqual(result, module.solve(dict(reversed(list(matrix.items()))), self.prior,
                                             [{"type": "max_regret", "value": 0}]))

    def test_invalid_inputs(self):
        cases = [
            ({}, self.prior, []),
            ({"A": {"x": float("nan"), "y": 1}}, self.prior, []),
            ({"A": {"x": float("inf"), "y": 1}}, self.prior, []),
            ({"A": {"x": 1}, "B": {"y": 2}}, self.prior, []),
            (self.matrix, {"x": -1, "y": 2}, []),
            (self.matrix, {"x": 0, "y": 0}, []),
            (self.matrix, self.prior, [{"type": "max_regret", "value": -1}]),
            (self.matrix, self.prior, [{"type": "min_ev", "model": "missing", "value": 0}]),
            (self.matrix, self.prior, [{"type": "max_downside", "model": [], "reference": "A", "value": 0}]),
            (self.matrix, self.prior, [{"type": "unknown", "value": 0}]),
        ]
        for matrix, prior, constraints in cases:
            with self.subTest(matrix=matrix, constraints=constraints), self.assertRaises(ValueError):
                module.solve(matrix, prior, constraints)

    def test_extreme_magnitudes(self):
        for scale in (1e-100, 1e100):
            matrix = {c: {m: v * scale for m, v in row.items()} for c, row in self.matrix.items()}
            result = module.solve(matrix, self.prior, [{"type": "max_regret", "value": 6 * scale}])
            self.assertTrue(module.verify_certificate(matrix, self.prior,
                [{"type": "max_regret", "value": 6 * scale}], result))
            self.assertAlmostEqual(float(Fraction(result["weights"]["A"])), 0.6)

    def test_frontier_contains_balanced_policy(self):
        result = module.frontier(self.matrix, self.prior, "A", ["x"])
        self.assertTrue(any(g["max_regret_chips"] == "5" and g["max_downside_chips"] == "5"
                            and g["nominal_ev_chips"] == "5" for g in result["generators"]))

    def test_evaluation_rejects_unbound_or_invalid_mixtures(self):
        for weights in ({}, {"unknown": 1}, {"A": 1, "unknown": 0}, {"A": 2},
                        {"A": -1, "B": 2}, {"A": float("nan")},
                        {"A": float("inf")}, {"A": True}, {"A": "1/0"}):
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                module.evaluate(self.matrix, self.prior, weights)
        result = module.evaluate(self.matrix, self.prior, {"A": 0.1, "B": 0.9})
        self.assertAlmostEqual(float(Fraction(result["nominal_ev_chips"])), 3.0)
        for reference, adverse in (("missing", ["x"]), ("A", []), ("A", ["missing"]),
                                   ("A", ["x", "x"]), (None, ["x"]), ("A", None)):
            with self.subTest(reference=reference, adverse=adverse), self.assertRaises(ValueError):
                module.evaluate(self.matrix, self.prior, {"A": 1}, reference, adverse)

    def test_random_small_cases_dominate_feasible_grid(self):
        rng = random.Random(721)
        for _ in range(60):
            matrix = {c: {m: rng.randint(-10, 10) for m in ("x", "y")} for c in ("A", "B")}
            constraints = [{"type": "max_regret", "value": rng.randint(0, 20)},
                           {"type": "min_ev", "model": "x", "value": rng.randint(-10, 10)}]
            result = module.solve(matrix, self.prior, constraints)
            _, _, ev, _, floors, nominal, _ = module.prepare(matrix, self.prior, constraints)
            for i in range(101):
                q = Fraction(i, 100)
                if all(q * ev["A"][m] + (1-q) * ev["B"][m] >= floor for m, floor in floors.items()):
                    self.assertEqual(result["status"], "optimal")
                    self.assertGreaterEqual(Fraction(result["nominal_ev_chips"]),
                                            q * nominal["A"] + (1-q) * nominal["B"])

    def test_publication_preserves_frozen_inputs_and_symlinks(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / "matrix.json"
            module.publish_new_json(output, {"source": 1})
            original = output.read_bytes()
            with self.assertRaises(FileExistsError):
                module.publish_new_json(output, {"source": 2})
            self.assertEqual(output.read_bytes(), original)
            target = root / "missing.json"
            link = root / "link.json"
            link.symlink_to(target)
            with self.assertRaises(FileExistsError):
                module.publish_new_json(link, {})
            self.assertFalse(target.exists())
            self.assertEqual(list(root.glob(".minimax-*")), [])

    def test_frozen_report_reproduces(self):
        root = ROOT / "research/strategy_generalization"
        report = module.build_report(
            root / "results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json",
            root / "fixtures/safety-constrained-selection-v1.json")
        import json
        expected = json.loads((root / "results/safety-constrained-selection-v1/report.json").read_text())
        self.assertEqual(report, expected)


if __name__ == "__main__":
    unittest.main()
