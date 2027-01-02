import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from cross_validate_minimax_regret import behavior_folds, evaluate, nondominated_rows, publish_new_report
from mixed_minimax_regret import solve_mixed_minimax_regret


def fixture():
    matrix = {
        "a": {"m1": 4.0, "m1-copy": 4.0, "m2": 0.0, "m3": 2.0},
        "b": {"m1": 0.0, "m1-copy": 0.0, "m2": 4.0, "m3": 2.0},
        "bad": {"m1": -1.0, "m1-copy": -1.0, "m2": -1.0, "m3": -1.0},
    }
    records = {m: {"behavioral_policy_hash": "sha256:" + digit * 64}
               for m, digit in (("m1", "1"), ("m1-copy", "1"), ("m2", "2"), ("m3", "3"))}
    return matrix, records


class ModelHoldoutTest(unittest.TestCase):
    def test_published_report_reproduces_from_certified_matrix(self):
        import tempfile

        base = ROOT / "research/strategy_generalization"
        matrix = base / "results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json"
        published = base / "results/minimax-model-holdout-v1/report.json"
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "report.json"
            subprocess.run([sys.executable, str(base / "cross_validate_minimax_regret.py"),
                            "--matrix", str(matrix), "--output", str(output)], check=True)
            self.assertEqual(json.loads(output.read_text()), json.loads(published.read_text()))

    def test_publication_preserves_existing_files_and_symlinks(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / "report.json"
            publish_new_report(output, {"result": 1})
            original = output.read_bytes()
            with self.assertRaises(FileExistsError):
                publish_new_report(output, {"result": 2})
            self.assertEqual(output.read_bytes(), original)
            target = root / "missing.json"
            link = root / "link.json"
            link.symlink_to(target)
            with self.assertRaises(FileExistsError):
                publish_new_report(link, {})
            self.assertFalse(target.exists())
            self.assertEqual(list(root.glob(".holdout-*")), [])

    def test_duplicates_are_held_out_together_and_fit_sees_training_only(self):
        matrix, records = fixture()
        calls = []

        def fit(training):
            calls.append(set(next(iter(training.values()))))
            return solve_mixed_minimax_regret(training)

        result = evaluate(matrix, records, fit)
        self.assertEqual(len(result["folds"]), 3)
        for fold, seen in zip(result["folds"], calls):
            self.assertEqual(seen, set(fold["training_models"]))
            self.assertFalse(seen.intersection(fold["heldout_models"]))
            self.assertNotIn("bad", fold["oracle_candidates"])
        self.assertEqual(result["folds"][0]["heldout_models"], ["m1", "m1-copy"])

    def test_heldout_values_cannot_change_its_fitted_weights(self):
        matrix, records = fixture()
        before = evaluate(matrix, records)["folds"][0]
        changed = copy.deepcopy(matrix)
        changed["a"]["m1"] = changed["a"]["m1-copy"] = -100.0
        after = evaluate(changed, records)["folds"][0]
        self.assertEqual(before["frozen_candidate_weights"], after["frozen_candidate_weights"])
        self.assertNotEqual(before["heldout_scores"], after["heldout_scores"])

    def test_rejects_bad_registry_matrix_and_fit(self):
        matrix, records = fixture()
        with self.assertRaises(ValueError):
            behavior_folds({"m1": {"behavioral_policy_hash": "sha256:" + "z" * 64}}, ["m1"])
        broken = copy.deepcopy(matrix)
        broken["a"]["m1"] = float("nan")
        with self.assertRaises(ValueError):
            evaluate(broken, records)
        with self.assertRaises(ValueError):
            evaluate(matrix, records, lambda _: {"candidate_weights": {"a": 1.0}})
        self.assertEqual(set(nondominated_rows(matrix)), {"a", "b"})

    def test_independent_oracle_rejects_suboptimal_fit(self):
        matrix, records = fixture()
        with self.assertRaisesRegex(ValueError, "independent training oracle"):
            evaluate(matrix, records, lambda _: {"candidate_weights": {"a": 0.0, "b": 0.0, "bad": 1.0}})


if __name__ == "__main__":
    unittest.main()
