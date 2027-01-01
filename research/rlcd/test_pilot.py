"""Unit and protocol integration tests for the bounded RLCD pilot."""
import json
import hashlib
from pathlib import Path
import tempfile
import unittest

from research.rlcd.collect import collect, label_pair
from research.rlcd.manifest_identity import validate_manifest
from research.rlcd.guard import FEATURE_SCHEMA, SCHEMA, decide, features
from research.rlcd.kuhn_adapter import solve
from research.rlcd.verify_kuhn import exploitability, read_policy


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = "a" * 64
        self.obs = {"schema": SCHEMA, "feature_schema": FEATURE_SCHEMA,
                    "snapshot_sha256": self.snapshot,
                    "features": {"players": 2, "information_sets": 12,
                                 "traversal_seconds": 1.0, "memory_budget_bytes": 100}}
        self.model = {"model_sha256": "b" * 64, "feature_schema": FEATURE_SCHEMA,
                      "snapshot_sha256": self.snapshot, "applicable": True,
                      "success_probabilities": {"cfr_plus": 0.9}, "calibration_sha256": "d" * 64}
        self.plans = {a: {"action": a, "eligible": True, "seconds": 0.5, "memory_bytes": 50, "snapshot_sha256": self.snapshot}
                      for a in ("cfr", "cfr_plus")}

    def decision(self, **kw):
        args = dict(observation=self.obs, current_snapshot=self.snapshot, candidates=self.plans,
                    prediction=self.model, resolve=self.plans.get)
        args.update(kw)
        return decide(**args)

    def test_selection_and_fallback(self):
        self.assertEqual(self.decision()["action"], "cfr_plus")
        self.assertEqual(self.decision(prediction=None)["action"], "cfr")
        self.assertEqual(self.decision(prediction={**self.model, "applicable": False})["reason"],
                         "out_of_distribution")
        self.plans["cfr_plus"]["memory_bytes"] = 101
        self.assertEqual(self.decision()["action"], "cfr")
        self.assertIsNone(self.decision(requested="cfr_plus")["action"])
        self.plans["cfr"]["eligible"] = False
        self.assertIsNone(self.decision(prediction=None)["action"])

    def test_invalid_or_stale(self):
        self.assertIsNone(self.decision(current_snapshot="c" * 64)["action"])
        self.assertEqual(self.decision(prediction={**self.model, "snapshot_sha256": "c" * 64})["reason"],
                         "stale_prediction")
        self.assertIsNone(self.decision(observation=None)["action"])
        for bad in (float("nan"), float("inf"), -0.1, 1.1):
            pred = {**self.model, "success_probabilities": {"cfr_plus": bad}}
            self.assertEqual(self.decision(prediction=pred)["reason"], "invalid_prediction")
        self.assertEqual(self.decision(prediction={**self.model, "model_sha256": "broken"})["reason"],
                         "invalid_model")
        self.obs["features"]["traversal_seconds"] = float("nan")
        with self.assertRaises(ValueError):
            features(self.obs)

    def test_resolver_failure_and_uncalibrated_model(self):
        def broken(_):
            raise OSError("resolver unavailable")
        self.assertIsNone(self.decision(resolve=broken)["action"])
        self.assertEqual(self.decision(prediction={**self.model, "calibration_sha256": None})["reason"],
                         "uncalibrated_model")
        self.plans["cfr_plus"]["snapshot_sha256"] = "c" * 64
        self.assertEqual(self.decision()["action"], "cfr")
        self.obs["features"]["memory_budget_bytes"] = 10**1000
        with self.assertRaises(ValueError):
            features(self.obs)

    def test_unknown_labels(self):
        self.assertIsNone(label_pair({"status": "verified"}, {"status": "failed"})["success"])


class PilotTests(unittest.TestCase):
    def test_checked_in_evidence(self):
        root = Path(__file__).parent / "results/kuhn-pilot-v1"
        corpus = json.loads((root / "corpus.json").read_text())
        for row in corpus["records"]:
            directory = root / f"repeat-{row['repeat']:03d}-{row['action']}"
            sha = lambda name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
            self.assertEqual(sha("benchmark.json"), row["report_sha256"])
            self.assertEqual(sha("strategy.json"), row["strategy_sha256"])
            self.assertEqual(sha("verification.json"), row["verification_sha256"])
            measured = exploitability(read_policy(json.loads((directory / "strategy.json").read_text())))
            self.assertAlmostEqual(measured, row["exploitability"], places=12)

    def test_replay_and_oracle(self):
        for action in ("cfr", "cfr_plus"):
            policy, count, _ = solve(action, 1.0, replay_iterations=20)
            again, _, _ = solve(action, 1.0, replay_iterations=count)
            self.assertEqual(policy, again)
            rows = [{"player": p, "card": c, "history": h, "bet": float(v)}
                    for (p, c, h), v in policy.items()]
            measured = exploitability(read_policy(rows))
            from research.cd_cfr.kuhn_campaign import global_gap
            self.assertAlmostEqual(measured, float(global_gap(policy)) / 2, places=12)
        with self.assertRaises(ValueError):
            read_policy(rows[:-1])

    def test_manifest_identity(self):
        from research.rlcd.collect import MANIFEST
        validate_manifest(MANIFEST)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wrong.json"
            path.write_text('{"game_id":"other"}')
            with self.assertRaises(ValueError):
                validate_manifest(path)

    def test_protocol_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "corpus"
            result = collect(out, 0.01, 1, 42, "test-host", "test-revision", 1 << 30)
            self.assertEqual(len(result["records"]), 2)
            self.assertTrue(all(r["status"] == "verified" for r in result["records"]))
            self.assertTrue(all(r["replay_matches"] for r in result["records"]))
            self.assertEqual(json.loads((out / "corpus.json").read_text())["schema"],
                             "pe-rlcd-kuhn-corpus/v1")
            with self.assertRaises(FileExistsError):
                collect(out, 0.01, 1, 42, "test-host", "test-revision", 1 << 30)


if __name__ == "__main__":
    unittest.main()
