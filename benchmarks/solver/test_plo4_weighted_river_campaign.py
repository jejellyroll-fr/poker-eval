import gzip
from itertools import combinations
import random
import json
from pathlib import Path
import unittest

from plo4_weighted_river_campaign import CARDS, compatible_weight, parse_range, ranges_for, summarize

DIRECTORY = Path(__file__).parent / "experiments" / "issue284_weighted_multisize"


class WeightedCampaignTests(unittest.TestCase):
    def test_blocked_joint_weight(self):
        ranges = ["AsAhKdQd:2,AcAd7c6c:1", "AsAhKdQd:3,KhQhJhTh:4"]
        self.assertEqual(compatible_weight(ranges), 15)

    def test_invalid_weights_and_duplicates(self):
        for text in ("AsAhKdQd:nan", "AsAhKdQd:inf", "AsAhKdQd:-1",
                     "AsAhKdQd:1,AhAsKdQd:2", "AsAsKdQd:1"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                compatible_weight([text, "AcAd7c6c:1"])

    def test_inclusion_exclusion_matches_pairs(self):
        rng = random.Random(7)
        hands = ["".join(cards) for cards in combinations(CARDS[:9], 4)]
        ranges = [",".join(f"{h}:{rng.choice((0, .5, 1, 3))}" for h in rng.sample(hands, 30))
                  for _ in range(2)]
        a, b = map(parse_range, ranges)
        expected = sum(x * y for m, x in a for n, y in b if not m & n)
        self.assertEqual(compatible_weight(ranges), expected)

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
        computed = summarize(records)
        for key in ("summary", "matched_wall_seconds", "quality_at_1000", "checkpoint_costs"):
            self.assertEqual(summary[key], computed[key])
        for group in summary["checkpoint_costs"].values():
            for row in group:
                self.assertEqual(row["range_sizes"], [32, 32])
                self.assertGreaterEqual(row["native_br_seconds"], 0)
                self.assertGreater(row["peak_rss_bytes"], 0)
        for budgets in summary["matched_wall_seconds"].values():
            for budget, rows in budgets.items():
                for row in rows:
                    if row["iteration"] is not None:
                        self.assertLessEqual(row["solve_process_seconds"], float(budget))


if __name__ == "__main__":
    unittest.main()
