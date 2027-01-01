"""Check the archived #284 intermediate study without rerunning the solver."""

import gzip
import hashlib
import json
from pathlib import Path
import unittest


REPORT = (Path(__file__).parent / "experiments" / "issue284_tiled" /
          "poker-284-tiled-intermediate.json")


class IntermediateReportTests(unittest.TestCase):
    def test_archived_inputs_and_targets(self):
        report = json.loads(REPORT.read_text())
        with gzip.open(str(REPORT) + ".gz", "rb") as archive:
            payload = archive.read()
        self.assertEqual(hashlib.sha256(payload).hexdigest(), report["fixture_sha256"])
        fixtures = {(f["hole_cards"], f["board"]): f for f in json.loads(payload)}
        self.assertEqual(len(fixtures), 6)
        self.assertEqual(len(report["cases"]), len(fixtures))
        for case in report["cases"]:
            with self.subTest(width=case["hole_cards"], board=case["board"]):
                fixture = fixtures[(case["hole_cards"], case["board"])]
                self.assertEqual(case["status"], "measured")
                self.assertEqual(case["combos"], 2000)
                for seat in fixture["seats"]:
                    self.assertEqual(len(seat["masks"]), case["combos"])
                    self.assertEqual(len(set(seat["masks"])), case["combos"])
                    self.assertEqual(len(seat["weights"]), case["combos"])
                    self.assertTrue(all(w > 0 for w in seat["weights"]))
                    self.assertTrue(all(h.bit_count() == case["hole_cards"]
                                        for h in seat["masks"]))
                self.assertEqual(set(case["methods"]), {"cfr+", "dcfr"})
                for method in case["methods"].values():
                    self.assertEqual(len(method["runs"]), report["repeats"])
                    for run in method["runs"]:
                        points = run["checkpoints"]
                        self.assertEqual([p["iteration"] for p in points], report["checkpoints"])
                        for point in points:
                            self.assertAlmostEqual(point["exploitability_bb"],
                                                   sum(point["unilateral_gains_bb"]) / 2)
                        for fraction, hit in run["targets_pot_fraction"].items():
                            first = next((p for p in points if p["exploitability_bb"] <=
                                          float(fraction) * fixture["pot_bb"]), None)
                            self.assertEqual(None if hit is None else hit["iteration"],
                                             None if first is None else first["iteration"])


if __name__ == "__main__":
    unittest.main()
