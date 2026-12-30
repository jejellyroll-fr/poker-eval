import gzip
import hashlib
import json
from pathlib import Path
import unittest

from plo4_range_evidence import range_hash

DIRECTORY = Path(__file__).parent / "experiments" / "issue284_plo4_river_19k"


class CampaignEvidenceTests(unittest.TestCase):
    def test_archived_campaign_and_ranges(self):
        evidence = json.loads((DIRECTORY / "evidence.json").read_text())
        with gzip.open(DIRECTORY / evidence["campaign_file"], "rb") as source:
            raw = source.read()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         evidence["campaign_uncompressed_sha256"])
        campaign = json.loads(raw)
        self.assertEqual(len(campaign["runs"]), 27)
        supplemental = evidence["supplement"]
        with gzip.open(DIRECTORY / supplemental["file"], "rb") as source:
            raw = source.read()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), supplemental["uncompressed_sha256"])
        supplement = json.loads(raw)
        self.assertEqual(supplement["environment"]["solver_binary_sha256"],
                         campaign["environment"]["solver_binary_sha256"])
        self.assertEqual(len(supplement["runs"]), 9)
        self.assertEqual({r["method"] for r in supplement["runs"]}, {"dcfr_hs15"})
        self.assertEqual(len(evidence["runs"]), 36)
        ranges = {}
        for item in evidence["ranges"]:
            with gzip.open(DIRECTORY / item["file"], "rt") as source:
                data = json.load(source)
            hands = [int(mask, 16) for mask in data["combos"]]
            self.assertEqual(len(hands), 19000)
            self.assertEqual(hands, sorted(set(hands)))
            self.assertEqual(range_hash(hands), item["hash"])
            self.assertEqual(data["ordered_compatible_weight"],
                             item["ordered_compatible_weight"])
            ranges[(data["board"], data["seed"])] = item["hash"]
        self.assertEqual(len(ranges), 9)
        for run in campaign["runs"] + supplement["runs"]:
            expected = ranges[(run["game_identity"]["board"], run["seed"])]
            self.assertEqual(run["range_hashes"], [expected, expected])
            self.assertEqual(run["br_mode"], "exact")
            self.assertEqual(run["checkpoints"][-1]["iteration"], 1000)
        for group in evidence["summary"].values():
            for target in group.values():
                timing = target["timing_seconds_min_median_max"]
                self.assertEqual(set(timing), {"solve_seconds", "br_seconds", "elapsed_seconds"})
                self.assertEqual(timing["elapsed_seconds"], target["seconds_min_median_max"])


if __name__ == "__main__":
    unittest.main()
