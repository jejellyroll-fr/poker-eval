import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import plo4_wide_seed_campaign as campaign

PUBLISHED = Path(__file__).parent / "experiments/issue284_wide_seeds"


class PublishedSeedCampaignTests(unittest.TestCase):
    def test_published_summary_matches_certified_grid(self):
        report = campaign.summarize_seeds(PUBLISHED, (11, 23, 37), 512)
        self.assertEqual(report, json.loads((PUBLISHED / "seed_summary.json").read_text()))
        for result in report["results"].values():
            for target in campaign.wide.TARGETS:
                self.assertEqual(result[str(target)]["reached"], 0)
                self.assertIsNone(result[str(target)]["paired_speedup_vs_dcfr"]["median"])


class SeedCampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.boards = (("a", "Ks9d4c2hTs", 63, 68.5),)
        self.methods = {"dcfr": [], "cfr": []}
        self.points = (100, 250)
        self.patch = patch.multiple(campaign.wide, BOARDS=self.boards, METHODS=self.methods,
                                    CHECKPOINTS=self.points)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        for seed in (11, 23):
            folder = self.root / str(seed)
            folder.mkdir()
            manifest = {"seed": seed, "width": 4, "boards": self.boards, "methods": self.methods,
                        "checkpoints": self.points, "binary_revision": "rev", "tree": {}, "workers": 1,
                        "environment": {"lane_sha256": "a", "certifier_sha256": "b"}}
            (folder / "manifest.json").write_text(json.dumps(manifest))
            ranges = campaign.wide.ranges_for(self.boards[0][1], 4, seed)
            campaign.wide.append_record(folder / "ranges.jsonl.gz", {"spot": "a", "board": self.boards[0][1],
                                        "ranges": ranges})
            mass = campaign.wide.compatible_weight(ranges)
            for method in self.methods:
                for iteration in self.points:
                    cert = {"verdict": "certified", "converged": True, "mode": "exact", "guarantee": "nash",
                            "tree_hash": "tree", "range_hashes": [str(seed)], "strategy_hash": "policy",
                            "combos": {"joint_mass": mass}, "averaging": "average_policy",
                            "exactness_scope": {"all_legal_deviations": True}, "nashconv": {"chips": 1},
                            "exploitability": {"percent_of_reference_pot": .05 if seed == 11 else 1.}}
                    row = {"spot": "a", "board": self.boards[0][1], "method": method, "iteration": iteration,
                           "seed": seed, "tree": {"tree_hash": "tree"}, "strategy_hash": "policy",
                           "ordered_compatible_weight": mass, "certificate": cert,
                           "lane": {"range_hashes": [str(seed)], "combos": 4, "peak_rss_bytes": 100,
                                    "metrics": {"nash_conv": 1}}, "solve_process_seconds": 2.,
                           "certification_process_seconds": 1., "end_to_end_seconds": 3.}
                    campaign.wide.append_record(folder / "records.jsonl.gz", row)

    def test_partial_hits_do_not_produce_speedup(self):
        report = campaign.summarize_seeds(self.root, (11, 23), 4)
        target = report["results"]["a/cfr"]["0.1"]
        self.assertEqual(target["reached"], 1)
        self.assertIsNone(target["median_seconds_all_seeds"])
        self.assertIsNone(target["paired_speedup_vs_dcfr"]["median"])
        self.assertEqual(report["results"]["a/cfr"]["final_quality_pct"]["per_seed"], [.05, 1.])

    def test_duplicate_and_changed_binary_rejected(self):
        path = self.root / "23" / "records.jsonl.gz"
        original = path.read_bytes()
        campaign.wide.append_record(path, campaign.wide.read_records(path)[0])
        with self.assertRaises(ValueError):
            campaign.summarize_seeds(self.root, (11, 23), 4)
        path.write_bytes(original)
        manifest = self.root / "23" / "manifest.json"
        data = json.loads(manifest.read_text())
        data["binary_revision"] = "other"
        manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            campaign.summarize_seeds(self.root, (11, 23), 4)


if __name__ == "__main__":
    unittest.main()
