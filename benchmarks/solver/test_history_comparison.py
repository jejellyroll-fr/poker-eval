"""Synthetic history-comparison cases for the #351 record protocol."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

PROTOCOL = Path(__file__).resolve().parents[1] / "protocol" / "v1"
sys.path.insert(0, str(PROTOCOL))

from history import build_history, load_entry, publish_history  # noqa: E402
from run import require_fresh_outputs  # noqa: E402
from validate import canonical_hash, load, validate_document  # noqa: E402

MANIFEST_PATH = PROTOCOL / "examples" / "kuhn-track-a.json"
BASE_COMMIT = "1" * 40
CANDIDATE_COMMIT = "2" * 40


def make_report(manifest: dict, commit: str, seed: int, run_id: str,
                quality: float, wall: float, memory: int,
                target: float = 1.0, replicate_id: str | None = None) -> dict:
    stop_cause = "target_reached" if quality <= target else "iteration_budget"
    return {
        "schema": "pe-benchmark-run/v1",
        "run_id": run_id,
        "track": "A",
        "game_sha256": canonical_hash(manifest),
        "strategy_artifact_sha256": "a" * 64,
        "solver": {
            "name": "poker-eval",
            "version": "test-build",
            "commit": commit,
            "algorithm": "dcfr",
            "parameters": {"alpha": 1.5, "beta": 0.0, "gamma": 2.0},
        },
        "conditions": {
            "hardware": {"cpu": "synthetic CPU", "gpu": None,
                         "memory_bytes": 1_000_000, "os": "synthetic OS"},
            "threads": 1,
            "precision": manifest["precision"],
            "seed": seed,
            **({"replicate_id": replicate_id} if replicate_id is not None else {}),
            "temperature": "cold",
            "environment_sha256": "b" * 64,
        },
        "quality": {"metric": "exploitability", "direction": "lower_is_better",
                    "estimate": quality, "method": "exact-br", "target": target},
        "resources": {"wall_seconds": wall, "solver_process_seconds": wall,
                      "verification_seconds": 0.0, "peak_memory_bytes": memory,
                      "disk_bytes": 64},
        "stop_cause": stop_cause,
        "verification": {"status": "verified", "verifier": "synthetic oracle",
                         "report_sha256": "c" * 64},
    }


class HistoryComparisonTests(unittest.TestCase):
    def test_publication_is_atomic_and_never_follows_final_symlink(self):
        output = self.root / "history.json"
        with patch("history.os.fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                publish_history(output, {"ok": True})
        self.assertFalse(output.exists())
        self.assertEqual(list(self.root.glob(".history.json.*.tmp")), [])
        target = self.root / "unexpected.json"
        try:
            output.symlink_to(target)
        except OSError:
            self.skipTest("symlinks unavailable")
        with self.assertRaises(FileExistsError):
            publish_history(output, {"ok": True})
        self.assertFalse(target.exists())
        self.assertTrue(output.is_symlink())

    def setUp(self) -> None:
        self.manifest = load(MANIFEST_PATH)
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        tree_source = Path(__file__).resolve().parents[2] / "research" / "fixtures" / "kuhn_poker_v1.json"
        self.manifest["action_tree"]["artifact"] = "kuhn-tree.json"
        (self.root / "kuhn-tree.json").write_bytes(tree_source.read_bytes())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def add_entry(self, report: dict, manifest: dict | None = None):
        report_path = self.root / f"{report['run_id']}.json"
        manifest_path = self.root / f"{report['run_id']}-manifest.json"
        selected = self.manifest if manifest is None else manifest
        selected = copy.deepcopy(selected)
        selected["action_tree"]["artifact"] = "kuhn-tree.json"
        report_path.write_text(json.dumps(report), encoding="utf-8")
        manifest_path.write_text(json.dumps(selected), encoding="utf-8")
        entry, error = load_entry(report_path, manifest_path)
        self.assertIsNone(error)
        return entry

    def test_detects_paired_quality_time_and_memory_regressions(self) -> None:
        entries = []
        for seed in (11, 23, 37):
            entries.append(self.add_entry(make_report(
                self.manifest, BASE_COMMIT, seed, f"base-{seed}", 0.8, 10.0, 1000)))
            entries.append(self.add_entry(make_report(
                self.manifest, CANDIDATE_COMMIT, seed, f"candidate-{seed}",
                0.9, 12.0, 1200)))

        document = build_history(entries, BASE_COMMIT)
        self.assertEqual(validate_document(document, "history-comparison.schema.json"), [])
        comparison = document["comparisons"][0]
        self.assertEqual(comparison["pairing_field"], "seed")
        self.assertEqual(comparison["matched_pair_count"], 3)
        self.assertEqual(comparison["quality_trend"], "regression")
        self.assertEqual(comparison["wall_seconds_trend"], "regression")
        self.assertEqual(comparison["peak_memory_trend"], "regression")
        self.assertEqual(comparison["time_to_target_status"], "complete")

    def test_censors_time_when_candidate_misses_quality_target(self) -> None:
        entries = []
        for seed in (11, 23):
            entries.append(self.add_entry(make_report(
                self.manifest, BASE_COMMIT, seed, f"base-{seed}", 0.8, 10.0, 1000)))
            entries.append(self.add_entry(make_report(
                self.manifest, CANDIDATE_COMMIT, seed, f"candidate-{seed}",
                1.2, 8.0, 900)))

        document = build_history(entries, BASE_COMMIT)
        self.assertEqual(validate_document(document, "history-comparison.schema.json"), [])
        comparison = document["comparisons"][0]
        self.assertEqual(comparison["quality_trend"], "regression")
        self.assertIsNone(comparison["per_pair"][0]["wall_seconds_delta"])
        self.assertEqual(comparison["wall_seconds_trend"], "censored_target_unreached")

    def test_different_game_manifest_is_not_compared(self) -> None:
        other_manifest = copy.deepcopy(self.manifest)
        other_manifest["game_id"] = "different-kuhn-fixture"
        entries = [self.add_entry(make_report(
            self.manifest, BASE_COMMIT, 11, "base", 0.8, 10.0, 1000))]
        entries.append(self.add_entry(make_report(
            other_manifest, CANDIDATE_COMMIT, 11, "candidate", 0.7, 9.0, 900),
            other_manifest))

        document = build_history(entries, BASE_COMMIT)
        self.assertEqual(document["comparisons"], [])
        self.assertTrue(any("baseline commit is absent" in row["reason"]
                            for row in document["excluded"]))

    def test_different_target_is_not_compared(self) -> None:
        entries = [self.add_entry(make_report(
            self.manifest, BASE_COMMIT, 11, "base", 0.8, 10.0, 1000))]
        entries.append(self.add_entry(make_report(
            self.manifest, CANDIDATE_COMMIT, 11, "candidate", 0.7, 9.0, 900,
            target=0.5)))

        document = build_history(entries, BASE_COMMIT)
        self.assertEqual(document["comparisons"], [])
        self.assertTrue(any("baseline commit is absent" in row["reason"]
                            for row in document["excluded"]))

    def test_history_refuses_existing_output(self) -> None:
        output = self.root / "history.json"
        output.write_text("immutable", encoding="utf-8")
        process = subprocess.run([sys.executable, str(PROTOCOL / "history.py"),
            "--entry", "missing.json", "missing-manifest.json",
            "--baseline-commit", BASE_COMMIT, "--output", str(output)],
            capture_output=True, text=True)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("refusing to overwrite", process.stderr)
        self.assertEqual(output.read_text(encoding="utf-8"), "immutable")

    def test_publish_rejects_late_symlink_and_cleans_failed_writes(self):
        from unittest.mock import patch
        output = self.root / "late.json"
        target = self.root / "missing.json"
        output.symlink_to(target)
        with self.assertRaises(FileExistsError):
            publish_history(output, {"ok": True})
        self.assertFalse(target.exists())
        output.unlink()
        with patch("history.json.dump", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                publish_history(output, {"ok": True})
        self.assertFalse(output.exists())
        self.assertEqual(list(self.root.glob(".history-*")), [])
        publish_history(output, {"ok": True})
        self.assertEqual(json.loads(output.read_text()), {"ok": True})

    def test_deterministic_replicates_pair_without_fabricated_seeds(self) -> None:
        entries = []
        for repeat_id, baseline_wall, candidate_wall in (
                ("repeat-1", 10.0, 9.0), ("repeat-2", 11.0, 10.0),
                ("repeat-3", 9.0, 8.0)):
            entries.append(self.add_entry(make_report(
                self.manifest, BASE_COMMIT, 0, f"base-{repeat_id}", 0.8,
                baseline_wall, 1000, replicate_id=repeat_id)))
            entries.append(self.add_entry(make_report(
                self.manifest, CANDIDATE_COMMIT, 0, f"candidate-{repeat_id}", 0.8,
                candidate_wall, 1000, replicate_id=repeat_id)))

        document = build_history(entries, BASE_COMMIT)
        self.assertEqual(validate_document(document, "history-comparison.schema.json"), [])
        comparison = document["comparisons"][0]
        self.assertEqual(comparison["pairing_field"], "replicate_id")
        self.assertEqual(comparison["matched_pair_count"], 3)
        self.assertEqual(comparison["wall_seconds_delta"]["n"], 3)
        self.assertEqual(comparison["wall_seconds_trend"], "improvement")
        self.assertTrue(all(row["baseline_seed"] == row["candidate_seed"] == 0
                            for row in comparison["per_pair"]))

    def test_duplicate_run_ids_exclude_every_occurrence(self) -> None:
        baseline = self.add_entry(make_report(self.manifest, BASE_COMMIT, 11, "base",
                                              0.8, 10.0, 1000))
        candidate = self.add_entry(make_report(self.manifest, CANDIDATE_COMMIT, 11,
                                               "candidate", 0.7, 9.0, 900))
        conflicting = copy.deepcopy(baseline)
        conflicting["report"]["resources"]["wall_seconds"] = 20.0
        for entries in ([baseline, conflicting, candidate], [conflicting, baseline, candidate]):
            document = build_history(entries, BASE_COMMIT)
            self.assertEqual(document["comparisons"], [])
            self.assertIn({"run_id": "base", "reason": "duplicate run_id"}, document["excluded"])
            self.assertEqual(validate_document(document, "history-comparison.schema.json"), [])

    def test_duplicate_replicate_ids_are_marked_ambiguous(self) -> None:
        entries = [
            self.add_entry(make_report(self.manifest, BASE_COMMIT, 0, "base-a", 0.8,
                                       10.0, 1000, replicate_id="same")),
            self.add_entry(make_report(self.manifest, BASE_COMMIT, 0, "base-b", 0.8,
                                       11.0, 1000, replicate_id="same")),
            self.add_entry(make_report(self.manifest, CANDIDATE_COMMIT, 0, "candidate", 0.8,
                                       9.0, 900, replicate_id="same")),
        ]
        comparison = build_history(entries, BASE_COMMIT)["comparisons"][0]
        self.assertEqual(comparison["matched_pair_count"], 0)
        self.assertEqual(comparison["ambiguous_baseline_pairs"], ["same"])

    def test_replicate_label_cannot_pair_different_seeds(self) -> None:
        entries = [
            self.add_entry(make_report(self.manifest, BASE_COMMIT, 11, "base", 0.8,
                                       10.0, 1000, replicate_id="repeat-1")),
            self.add_entry(make_report(self.manifest, CANDIDATE_COMMIT, 23, "candidate", 0.7,
                                       9.0, 900, replicate_id="repeat-1")),
        ]
        document = build_history(entries, BASE_COMMIT)
        self.assertEqual(validate_document(document, "history-comparison.schema.json"), [])
        comparison = document["comparisons"][0]
        self.assertEqual(comparison["matched_pair_count"], 0)
        self.assertEqual(comparison["seed_mismatch_pairs"], ["repeat-1"])
        self.assertEqual(comparison["unmatched_baseline_pairs"], ["repeat-1"])
        self.assertEqual(comparison["unmatched_candidate_pairs"], ["repeat-1"])
        self.assertEqual(comparison["time_to_target_status"], "no_common_pairs")
        self.assertEqual(comparison["quality_worsening"]["n"], 0)

    def test_invalid_replicate_id_is_rejected_by_run_schema(self) -> None:
        report = make_report(self.manifest, BASE_COMMIT, 0, "bad-id", 0.8,
                             10.0, 1000, replicate_id="not safe")
        self.assertTrue(any("replicate_id" in error
                            for error in validate_document(report, "run-report.schema.json")))
        spec = load(PROTOCOL / "examples" / "kuhn-pair" / "egt.json")
        spec["conditions"]["replicate_id"] = "repeat-1"
        self.assertEqual(validate_document(spec, "command-run-spec.schema.json"), [])
        spec["conditions"]["replicate_id"] = "not safe"
        self.assertTrue(any("replicate_id" in error for error in validate_document(
            spec, "command-run-spec.schema.json")))

    def test_runner_refuses_to_overwrite_existing_evidence(self) -> None:
        prior = self.root / "benchmark.json"
        prior.write_text("immutable", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
            require_fresh_outputs((prior, self.root / "new-output.json"))


if __name__ == "__main__":
    unittest.main()
