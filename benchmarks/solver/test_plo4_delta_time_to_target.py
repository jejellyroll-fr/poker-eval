import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plo4_delta_time_to_target import campaign


def fake_runner(solver, preset, combos, iterations, delta):
    return {"elapsed_seconds": iterations * (0.008 if delta else 0.01),
            "report": {"iterations": iterations, "complete": True, "board": "Ks9d4c2hTs",
                       "exploitability_measurement": "exact_post_solve_best_response",
                       "exploitability_mbb_per_game": (120 if delta else 100) / iterations}}


class DeltaTargetTest(unittest.TestCase):
    def test_measured_crossings_and_censoring(self):
        report = campaign(None, ["cfr+"], [512], [1, 2, 4], [65, 20], 3, fake_runner)
        reached, censored = report["cases"][0]["targets"]
        self.assertEqual(reached["exact"]["hits"][0]["iterations"], 2)
        self.assertEqual(reached["delta"]["hits"][0]["iterations"], 2)
        self.assertAlmostEqual(reached["median_speedup"], 1.25)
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


if __name__ == "__main__":
    unittest.main()
