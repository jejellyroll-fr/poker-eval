import copy
import json
import os
from pathlib import Path
import unittest

from benchmarks.solver.abstraction_cross_board_texture import run, validate

REPORT = Path(__file__).resolve().parents[1] / "baseline/pe_abstraction_cross_board_texture_macos_arm64.json"


class CrossBoardTextureTest(unittest.TestCase):
    def test_recorded_report(self):
        report = json.loads(REPORT.read_text())["experiment"]
        validate(report)
        self.assertEqual(report["texture_groups"], 3)
        self.assertGreater(report["boards"][0]["projection_max_error"], 0)
        self.assertEqual(report["boards"][0]["texture_id"], report["boards"][1]["texture_id"])

    def test_invalid_evidence(self):
        report = json.loads(REPORT.read_text())["experiment"]
        for index, field, value in ((0, "joint_mass", float("nan")),
                                    (2, "projection_max_error", 0.1),
                                    (1, "board_mask", report["boards"][0]["board_mask"])):
            bad = copy.deepcopy(report)
            bad["boards"][index][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(bad)

    @unittest.skipUnless(os.environ.get("PE_TEXTURE_BINARY"), "native binary not supplied")
    def test_native(self):
        report = run(Path(os.environ["PE_TEXTURE_BINARY"]).resolve())["experiment"]
        recorded = json.loads(REPORT.read_text())["experiment"]
        for field in ("schema", "texture_groups", "exact_board_groups", "combos_per_seat",
                      "exact_probability_rows", "texture_probability_rows"):
            self.assertEqual(report[field], recorded[field])
        for actual, expected in zip(report["boards"], recorded["boards"]):
            for field in ("board_mask", "texture_id"):
                self.assertEqual(actual[field], expected[field])
            for field in ("projection_max_error", "reference_exploitability", "projected_exploitability", "joint_mass"):
                self.assertAlmostEqual(actual[field], expected[field], places=9)


if __name__ == "__main__":
    unittest.main()
