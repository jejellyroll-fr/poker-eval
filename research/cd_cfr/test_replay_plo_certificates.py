import copy
import gzip
import json
from fractions import Fraction
from itertools import product
from pathlib import Path
import random
import unittest
from unittest.mock import patch

from research.cd_cfr import replay_plo_certificates as replay
from research.cd_cfr.response_oracle import best_response_gap

REPORT = Path(__file__).resolve().parents[2] / "benchmarks/baseline/pe_cd_cfr_plo_rivers.json.gz"


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(REPORT, "rt") as stream:
            cls.report = json.load(stream)
        cls.spots = replay.campaign.SPOTS.read_bytes()
        spot = json.loads(cls.spots)["spots"][0]
        cls.game = replay.campaign.fixture(spot, cls.report["parameters"]["hands"])

    def test_recorded_snapshots(self):
        result = replay.verify(self.report, self.spots)
        self.assertEqual(result["verified_frozen_policies"], 105)
        self.assertFalse(result["historical_checkpoints_verified"])

    def test_independent_response_oracle_matches_campaign(self):
        rng = random.Random(356)  # nosec B311: deterministic test data
        n = self.game["hands"]
        for _ in range(12):
            policy = [Fraction(rng.randrange(9), 8) for _ in range(4 * n)]
            self.assertEqual(best_response_gap(self.game, policy),
                             replay.campaign.exact_gap(self.game, policy))

    def test_replay_does_not_use_campaign_response_code(self):
        run = self.report["spots"][0]["runs"][0]
        with patch.object(replay.campaign, "exact_gap", side_effect=AssertionError("shared oracle")):
            self.assertEqual(replay.verify_run(self.game, run), Fraction(run["best_nashconv"]))

    def test_best_responses_against_exhaustive_pure_policies(self):
        game = {"hands": 2, "half": Fraction(3), "bet": Fraction(2), "mass": 10,
                "pairs": [(0, 0, 2, 1), (0, 1, 3, -1), (1, 0, 4, -1), (1, 1, 1, 1)]}

        def payoff(policy):
            total = Fraction(0)
            for i, j, weight, sign in game["pairs"]:
                x, y, z, w = (policy[i], policy[2 + j], policy[4 + i], policy[6 + j])
                bet_root = (1 - w) * 3 + w * sign * 5
                bet_after_check = (1 - z) * -3 + z * sign * 5
                check_root = (1 - y) * sign * 3 + y * bet_after_check
                total += Fraction(weight, 10) * (x * bet_root + (1 - x) * check_root)
            return total

        rng = random.Random(3561)  # nosec B311: deterministic test data
        for _ in range(10):
            policy = [Fraction(rng.randrange(5), 4) for _ in range(8)]
            results = []
            for slots in ((0, 1, 4, 5), (2, 3, 6, 7)):
                values = []
                for actions in product((0, 1), repeat=len(slots)):
                    candidate = policy.copy()
                    for slot, action in zip(slots, actions):
                        candidate[slot] = action
                    values.append(payoff(candidate))
                results.append(values)
            self.assertEqual(best_response_gap(game, policy), max(results[0]) - min(results[1]))

    def test_reject_tampered_policy_certificate_and_identity(self):
        original = self.report["spots"][0]["runs"][0]
        for field in ("policy", "gap", "identity", "version"):
            run = copy.deepcopy(original)
            if field == "policy":
                run["best_policy"][0] = float("nan")
            elif field == "gap":
                run["best_nashconv"] = "0"
            elif field == "identity":
                run["best_snapshot"]["strategy_hash"] ^= 1
            else:
                run["best_snapshot"]["policy_version"] = 0
            with self.assertRaises(ValueError):
                replay.verify_run(self.game, run)

    def test_reject_inconsistent_checkpoint_and_target_metadata(self):
        original = self.report["spots"][0]["runs"][0]
        for field in ("duplicate", "negative", "time", "updates", "target", "censor", "end"):
            run = copy.deepcopy(original)
            if field == "duplicate":
                run["checkpoints"][1]["iteration"] = run["checkpoints"][0]["iteration"]
            elif field == "negative":
                run["checkpoints"][0]["nashconv"] = "-1"
            elif field == "time":
                run["checkpoints"][0]["seconds"] = float("nan")
            elif field == "updates":
                run["checkpoints"][1]["updates"] = -1
            elif field == "target":
                run["targets"]["0.05"]["first_checkpoint"] = None
            elif field == "censor":
                run["targets"]["0.01"]["censored"] = False
            else:
                run["iterations"] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay.verify_run(self.game, run)

    def test_reject_invalid_totals_targets_and_round_limit(self):
        original = self.report["spots"][0]["runs"][0]
        for field in ("updates", "total_seconds", "termination", "target"):
            run = copy.deepcopy(original)
            if field == "updates":
                run["updates"] = 0
            elif field == "total_seconds":
                run["total_seconds"] = 0
            elif field == "termination":
                run["termination"] = "invented"
            else:
                run["targets"][next(iter(run["targets"]))] = None
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay.verify_run(self.game, run)
        report = copy.deepcopy(self.report)
        report["parameters"]["rounds"] = 1
        with self.assertRaises(ValueError):
            replay.verify(report, self.spots)

    def test_reject_changed_source_and_missing_runs(self):
        with self.assertRaises(ValueError):
            replay.verify(self.report, self.spots + b" ")
        report = copy.deepcopy(self.report)
        report["spots"][0]["runs"].pop()
        with self.assertRaises(ValueError):
            replay.verify(report, self.spots)


if __name__ == "__main__":
    unittest.main()
