import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "research/strategy_generalization"
sys.path.insert(0, str(MODULE))
import hybrid_attribution_certificate as certificate


class AttributionCertificateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        results = MODULE / "results"
        cls.source = results / "hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json"
        cls.report = json.loads((results / "hybrid-shapley-attribution-v2.json").read_bytes())

    def test_archive(self):
        self.assertEqual(certificate.verify(self.source, self.report),
                         {"status": "verified", "models": 9, "orders_per_model": 6})

    def test_corrupt_report(self):
        model = "underfold_stress_seat0"
        changes = [
            lambda r: r.update(semantic_sha256="wrong"),
            lambda r: r["models"][model]["shapley"].update(A="0"),
            lambda r: r["models"][model]["dividends"].update(ABC="123"),
            lambda r: r["models"][model]["marginals"]["A"].update(maximum="123"),
            lambda r: r["prior_sensitivity"]["pairwise_shapley_differences"]["A-B"].update(uniform="123"),
            lambda r: r["interventions"]["A"].update(intervention_node=99),
        ]
        for change in changes:
            with self.subTest(change=change):
                report = copy.deepcopy(self.report)
                change(report)
                with self.assertRaises(ValueError):
                    certificate.verify(self.source, report)


if __name__ == "__main__":
    unittest.main()
