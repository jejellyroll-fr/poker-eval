import copy
import hashlib
import json
import subprocess  # nosec B404  # nosemgrep
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from research.discounted_deep_cfr.compare_plo4_baselines import compare, load_run
from research.sequence_form.plo_reference import load_weighted_plo_fixture

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/sequence_form/fixtures/weighted_plo4_showdown_v1.json"
SCRIPT = ROOT / "research/discounted_deep_cfr/compare_tabular_plo4.py"


class CompareBaselinesTest(unittest.TestCase):
    def test_expansion_budget_precedes_showdown_enumeration(self):
        with patch("research.sequence_form.plo_reference.enumerate_weighted_plo_showdowns") as expand:
            with self.assertRaisesRegex(ValueError, "expansion budget"):
                load_weighted_plo_fixture(FIXTURE, max_hand_pairs=1)
            expand.assert_not_called()

    def test_rejects_negative_quality_and_invalid_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "run"
            original = self.make_run(directory, "tabular-plo4-time-to-target/v1", "dcfr")
            for field, value in (("pot_normalized_exploitability", -0.1),
                                 ("solve_seconds", float("nan")), ("elapsed_seconds", 0)):
                altered = copy.deepcopy(original)
                altered["checkpoints"][0][field] = value
                (directory / "report.json").write_text(json.dumps(altered))
                with self.assertRaises(ValueError):
                    load_run(directory)

    def make_run(self, directory, schema, label):
        directory.mkdir()
        raw = b"[]\n"
        (directory / "policy-1.json").write_bytes(raw)
        report = {"schema": schema, "fixture_id": "test", "fixture_sha256": "abc",
                  "initial_pot_units": 2, "bet_units": 1, "solver": label,
                  "variant": "discounted", "baseline": "learned", "seed": 1,
                  "peak_rss_native": 1, "peak_rss_unit": "bytes",
                  "checkpoints": [{"iteration": 1, "pot_normalized_exploitability": 0.1,
                                   "solve_seconds": 1, "elapsed_seconds": 2,
                                   "policy_sha256": hashlib.sha256(raw).hexdigest(),
                                   "independent_check": {"sequence_form_exploitability": 0.2,
                                                         "openspiel_exploitability": 0.2}}]}
        (directory / "report.json").write_text(json.dumps(report))
        return report

    def test_matched_reports_and_censoring(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            self.make_run(a, "tabular-plo4-time-to-target/v1", "dcfr")
            neural = self.make_run(b, "neural-plo4-time-to-target/v1", "")
            result = compare([a, b], [0.1, 0.01])
            self.assertEqual(result["runs"][0]["targets"]["0.1"]["iteration"], 1)
            self.assertEqual(result["runs"][1]["targets"]["0.01"]["status"], "censored")
            for key, value in (("fixture_sha256", "different"), ("initial_pot_units", 3)):
                changed = copy.deepcopy(neural)
                changed[key] = value
                (b / "report.json").write_text(json.dumps(changed))
                with self.assertRaises(ValueError):
                    compare([a, b], [0.1])
            (b / "report.json").write_text(json.dumps(neural))
            (b / "policy-1.json").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "hash"):
                load_run(b)

    def test_tabular_exports_certified_policies_without_overwriting(self):
        with tempfile.TemporaryDirectory() as tmp:
            for solver in ("cfr-plus", "dcfr"):
                output = Path(tmp) / solver
                command = [sys.executable, str(SCRIPT), "--fixture", str(FIXTURE),
                           "--output", str(output), "--solver", solver,
                           "--iterations", "2", "--checkpoints", "1", "2"]
                subprocess.run(command, check=True, capture_output=True)  # nosec B603  # nosemgrep
                report, label = load_run(output)
                self.assertEqual(label, solver)
                self.assertEqual([p["iteration"] for p in report["checkpoints"]], [1, 2])
                before = (output / "report.json").read_bytes()
                result = subprocess.run(command, capture_output=True)  # nosec B603  # nosemgrep
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((output / "report.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
