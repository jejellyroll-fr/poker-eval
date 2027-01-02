import sys
import copy
import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
import turn_certified_frontier as frontier


class CertifiedFrontierTest(unittest.TestCase):
    def test_paired_costs_use_each_methods_first_hit_and_censor_missing(self):
        spot, fraction = frontier.SPOTS[0], frontier.TARGETS[0]
        target = {"spot": spot, "seed": 11, "pot_fraction": fraction,
                  "methods": {"cfr": {"status": "reached", "first_observed_horizon": 500},
                              "cfr+": {"status": "reached", "first_observed_horizon": 100},
                              "dcfr": {"status": "censored", "first_observed_horizon": None}}}
        records = [{"spot": spot, "seed": 11, "method": method, "horizon": horizon,
                    "process_seconds": process, "oracle_seconds": oracle}
                   for method, horizon, process, oracle in (("cfr", 500, 10, 4), ("cfr+", 100, 5, 2))]
        result = frontier.paired_cost_summary([target], records)["groups"][0]["methods_vs_cfr"]
        self.assertEqual(result["cfr+"]["process"]["median"], 2)
        self.assertEqual(result["cfr+"]["process_plus_oracle"]["median"], 2)
        self.assertEqual(result["dcfr"]["censored"], 1)
        for invalid in (records[:-1], records + records[:1], [dict(records[0], oracle_seconds=0), records[1]]):
            with self.assertRaises(ValueError):
                frontier.paired_cost_summary([target], invalid)

    def test_archived_paired_cost_summary(self):
        archive = ROOT / "benchmarks/solver/experiments/issue284_turn_certified_frontier_v1.json.gz"
        expected = json.loads(archive.with_name("issue284_turn_paired_cost_summary_v1.json").read_text())
        raw = archive.read_bytes()
        campaign = json.loads(gzip.decompress(raw))
        result = frontier.paired_cost_summary(campaign["targets"], campaign["records"])
        result["campaign_sha256"] = hashlib.sha256(raw).hexdigest()
        self.assertEqual(result, expected)

    def records(self):
        return [
            {"spot": "test", "seed": seed, "method": method, "horizon": horizon,
             "oracle": {"exploitability": (0.00001 if method == "cfr+" or horizon == 2 else 1.0)},
             "native_report": {"timing": {"solve_seconds": float(horizon * (2 if method == "cfr" else 1))}}}
            for seed in (11, 23) for method in frontier.METHODS for horizon in (1, 2)
        ]

    def test_paired_targets_and_censoring(self):
        rows = self.records()
        result = frontier.summarize(rows, [{"id": "test", "pot": 1}], (11, 23), (1, 2))
        first = result[0]
        self.assertEqual(first["methods"]["cfr"]["first_observed_horizon"], 2)
        self.assertEqual(first["methods"]["cfr+"]["first_observed_horizon"], 1)
        self.assertEqual(first["solve_speedup_vs_cfr"]["cfr+"], 4)
        rows[0]["oracle"]["exploitability"] = 1.0
        rows[1]["oracle"]["exploitability"] = 1.0
        result = frontier.summarize(rows, [{"id": "test", "pot": 1}], (11, 23), (1, 2))
        self.assertIsNone(result[0]["solve_speedup_vs_cfr"]["cfr+"])

    def test_rejects_missing_and_duplicate_runs(self):
        rows = self.records()
        for broken in (rows[:-1], rows + [rows[0]]):
            with self.assertRaises(ValueError):
                frontier.summarize(broken, [{"id": "test", "pot": 1}], (11, 23), (1, 2))

    def test_selected_fixture_hash_ignores_unrelated_metadata(self):
        data = json.loads(frontier.FIXTURE.read_text())
        expected = frontier.spots()[1]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.json"
            data["spots"][0]["note"] = "updated description"
            path.write_text(json.dumps(data))
            with patch.object(frontier, "FIXTURE", path):
                self.assertEqual(frontier.spots()[1], expected)
                next(s for s in data["spots"] if s["id"] == frontier.SPOTS[0])["pot"] += 1
                path.write_text(json.dumps(data))
                self.assertNotEqual(frontier.spots()[1], expected)

    def test_rejects_mismatched_native_settings(self):
        archive = ROOT / "benchmarks/solver/experiments/issue284_turn_certified_frontier_v1.json.gz"
        with gzip.open(archive, "rt") as stream:
            row = json.load(stream)["records"][0]
        game = frontier.spots()[0][0]
        for field, value in (("precision", "f32"), ("dcfr_schedule", "hs30"),
                             ("algorithm", "dcfr"), ("cpu_threads", 2)):
            original = row["native_report"][field]
            row["native_report"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "settings"):
                frontier.verify_record(row, game)
            row["native_report"][field] = original

    def test_resources_preserve_missing_rss_and_spread(self):
        rows = [{"spot": frontier.SPOTS[0], "method": "cfr", "horizon": 100,
                 "process_seconds": v, "oracle_seconds": v,
                 "native_report": {"peak_rss_bytes": None, "timing": {"br_seconds": v},
                                   "metrics": dict.fromkeys(("storage_bytes", "terminal_value_batches",
                                                             "terminal_showdown_batches", "infosets"), 2),
                                   "progress": {"target_reached": False}}} for v in (1., 3.)]
        resource = frontier.aggregate([], rows)["resources"][0]
        self.assertIsNone(resource["max_peak_rss_bytes"])
        self.assertEqual(resource["distributions"]["process_seconds"]["spread"], 2.)
        self.assertEqual(resource["stopping_reasons"]["iteration_limit"], 2)

    def test_rejects_impossible_timings_before_oracle(self):
        archive = ROOT / "benchmarks/solver/experiments/issue284_turn_certified_frontier_v1.json.gz"
        with gzip.open(archive, "rt") as stream:
            row = json.load(stream)["records"][0]
        game = frontier.spots()[0][0]
        for field, value in (("solve_seconds", float("nan")), ("br_seconds", -1),
                             ("elapsed_seconds", 1000000)):
            broken = copy.deepcopy(row)
            broken["native_report"]["timing"][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "timing"):
                frontier.verify_record(broken, game)
        row["process_seconds"] = row["native_report"]["timing"]["elapsed_seconds"] / 2
        with self.assertRaisesRegex(ValueError, "timing"):
            frontier.verify_record(row, game)

    def test_matched_ranges_check_contents_not_only_hashes(self):
        seat = {"combos": [{"cards_mask": "0xf", "weight": 1}]}
        row = {"spot": "test", "seed": 11, "policy": {"ranges": [seat, seat]},
               "native_report": {"range_hashes": ["a", "b"]}}
        other = copy.deepcopy(row)
        with patch.object(frontier, "SEEDS", (11,)):
            frontier.verify_matched_ranges([row, other], [{"id": "test"}])
            other["policy"]["ranges"][0]["combos"][0]["weight"] = 0.5
            with self.assertRaisesRegex(ValueError, "unmatched ranges"):
                frontier.verify_matched_ranges([row, other], [{"id": "test"}])


if __name__ == "__main__":
    unittest.main()
