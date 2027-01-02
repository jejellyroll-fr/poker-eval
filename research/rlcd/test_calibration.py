"""Tests for grouped calibration and the bounded fixture adapters."""
import hashlib
import importlib.util
import itertools
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from research.rlcd.calibration import fit, metrics, plo_board_group, predict, prepare, validate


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
    def test_board_group_corpus_is_verified_but_not_trainable(self):
        from unittest.mock import patch
        manifest = Path(__file__).parent / "results/plo4-board-groups-v1/sources.json"
        with patch("research.rlcd.calibration.validate"):
            rows = prepare(manifest)
        self.assertEqual(len(rows), 8)
        self.assertEqual(len({r["board_group_sha256"] for r in rows}), 4)
        self.assertEqual({r["success"] for r in rows}, {1})
        with self.assertRaisesRegex(ValueError, "both outcomes"):
            prepare(manifest)

    def test_registered_plo_fixtures_are_distinct_and_pinned(self):
        from research.rlcd.fixture_registry import DIRECTORY, PLO_FIXTURES, validate_manifest
        from research.rlcd.game_adapter import solve, verify
        groups = set()
        for name in PLO_FIXTURES:
            manifest = DIRECTORY / (name + "-game.json")
            validate_manifest(manifest, name)
            groups.add(plo_board_group(json.loads(manifest.read_text())["state"]["board"]))
            artifact, count, _ = solve(name, "cfr_plus", 1, replay=3)
            self.assertEqual(count, 3)
            self.assertGreaterEqual(verify(artifact), 0)
        self.assertEqual(len(groups), len(PLO_FIXTURES))
        with tempfile.TemporaryDirectory() as tmp:
            wrong = Path(tmp) / "game.json"
            wrong.write_text("{}")
            with self.assertRaisesRegex(ValueError, "manifest identity"):
                validate_manifest(wrong, PLO_FIXTURES[0])

    def test_suit_isomorphic_boards_cannot_cross_splits(self):
        board = ["Ks", "9d", "4c", "2h", "Ts"]
        suits = "cdhs"
        group = plo_board_group(board)
        for perm in itertools.permutations(suits):
            renamed = [card[0] + perm[suits.index(card[1])] for card in reversed(board)]
            self.assertEqual(plo_board_group(renamed), group)
        self.assertNotEqual(plo_board_group(["Ks", "9s", "4c", "2h", "Ts"]), group)
        with self.assertRaises(ValueError):
            plo_board_group(["Ks", "Ks", "4c", "2h", "Ts"])
        rows = synthetic()
        rows[0]["board_group_sha256"] = group
        rows[-1]["board_group_sha256"] = group
        with self.assertRaisesRegex(ValueError, "leakage"):
            validate(rows)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional numpy unavailable")
    def test_metrics_reject_invalid_probabilities_and_labels(self):
        for labels, probabilities in (([], []), ([0, 1], [.5]), ([0], [float("inf")]),
                                      ([0], [float("nan")]), ([1], [1.01]), ([0], [-.1]),
                                      ([2], [.5]), ([[0]], [[.5]]), ([True], [.5]),
                                      ([0, True], [.2, .8]), (["1"], [.5]), ([1.0], [.5])):
            with self.subTest(labels=labels, probabilities=probabilities):
                with self.assertRaisesRegex(ValueError, "metric input"):
                    metrics(labels, probabilities)
        for labels in ([True, 1], [0, False], ["0", "1"]):
            with self.assertRaises(ValueError):
                metrics(labels, [.2, .8])
        self.assertEqual(metrics([0, 1], [0, 1])["count"], 2)

    def test_boolean_labels_are_not_binary_integer_labels(self):
        rows = synthetic()
        rows[0]["success"] = True
        with self.assertRaisesRegex(ValueError, "label"):
            validate(rows)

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

    def test_real_plo4_corpus_loads_board_group(self):
        from unittest.mock import patch
        root = Path(__file__).parent / "results/plo4-pilot-v1/corpus.json"
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(json.dumps({"schema": "pe-cars-corpus-list/v1", "sources": [
                {"path": str(root), "sha256": hashlib.sha256(root.read_bytes()).hexdigest(),
                 "family": "plo4", "split": "test"}]}))
            # Inspect the loaded records before the full three-split validation.
            with patch("research.rlcd.calibration.validate") as validate_loaded:
                rows = prepare(manifest)
            self.assertTrue(rows)
            board = json.loads((Path(__file__).parent / "fixtures/plo4-game.json").read_text())["state"]["board"]
            self.assertEqual({row["board_group_sha256"] for row in rows}, {plo_board_group(board)})
            validate_loaded.assert_called_once_with(rows)

    def test_real_corpus_single_group_refused(self):
        root = Path(__file__).parent / "results/kuhn-pilot-v1/corpus.json"
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "manifest.json"
            manifest.write_text(json.dumps({"schema": "pe-cars-corpus-list/v1", "sources": [
                {"path": str(root), "sha256": hashlib.sha256(root.read_bytes()).hexdigest(),
                 "family": "kuhn", "split": "train"}]}))
            with self.assertRaisesRegex(ValueError, "empty dataset"):
                diagnostics = []
                prepare(manifest, diagnostics)
            self.assertTrue(all(d["reason"] == "missing_replay" for d in diagnostics))

    def test_metadata_rejects_invalid_bounds(self):
        import json
        from research.rlcd.calibration import predict
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lightgbm.txt").write_text("test")
            meta = {"schema": "pe-cars-lightgbm/v1", "features": ["players", "information_sets",
                    "traversal_seconds", "memory_budget_bytes"],
                    "model_sha256": hashlib.sha256(b"test").hexdigest(),
                    "action": "cfr_plus", "calibration": {"kind": "sigmoid_logit",
                    "coefficient": 1., "intercept": 0.}, "feature_min": [1], "feature_max": [2]}
            (root / "model.json").write_text(json.dumps(meta))
            with self.assertRaisesRegex(ValueError, "metadata"):
                predict(root, synthetic()[0]["features"])

    def test_invalid_model_probability_abstains(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "lightgbm.txt").write_text("test")
            features = synthetic()[0]["features"]
            from research.rlcd.calibration import FEATURES
            meta = {"schema": "pe-cars-lightgbm/v1", "features": list(FEATURES),
                    "model_sha256": hashlib.sha256(b"test").hexdigest(), "action": "cfr_plus",
                    "calibration": {"kind": "sigmoid_logit", "coefficient": 1., "intercept": 0.},
                    "feature_min": [1e-6] * len(FEATURES), "feature_max": [1e6] * len(FEATURES)}
            (root / "model.json").write_text(json.dumps(meta))
            for value in (float("nan"), float("inf"), -0.01, 1.01, 0., 1.):
                booster = SimpleNamespace(predict=lambda *args, **kwargs: [value])
                module = SimpleNamespace(Booster=lambda **kwargs: booster)
                with self.subTest(value=value), patch.dict("sys.modules", {"lightgbm": module}):
                    result = predict(root, features)
                    if value in (0., 1.):
                        self.assertTrue(result["applicable"])
                    else:
                        self.assertEqual(result, {"applicable": False, "reason": "invalid_model_probability"})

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

    @unittest.skipUnless(importlib.util.find_spec("pyspiel"), "optional OpenSpiel unavailable")
    def test_leduc_baseline_matches_unwrapped_solver(self):
        from open_spiel.python.algorithms import cfr
        from research.rlcd.game_adapter import leduc_game, solve
        game, _, identity = leduc_game()
        for action, solver_type in (("cfr", cfr.CFRSolver), ("cfr_plus", cfr.CFRPlusSolver)):
            solver = solver_type(game)
            for _ in range(2):
                solver.evaluate_and_update_policy()
            artifact, count, _ = solve("leduc", action, 1, replay=2)
            self.assertEqual(count, 2)
            self.assertEqual(artifact["infosets_sha256"], identity)
            self.assertEqual(artifact["probabilities"], solver.average_policy().action_probability_array.tolist())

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
