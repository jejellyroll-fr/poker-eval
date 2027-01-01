import json
import math
import unittest
from pathlib import Path


class AbstractionPolicySweepTest(unittest.TestCase):
    def test_recorded_sweep(self):
        path = (Path(__file__).resolve().parents[1] /
                "benchmarks/baseline/pe_abstraction_policy_sweep.jsonl")
        header, *rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(header["schema"], "pe-abstraction-policy-tradeoff/v3")
        self.assertEqual(len(rows), 26)
        expected = {(policy, buckets, seed)
                    for policy in ("strength_ehs_ehs2", "strength_texture_medium")
                    for buckets in (2, 4, 8, 16)
                    for seed in (0x3492026, 0x3492027, 0x3492028)}
        actual = {(row["policy"], row["strength_options"]["buckets"], row["seed"])
                  for row in rows[2:]}
        self.assertEqual(actual, expected)
        self.assertEqual([row["policy"] for row in rows[:2]],
                         ["none_identity", "lossless_suit"])
        self.assertTrue(rows[0]["projection_lossless"])
        self.assertLessEqual(rows[0]["projection_max_error"], 1e-12)
        self.assertFalse(rows[1]["projection_lossless"])
        self.assertGreater(rows[1]["projection_max_error"], 1e-12)
        for row in rows:
            self.assertEqual(row["projection_weighting"], "seat_combo_prior")
            self.assertTrue(math.isfinite(row["original_exploitability_chips_per_hand"]))
            self.assertGreater(row["joint_mass"], 0)
            self.assertEqual(sum(row["bucket_distribution"]), 64)
            self.assertGreaterEqual(row["unused_seat_bucket_rows"], 0)
            self.assertGreater(row["solve_nanoseconds"], 0)
            self.assertGreater(row["load_nanoseconds"], 0)
            self.assertEqual(row["projection_lossless"], row["projection_max_error"] <= 1e-12)
            self.assertEqual(row["total_abstraction_bytes"],
                             row["model_resident_bytes"] + row["policy_table_bytes"])


if __name__ == "__main__":
    unittest.main()
