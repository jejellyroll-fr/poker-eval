import gzip
import json
import os
from pathlib import Path
import unittest

from . import isolated_resources as resources
from . import plo_river_campaign as river

REPORT = Path(__file__).resolve().parents[2] / "benchmarks/baseline/pe_cd_cfr_plo_isolated_macos_arm64.json.gz"


class IsolatedResourceTests(unittest.TestCase):
    def test_recorded_resources(self):
        with gzip.open(REPORT, "rt") as stream:
            report = json.load(stream)
        self.assertEqual(report["schema"], "cd-cfr-isolated-resources/v1")
        self.assertEqual(len(report["spots"]), 5)
        self.assertEqual(report["resources"], resources.summarize_resources(report["spots"]))
        self.assertEqual(report["target_summary"], river.summarize(report["spots"]))
        for spot in report["spots"]:
            self.assertEqual(len(spot["runs"]), len(river.MODES) * report["parameters"]["repeats"])
            for run in spot["runs"]:
                self.assertTrue(run["best_snapshot_replayed"])
                self.assertGreater(run["process_wall_seconds"], 0)
                self.assertGreater(run["setup_seconds"], 0)
                self.assertGreater(run["peak_process_rss_bytes"], 0)

    def test_invalid_dimensions(self):
        for rounds, batch, interval, hands, repeats in ((0, 1, 1, 1, 1), (1, 5, 1, 1, 1),
                                                     (1, 1, 1, 1, 0)):
            with self.assertRaises(ValueError):
                resources.campaign(Path("unused"), rounds, batch, interval, hands, repeats)

    @unittest.skipUnless(os.environ.get("PE_CD_CFR_LIBRARY"), "native scheduler not supplied")
    def test_worker_replays_timeout(self):
        row = resources.worker(Path(os.environ["PE_CD_CFR_LIBRARY"]), "k9_certified",
                               "stale", 20, 2, 10, 2, 1e-12)
        self.assertTrue(row["best_snapshot_replayed"])
        self.assertEqual(row["run"]["termination"], "time_budget")


if __name__ == "__main__":
    unittest.main()
