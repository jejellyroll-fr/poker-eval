import gzip
import json
from pathlib import Path
import unittest

from plo4_weighted_river_campaign import compatible_weight, ranges_for

DIRECTORY = Path(__file__).parent / "experiments" / "issue284_weighted_multisize"


class WeightedCampaignTests(unittest.TestCase):
    def test_blocked_joint_weight(self):
        ranges = ["AsAhKdQd:2,AcAd7c6c:1", "AsAhKdQd:3,KhQhJhTh:4"]
        self.assertEqual(compatible_weight(ranges), 15)

    def test_deterministic_ranges(self):
        self.assertEqual(ranges_for("Ks9d4c2hTs", 32, 11),
                         ranges_for("Ks9d4c2hTs", 32, 11))
        with self.assertRaises(ValueError):
            ranges_for("Ks9d4c2hTs", 3, 11)

    def test_published_certificates(self):
        summary = json.loads((DIRECTORY / "summary.json").read_text())
        with gzip.open(DIRECTORY / "profiles.json.gz", "rt") as archive:
            records = [json.loads(line) for line in archive]
        self.assertEqual(len(records), 108)
        identities = {}
        for record in records:
            certificate = record["certificate"]
            profile = record["profile"]
            self.assertEqual(certificate["verdict"], "certified")
            self.assertTrue(certificate["converged"])
            self.assertEqual(certificate["strategy_hash"], profile["strategy_hash"])
            self.assertEqual(certificate["tree_hash"], record["tree"]["tree_hash"])
            self.assertEqual(certificate["combos"]["joint_mass"],
                             record["ordered_compatible_weight"])
            self.assertEqual(certificate["combos"]["joint_mass"],
                             compatible_weight(record["ranges"]))
            key = record["spot"], record["seed"]
            identity = certificate["tree_hash"], tuple(certificate["range_hashes"])
            self.assertEqual(identities.setdefault(key, identity), identity)
            self.assertAlmostEqual(certificate["nashconv"]["chips"],
                                   record["lane"]["metrics"]["nash_conv"], places=8)
        self.assertEqual(len(identities), 9)
        self.assertEqual(len(summary["summary"]), 9)


if __name__ == "__main__":
    unittest.main()
