"""Bounded independent river campaign checks."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from benchmarks.solver.plo4_independent_river import run
from benchmarks.solver.plo4_time_to_target import spot_by_id

RANGES = ["AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:1,KcKd7h6h:1.5",
          "AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1"]


class IndependentRiverTests(unittest.TestCase):
    def test_rejects_unmatched_game_and_incomplete_repetitions(self):
        spot = spot_by_id("k9_certified")
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "campaign"
            for game, methods, seeds, checkpoints in (
                    (dict(spot, bet_size=1), ["cfr"], [1, 2, 3], [1]),
                    (spot, ["cfr"], [1, 2], [1]),
                    (spot, ["cfr"], [1, 2, 3], [2, 1]),
                    (spot, ["unknown"], [1, 2, 3], [1])):
                with self.assertRaises(ValueError):
                    run(Path("/unused"), game, RANGES, methods, seeds, checkpoints, output)
                self.assertFalse(output.exists())

    @unittest.skipUnless(os.environ.get("PE_PLO4_LANE_BINARY"), "native lane not supplied")
    def test_weighted_training_converges_on_declared_game(self):
        # Without root priors in training this fixture stays above 10% of pot.
        with tempfile.TemporaryDirectory() as root:
            report = run(Path(os.environ["PE_PLO4_LANE_BINARY"]), spot_by_id("k9_certified"),
                         RANGES, ["cfr_plus"], [11, 23, 37], [1000], Path(root) / "campaign")
            for entry in report["runs"]:
                self.assertLess(entry["observations"][0]["quality_pct_pot"], 0.1)

    @unittest.skipUnless(os.environ.get("PE_PLO4_LANE_BINARY"), "native lane not supplied")
    def test_native_frozen_checkpoint_agreement(self):
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "campaign"
            report = run(Path(os.environ["PE_PLO4_LANE_BINARY"]), spot_by_id("k9_certified"),
                         RANGES, ["cfr", "cfr_plus", "dcfr"], [11, 23, 37], [2, 5], output)
            self.assertEqual(len(report["runs"]), 9)
            self.assertEqual(json.loads((output / "summary.json").read_text()), report)
            for entry in report["runs"]:
                self.assertEqual(len(entry["observations"]), 2)
                for row in entry["observations"]:
                    self.assertGreaterEqual(row["oracle_seconds"], 0)
                    self.assertTrue((output / (row["artifact_stem"] + ".profile.json")).exists())


if __name__ == "__main__":
    unittest.main()
