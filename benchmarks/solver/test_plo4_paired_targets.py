import copy
import unittest

from benchmarks.solver import plo4_paired_targets as paired


def run(method, seed, solve=2):
    spot = paired.probe.spot_by_id("k9_certified")
    hashes = ["sha256:" + str(seed % 10) * 64] * 2
    game = {k: spot[k] for k in ("board", "pot", "stack", "bet_size")}
    game.update(game="plo4", big_blind=2, first_to_act=1, combos=512, range_hashes=hashes)
    return {"spot": spot["id"], "method": method, "seed": seed, "game_identity": game,
            "range_hashes": hashes, "precision": "f64", "solver_precision": "f32-strategy+f64-updates",
            "cpu_threads": 1, "range_mode": "sampled", "br_mode": "exact", "guarantee": "nash",
            "checkpoints": [
                {"iteration": 10, "solve_seconds": solve / 2, "elapsed_seconds": solve / 2 + .1,
                 "br_seconds": .1, "exploitability_mbb_per_game": 1000,
                 "nash_conv": 4, "br_gap": [2, 2]},
                {"iteration": 20, "solve_seconds": solve, "elapsed_seconds": solve + .2,
                 "br_seconds": .1, "exploitability_mbb_per_game": 1,
                 "nash_conv": .004, "br_gap": [.002, .002]}]}


class PairedTargetTests(unittest.TestCase):
    def setUp(self):
        self.runs = [run(m, s, t) for m, t in (("dcfr", 2), ("cfr", 1)) for s in (11, 23, 37)]

    def compare(self, runs):
        return paired.compare(runs, ["k9_certified"], ["dcfr", "cfr"], [11, 23, 37], "dcfr")["comparisons"]

    def test_matched_pairs_and_checkpoint_bracket(self):
        row = self.compare(self.runs)[0]
        self.assertTrue(row["all_seeds_matched"])
        self.assertEqual(row["paired_speedups"]["solve_seconds"]["median"], 2)
        self.assertEqual(row["pairs"][0]["candidate_hit"]["lower_iteration"], 10)
        self.assertAlmostEqual(row["pairs"][0]["candidate_hit"]["br_seconds"], .2)

    def test_missing_incomparable_uncertified_and_censored(self):
        for change in ("missing", "identity", "br", "censored", "timing"):
            runs = copy.deepcopy(self.runs)
            if change == "missing":
                runs.pop()
            elif change == "identity":
                runs[-1]["cpu_threads"] = 2
            elif change == "br":
                runs[-1]["br_mode"] = "sampled"
            elif change == "censored":
                runs[-1]["checkpoints"][-1]["exploitability_mbb_per_game"] = 10000
            else:
                runs[-1]["checkpoints"][-1]["solve_seconds"] = float("nan")
            with self.subTest(change=change):
                row = self.compare(runs)[0]
                self.assertFalse(row["all_seeds_matched"])
                self.assertIsNone(row["paired_speedups"]["solve_seconds"])

    def test_duplicate_runs_rejected(self):
        with self.assertRaises(ValueError):
            self.compare([*self.runs, self.runs[0]])

    def test_inconsistent_quality_is_unverified_even_after_hit(self):
        for field, value in (("nash_conv", 1), ("br_gap", [0, 0]),
                             ("exploitability_pct_of_pot", 10)):
            candidate = copy.deepcopy(self.runs[-1])
            candidate["checkpoints"][-1][field] = value
            with self.subTest(field=field):
                self.assertEqual(paired.hit(candidate, 2000), ("unverified", None))

    def test_missing_quality_evidence_is_unverified(self):
        candidate = copy.deepcopy(self.runs[-1])
        del candidate["checkpoints"][0]["br_gap"]
        self.assertEqual(paired.hit(candidate, 2000), ("unverified", None))


if __name__ == "__main__":
    unittest.main()
