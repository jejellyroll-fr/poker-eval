import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import safety_frontier_certificate as certificate


class FrontierCertificateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        results = MODULE / "results"
        cls.raw = (results / "safety-semantic-holdout-v1/report.json").read_bytes()
        cls.report = json.loads((results / "safety-frontier-transfer-v3.json").read_bytes())

    def test_archive_and_line_endings(self):
        self.assertEqual(certificate.audit(self.raw, self.report),
                         {"segments": 1, "priors": 9, "status": "verified"})
        self.assertEqual(certificate.audit(self.raw.replace(b"\n", b"\r\n"), self.report)["status"], "verified")

    def test_reject_changed_source(self):
        with self.assertRaisesRegex(ValueError, "digest"):
            certificate.audit(self.raw + b" ", self.report)

    def test_reject_corrupt_report(self):
        changes = [
            lambda r: r["segments"][0].update(to="1/2"),
            lambda r: r["segments"][0]["active"].__setitem__(0, ["unknown"]),
            lambda r: r["knots"]["0"]["heldout"].update(nominal_ev_chips="0"),
            lambda r: r["knots"]["0"]["weights"].update(r0="1"),
            lambda r: r["all_prior_nominal_ev"]["training"]["uniform_ev_line"].update(slope="0"),
            lambda r: r["all_prior_nominal_ev"]["heldout"]["segments"][0].update(maximizing_models=[]),
            lambda r: r["prior_sensitivity"]["uniform"]["prior"].update(target_solver_seat0="1"),
            lambda r: r["prior_sensitivity"]["uniform"]["heldout_at_generators"][0]["scores"].update(max_regret_chips="0"),
        ]
        for change in changes:
            with self.subTest(change=change):
                report = copy.deepcopy(self.report)
                change(report)
                with self.assertRaises(ValueError):
                    certificate.audit(self.raw, report)


if __name__ == "__main__":
    unittest.main()
