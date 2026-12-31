"""Tests for grouped calibration and the bounded fixture adapters."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from research.rlcd.calibration import fit, metrics, predict, prepare, validate


def synthetic():
    # Deliberately artificial labels test mechanics only.
    rows = []
    for split, base in (("train", 1), ("calibration", 2), ("test", 3)):
        for i in range(40):
            rows.append({"family": split, "game_sha256": str(base)*64, "split": split,
                         "trajectory": f"{split}-{i}", "success": int(i % 4 >= 2),
                         "features": {"players": 2, "information_sets": 12 + i % 4,
                                      "traversal_seconds": .1 + i % 4,
                                      "memory_budget_bytes": 1000}})
    return rows


class DataTests(unittest.TestCase):
    def test_group_leakage_and_missing_classes(self):
        rows = synthetic()
        validate(rows)
        rows[-1]["game_sha256"] = rows[0]["game_sha256"]
        with self.assertRaisesRegex(ValueError, "leakage"):
            validate(rows)
        rows = synthetic()
        for row in rows:
            if row["split"] == "calibration":
                row["success"] = 1
        with self.assertRaisesRegex(ValueError, "both outcomes"):
            validate(rows)

    def test_real_corpus_single_group_refused(self):
        root = Path(__file__).parent / "results/kuhn-pilot-v1/corpus.json"
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(json.dumps({"schema": "pe-cars-corpus-list/v1", "sources": [
                {"path": str(root), "sha256": hashlib.sha256(root.read_bytes()).hexdigest(),
                 "family": "kuhn", "split": "train"}]}))
            with self.assertRaisesRegex(ValueError, "groups are required"):
                prepare(manifest)

    @unittest.skipUnless(importlib.util.find_spec("lightgbm") and importlib.util.find_spec("sklearn"),
                         "optional ML dependencies unavailable")
    def test_training_and_artifact_identity(self):
        rows = synthetic()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "model"
            report = fit(rows, out)
            self.assertEqual(set(report["models"]), {"logistic", "mlp", "lightgbm"})
            self.assertEqual(report["models"]["lightgbm"]["calibrated"]["count"], 40)
            p = predict(out, rows[0]["features"])
            self.assertTrue(p["applicable"])
            self.assertTrue(0 <= p["success_probability"] <= 1)
            outside = dict(rows[0]["features"], information_sets=1000)
            self.assertFalse(predict(out, outside)["applicable"])
            with (out / "lightgbm.txt").open("a") as f:
                f.write("corruption")
            with self.assertRaisesRegex(ValueError, "identity"):
                predict(out, rows[0]["features"])
            self.assertAlmostEqual(metrics([0, 1], [.1, .9])["brier"], .01)

    def test_plo_replay(self):
        from research.rlcd.game_adapter import solve, verify
        for action in ("cfr", "cfr_plus"):
            artifact, count, _ = solve("plo4", action, 1, replay=5)
            again, _, _ = solve("plo4", action, 1, replay=count)
            self.assertEqual(artifact, again)
            self.assertGreaterEqual(verify(artifact), 0)
            with self.assertRaises(ValueError):
                verify(dict(artifact, probabilities=[float("nan")]))


if __name__ == "__main__":
    unittest.main()
