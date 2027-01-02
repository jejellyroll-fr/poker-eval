import hashlib
import json
import os
import subprocess  # nosec B404
import sys
import tempfile
import unittest
from pathlib import Path

from research.discounted_deep_cfr.compare_native_neural_plo4 import checked_point
from research.discounted_deep_cfr.aggregate_native_neural_plo4 import aggregate
from research.discounted_deep_cfr.native_plo4_comparison import card_mask, native_ranges

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/sequence_form/fixtures/weighted_plo4_showdown_v1.json"
SCRIPT = ROOT / "research/discounted_deep_cfr/native_plo4_comparison.py"


class NativeComparisonTest(unittest.TestCase):
    def test_mask_and_range_validation(self):
        self.assertEqual(card_mask(["2c", "Ac", "2d", "As"]),
                         (1 << 0) | (1 << 12) | (1 << 13) | (1 << 51))
        with self.assertRaises(ValueError):
            card_mask(["Ac", "Ac"])
        hand = {"cards": ["Ac", "Kd", "Qh", "Js"], "weight": 1}
        for rows in ([hand, hand], [{**hand, "weight": 0}], [{**hand, "weight": float("nan")}]):
            with self.assertRaises(ValueError):
                native_ranges({"weighted_ranges": [rows, [hand]]})

    def test_checked_point_rejects_changed_policy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            policy = b"[]"
            (path / "policy-1.json").write_bytes(policy)
            report = {"fixture_sha256": "fixture", "checkpoints": [
                {"iteration": 1, "policy_sha256": hashlib.sha256(policy).hexdigest(),
                 "pot_normalized_exploitability": 0.1, "independent_check": {
                     "sequence_form_exploitability": 0.2, "openspiel_exploitability": 0.2}}]}
            (path / "report.json").write_text(json.dumps(report))
            checked_point(path, "fixture", 1)
            (path / "policy-1.json").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "hash"):
                checked_point(path, "fixture", 1)

    def test_archived_seed_aggregation_and_duplicate_rejection(self):
        results = ROOT / "research/discounted_deep_cfr/results"
        for prefix, names in (
                ("native-neural-plo4", ("native-neural-plo4-v1", "native-neural-plo4-seed2",
                                       "native-neural-plo4-seed3")),
                ("native-discounted-plo4", tuple(f"native-discounted-plo4-seed{i}" for i in (1, 2, 3)))):
            runs = [results / name for name in names]
            expected = json.loads((results / f"{prefix}-aggregate-v1.json").read_text())
            self.assertEqual(aggregate(FIXTURE, runs), expected)
            with self.assertRaisesRegex(ValueError, "duplicate seed"):
                aggregate(FIXTURE, [runs[0], runs[0]])

    @unittest.skipUnless(os.environ.get("PE_PLO4_LOCK_SOLVE"), "native executable not supplied")
    def test_native_export_agrees_with_independent_evaluators(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "native"
            command = [sys.executable, str(SCRIPT), "--fixture", str(FIXTURE),
                       "--binary", os.environ["PE_PLO4_LOCK_SOLVE"], "--output", str(output),
                       "--checkpoints", "1", "5"]
            subprocess.run(command, check=True, capture_output=True)  # nosec B603  # nosemgrep
            report = json.loads((output / "report.json").read_text())
            self.assertEqual([p["iteration"] for p in report["checkpoints"]], [1, 5])
            for point in report["checkpoints"]:
                check = point["independent_check"]
                self.assertAlmostEqual(check["sequence_form_exploitability"],
                                       point["native_exploitability_chips"], places=6)
            before = (output / "report.json").read_bytes()
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)  # nosec B603  # nosemgrep
            self.assertEqual((output / "report.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
