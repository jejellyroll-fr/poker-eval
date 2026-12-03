#!/usr/bin/env python3
"""Exercise deterministic, leakage-checked issue #460 split assignments."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "research/population_calibration/synthetic_observations_v1.json"
SPLITTER = ROOT / "research/population_calibration/split_observations.py"
sys.path.insert(0, str(SPLITTER.parent))
from validate_observations import ObservationError, context_hash, validate_dataset


class PopulationCalibrationSplitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.dataset = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def write_campaign(self, method: str, rows: list[tuple[str, str, int, int]],
                       holdout_fraction: float = 0.25) -> Path:
        sources = []
        for index, (group, manifest, start_day, end_day) in enumerate(rows):
            data = copy.deepcopy(self.dataset)
            data["dataset_id"] = f"split-test-{index}"
            data["sampling_window"] = {
                "start_utc": f"2026-01-{start_day:02d}T00:00:00Z",
                "end_utc": f"2026-01-{end_day:02d}T00:00:00Z",
            }
            source_path = self.directory / manifest
            source_path.write_text(json.dumps(data), encoding="utf-8")
            sources.append({
                "manifest": manifest,
                "group_id": group,
                "start_utc": f"2026-01-{start_day:02d}T00:00:00Z",
                "end_utc": f"2026-01-{end_day:02d}T00:00:00Z",
            })
        campaign_path = self.directory / "campaign.json"
        campaign_path.write_text(json.dumps({
            "schema": "pe-population-calibration-campaign/v1",
            "campaign_id": "split-test",
            "split_method": method,
            "holdout_fraction": holdout_fraction,
            "seed": 7,
            "datasets": sources,
        }), encoding="utf-8")
        return campaign_path

    def run_split(self, campaign: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SPLITTER), str(campaign)],
                              capture_output=True, text=True, check=False)

    def test_chronological_split_is_disjoint_and_ordered(self) -> None:
        campaign = self.write_campaign("chronological", [
            ("g1", "one.json", 1, 2), ("g2", "two.json", 2, 3),
            ("g3", "three.json", 3, 4), ("g4", "four.json", 4, 5),
        ])
        result = self.run_split(campaign)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(len(report["train"]), 3)
        self.assertEqual(len(report["validation"]), 1)
        self.assertEqual(report["group_overlap"], [])
        self.assertTrue(report["chronological_order"])

    def test_chronological_split_rejects_overlapping_windows(self) -> None:
        campaign = self.write_campaign("chronological", [
            ("g1", "one.json", 1, 3), ("g2", "two.json", 2, 4),
        ], 0.5)
        result = self.run_split(campaign)
        self.assertEqual(result.returncode, 2)
        self.assertIn("windows overlap", result.stderr)

    def test_grouped_split_keeps_a_group_whole(self) -> None:
        campaign = self.write_campaign("grouped", [
            ("shared-a", "one.json", 1, 2), ("shared-a", "two.json", 2, 3),
            ("heldout-b", "three.json", 3, 4), ("heldout-c", "four.json", 4, 5),
        ])
        result = self.run_split(campaign)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        train_groups = {row["group_id"] for row in report["train"]}
        validation_groups = {row["group_id"] for row in report["validation"]}
        self.assertFalse(train_groups & validation_groups)
        self.assertEqual(report["group_overlap"], [])

    def test_output_cannot_overwrite_a_source_corpus(self) -> None:
        campaign = self.write_campaign("grouped", [
            ("g1", "one.json", 1, 2), ("g2", "two.json", 2, 3),
        ], 0.5)
        source_before = (self.directory / "one.json").read_bytes()
        result = subprocess.run(
            [sys.executable, str(SPLITTER), str(campaign),
             "--output", str(self.directory / "one.json")],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("must not overwrite", result.stderr)
        self.assertEqual((self.directory / "one.json").read_bytes(), source_before)

    def test_invalid_split_method_is_a_validation_error(self) -> None:
        campaign = self.write_campaign("grouped", [
            ("g1", "one.json", 1, 2), ("g2", "two.json", 2, 3),
        ], 0.5)
        manifest = json.loads(campaign.read_text(encoding="utf-8"))
        manifest["split_method"] = []
        campaign.write_text(json.dumps(manifest), encoding="utf-8")
        result = self.run_split(campaign)
        self.assertEqual(result.returncode, 2)
        self.assertIn("split_method must be", result.stderr)

    def test_ordered_history_allows_a_seat_to_act_again(self) -> None:
        dataset = copy.deepcopy(self.dataset)
        observation = dataset["observations"][0]
        observation["context"]["ordered_history"].append(
            {"seat": 2, "position": "UTG", "action": "raise", "size_bb": 6.0})
        observation["context_sha256"] = context_hash(observation["context"])
        self.assertEqual(validate_dataset(dataset)["status"], "valid")

    def test_witness_rejects_numerically_identical_policies(self) -> None:
        dataset = copy.deepcopy(self.dataset)
        witness = dataset["non_identifiability_witness"]
        witness["latent_policies"][1]["by_hand_class"] = {
            class_id: {action_id: float(value) for action_id, value in distribution.items()}
            for class_id, distribution in witness["latent_policies"][0]["by_hand_class"].items()
        }
        with self.assertRaisesRegex(ObservationError, "distinct at the hand-class level"):
            validate_dataset(dataset)


if __name__ == "__main__":
    unittest.main()
