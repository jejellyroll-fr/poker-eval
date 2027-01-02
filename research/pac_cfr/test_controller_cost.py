import copy
import json
import subprocess  # nosec B404: local probe
import tempfile
import unittest

from research.pac_cfr.controller_cost import ROOT, audit_report, build, measure


class ControllerCostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.executable = build(cls.directory.name, "cc")

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_decisions_and_baseline(self):
        for combos in (1, 16, 128):
            for scenario in ("reduced", "float", "tie"):
                with self.subTest(combos=combos, scenario=scenario):
                    row = measure(self.executable, scenario, "controller", combos, 24)
                    counts = row["counts"]
                    if scenario == "reduced":
                        self.assertEqual(counts, [24, 0, 0])
                    elif scenario == "tie":
                        self.assertEqual(counts, [0, 0, 24])
                    else:
                        self.assertEqual(counts[2], 0)
                        if combos > 1:
                            self.assertEqual(counts, [0, 24, 0])
                    baseline = measure(self.executable, scenario, "validate", combos, 30000)
                    self.assertEqual(baseline["counts"], [0, 0, 0])
                    self.assertEqual(baseline["block_bytes"], row["block_bytes"])

    def test_invalid_arguments_rejected(self):
        for args in (("bad", "controller", "1", "1"),
                     ("tie", "bad", "1", "1"),
                     ("tie", "controller", "129", "1"),
                     ("tie", "controller", "1", "0")):
            with self.subTest(args=args):
                command = [str(self.executable), *args]
                result = subprocess.run(command)  # nosemgrep # nosec B603
                self.assertNotEqual(result.returncode, 0)

    def test_recorded_report_and_corruption(self):
        report = json.loads((ROOT / "research/pac_cfr/controller_cost_macos_arm64.json").read_text())
        audit_report(report)
        for field in ("median", "decision", "coverage", "source"):
            broken = copy.deepcopy(report)
            if field == "median":
                broken["cases"][0]["median_ns_per_update"]["controller"] += 1
            elif field == "decision":
                broken["cases"][0]["samples"]["controller"][0]["counts"] = [0, 0, report["iterations"]]
            elif field == "coverage":
                broken["cases"].pop()
            else:
                broken["sources_sha256"].clear()
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit_report(broken)


if __name__ == "__main__":
    unittest.main()
