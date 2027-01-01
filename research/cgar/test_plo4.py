"""Checks for bounded PLO4 abstraction and independent action values."""
import itertools
import json
from pathlib import Path
import unittest

from research.cgar.plo4 import (advantage_distance, initial_mapping, lift, load_game, run, solve, values, witnesses)
from research.cd_cfr.plo_river_campaign import exact_gap, traversal


def value(game, p):
    n = game["hands"]
    half, bet = float(game["half"]), float(game["bet"])
    result = 0.
    for i, j, w, sign in game["pairs"]:
        x, y, z, v = p[i], p[n+j], p[2*n+i], p[3*n+j]
        show, called = sign*half, sign*(half+bet)
        result += w/game["mass"]*((1-x)*((1-y)*show+y*((1-z)*-half+z*called)) +
                                   x*((1-v)*half+v*called))
    return result


class PloCgarTests(unittest.TestCase):
    def test_recorded_advantage_ablation(self):
        report = json.loads(Path(__file__).with_name("advantage_results.json").read_text())
        for case in report["cases"]:
            from research.cgar.plo4 import identity
            expected = identity(load_game(case["board"]))
            for mode in case["modes"].values():
                self.assertEqual(len(mode["samples"]), report["repeats"])
                self.assertTrue(all(s["fixture_sha256"] == expected for s in mode["samples"]))
        self.assertFalse(report["gate_passed"])

    def test_centered_advantages_ignore_hand_specific_offsets(self):
        self.assertEqual(advantage_distance((1, 4), (11, 14)), 0)
        self.assertEqual(advantage_distance((1, 4), (11, 10)), 2)
        self.assertEqual(advantage_distance((11, 10), (1, 4)), 2)

    def test_equal_equity_with_different_compatible_opponents(self):
        # Each hero has one compatible opponent, with the same showdown share.
        game = {"hands": 2, "half": 5, "bet": 10, "mass": 2,
                "pairs": [(0, 0, 1, 1), (1, 1, 1, 1)]}
        mapping = initial_mapping(game, 1)
        p = [.5, .5, 1., 0., .2, .2, .5, .5]
        q = values(game, p)
        self.assertEqual(mapping[0][0], mapping[0][1])
        self.assertNotEqual(q[0][:2], q[1][:2])

    def test_action_values_and_best_responses(self):
        game = load_game("k9_certified", 4)
        n = game["hands"]
        p = [.1 + .8*(i+1)/(4*n+1) for i in range(4*n)]
        q, delta = values(game, p), traversal(game, p)
        for k, (a,b,mass) in enumerate(q):
            self.assertAlmostEqual((b-a)*mass, delta[k], places=9)
        _, _, br0, br1 = witnesses(game, p)
        for seat, br in ((0, br0), (1, br1)):
            keys = list(range(seat*n, (seat+1)*n)) + list(range((seat+2)*n, (seat+3)*n))
            best = -float("inf")
            for bits in itertools.product((0., 1.), repeat=len(keys)):
                candidate = p[:]
                for k, bit in zip(keys, bits):
                    candidate[k] = bit
                best = max(best, (1 if seat == 0 else -1)*value(game, candidate))
            self.assertAlmostEqual((1 if seat == 0 else -1)*value(game, br), best, places=9)

    def test_target_scoped_run(self):
        game = load_game("a7_dry", 4)
        result = run(game, "witness", 10, target=1e9)
        self.assertEqual(len(result["snapshots"]), 1)

    def test_mapping_lift_and_rollback(self):
        game = load_game("a7_dry", 4)
        mapping = initial_mapping(game)
        policy = solve(game, mapping, 30)
        lifted = lift(game, mapping, policy)
        self.assertEqual(len(lifted), 16)
        with self.assertRaises(ValueError):
            lift(game, mapping, {})
        with self.assertRaises(ValueError):
            lift(game, [mapping[0][:-1], mapping[1]], policy)
        for mode in ("fixed", "witness", "advantage", "random", "uniform"):
            a, b = run(game, mode, 30), run(game, mode, 30)
            self.assertEqual([x["mapping"] for x in a["snapshots"]], [x["mapping"] for x in b["snapshots"]])
            best = a["snapshots"][a["best_stage"]]
            self.assertEqual(best["original_nashconv_chips"],
                             min(x["original_nashconv_chips"] for x in a["snapshots"]))
            self.assertAlmostEqual(float(exact_gap(game, best["lifted_policy"])), best["original_nashconv_chips"])
            for x in a["snapshots"]:
                self.assertGreaterEqual(x["original_nashconv_chips"], 0)
                self.assertLessEqual(x["abstract_nashconv_chips"], x["original_nashconv_chips"] + 1e-8)


if __name__ == "__main__":
    unittest.main()
