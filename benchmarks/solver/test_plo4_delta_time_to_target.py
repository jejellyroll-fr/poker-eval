import sys
import unittest
import json
import math
import statistics
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plo4_delta_time_to_target import campaign


def fake_runner(solver, preset, combos, iterations, delta):
    return {"elapsed_seconds": iterations * (0.008 if delta else 0.01) + 0.1,
            "report": {"iterations": iterations, "complete": True, "board": "Ks9d4c2hTs",
                       "exploitability_measurement": "exact_post_solve_best_response",
                       "solve_seconds": iterations * (0.008 if delta else 0.01),
                       "best_response_seconds": .001, "peak_rss_bytes": 1000,
                       "seed": None, "precision": "float64", "public_infosets": 4,
                       "terminal_value_batches": 10, "terminal_showdown_batches": 5,
                       "stopping_reason": "iteration_limit",
                       "delta_sweep": [{"updates": 2}] if delta else None,
                       "exploitability_mbb_per_game": (120 if delta else 100) / iterations}}


class DeltaTargetTest(unittest.TestCase):
    def test_archived_frozen_profile_campaign(self):
        path = (Path(__file__).resolve().parents[1] /
                "baseline/pe_plo4_delta_time_to_target_certified_v1.json")
        report = json.loads(path.read_text())
        self.assertEqual(report["schema"], "pe-plo4-delta-time-target/v3")
        self.assertEqual(len(report["cases"]), 6)
        count = 0
        for case in report["cases"]:
            self.assertEqual(len(case["samples"]), 3)
            for sample in case["samples"]:
                for lane in ("exact", "delta"):
                    self.assertEqual(len(sample[lane]), 5)
                    for row in sample[lane]:
                        count += 1
                        q = row["exploitability_mbb_per_game"]
                        self.assertLessEqual(abs(q - row["solver_exploitability_mbb_per_game"]),
                                             max(1e-6, abs(q)*1e-8))
            for target in case["targets"]:
                self.assertTrue(target["certified"])
                self.assertEqual(target["evaluator"], "frozen_profile_plo4_certifier")
        self.assertEqual(count, 180)

    def test_archived_report(self):
        path = (Path(__file__).resolve().parents[1] /
                "baseline/pe_plo4_delta_time_to_target.json")
        report = json.loads(path.read_text())
        self.assertEqual(report["schema"], "pe-plo4-delta-time-target/v2")
        self.assertEqual(len(report["cases"]), 6)
        for case in report["cases"]:
            for target in case["targets"]:
                self.assertFalse(target["certified"])
                self.assertEqual(target["evaluator"], "solver_internal_br")
                for lane in ("exact", "delta"):
                    hits = target[lane]["hits"]
                    self.assertEqual(target[lane]["reached"], sum(h is not None for h in hits))
                    if all(hits):
                        for field in ("solve_seconds", "best_response_seconds", "process_seconds"):
                            values = [h[field] for h in hits]
                            timing = target[lane]["timing"][field]
                            self.assertAlmostEqual(timing["median"], statistics.median(values))
                            self.assertAlmostEqual(timing["spread"], max(values) - min(values))
                        self.assertTrue(all(h["peak_rss_bytes"] > 0 for h in hits))
                if target["median_speedup"] is not None:
                    a, b = (target[lane]["timing"]["solve_seconds"]["median"]
                            for lane in ("exact", "delta"))
                    self.assertTrue(math.isclose(target["median_speedup"], a / b))

    def test_measured_crossings_and_censoring(self):
        report = campaign(None, ["cfr+"], [512], [1, 2, 4], [65, 20], 3, fake_runner)
        reached, censored = report["cases"][0]["targets"]
        self.assertEqual(reached["exact"]["hits"][0]["iterations"], 2)
        self.assertEqual(reached["delta"]["hits"][0]["iterations"], 2)
        self.assertAlmostEqual(reached["median_speedup"], 1.25)
        self.assertEqual(reached["evaluator"], "solver_internal_br")
        self.assertFalse(reached["certified"])
        hit = reached["delta"]["hits"][0]
        self.assertEqual(hit["peak_rss_bytes"], 1000)
        self.assertEqual(hit["delta_sweep"][0]["updates"], 2)
        self.assertEqual(reached["delta"]["timing"]["solve_seconds"]["spread"], 0)
        self.assertEqual(censored["exact"]["reached"], 0)
        self.assertIsNone(censored["median_speedup"])

    def test_invalid_checkpoint_rejected(self):
        with self.assertRaises(ValueError):
            campaign(None, ["cfr+"], [512], [2, 1], [1], 1, fake_runner)

        def invalid(*args):
            result = fake_runner(*args)
            result["report"]["complete"] = False
            return result

        with self.assertRaises(ValueError):
            campaign(None, ["cfr+"], [512], [1], [1], 1, invalid)

        def impossible_timing(*args):
            result = fake_runner(*args)
            result["report"]["solve_seconds"] = result["elapsed_seconds"] + 1
            return result

        with self.assertRaises(ValueError):
            campaign(None, ["cfr+"], [512], [1], [1], 1, impossible_timing)

    def test_independent_certificate_required_and_used(self):
        def certified(*args):
            result = fake_runner(*args)
            report = result["report"]
            report["independent_br"] = {
                "verdict": "certified", "converged": True, "seconds": .02,
                "exploitability_mbb_per_game": report["exploitability_mbb_per_game"]}
            return result

        report = campaign(None, ["cfr+"], [512], [1, 2], [65], 1, certified,
                          independent=True)
        target = report["cases"][0]["targets"][0]
        self.assertTrue(target["certified"])
        self.assertEqual(target["evaluator"], "frozen_profile_plo4_certifier")
        self.assertEqual(target["exact"]["hits"][0]["best_response_seconds"], .02)
        with self.assertRaisesRegex(ValueError, "did not certify"):
            campaign(None, ["cfr+"], [512], [1], [65], 1, fake_runner,
                     independent=True)

        def disagreement(*args):
            result = certified(*args)
            result["report"]["independent_br"]["exploitability_mbb_per_game"] += 1
            return result

        with self.assertRaisesRegex(ValueError, "disagrees"):
            campaign(None, ["cfr+"], [512], [1], [65], 1, disagreement,
                     independent=True)


if __name__ == "__main__":
    unittest.main()
