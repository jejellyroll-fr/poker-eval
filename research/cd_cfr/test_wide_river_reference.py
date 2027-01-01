import itertools
import json
import unittest
from fractions import Fraction as F

from .plo_river_campaign import SPOTS, exact_gap
from .wide_river_reference import fixture, measure, policy_artifact, solve, verify, verify_report
from research.node_lock_wave1.plo4 import omaha
from research.sequence_form.plo_reference import omaha_high_rank


def value(game, policy):
    n = game["hands"]
    p = list(map(F, policy))
    result = F(0)
    for i, j, weight, sign in game["pairs"]:
        x, y, z, w = p[i], p[n+j], p[2*n+i], p[3*n+j]
        half, bet = game["half"], game["bet"]
        show, called = sign*half, sign*(half+bet)
        check = (1-y)*show + y*((1-z)*-half + z*called)
        raise_value = (1-w)*half + w*called
        result += F(weight, game["mass"])*((1-x)*check + x*raise_value)
    return result


class WideRiverReferenceTests(unittest.TestCase):
    def test_exact_br_against_pure_enumeration(self):
        spot = json.loads(SPOTS.read_text())["spots"][0]
        for holes in (4, 5, 6):
            game = fixture(spot, holes, 2)
            policy = solve(game, 12)
            n = game["hands"]
            p0, p1 = list(range(n)) + list(range(2*n, 3*n)), list(range(n, 2*n)) + list(range(3*n, 4*n))
            def responses(indices):
                for actions in itertools.product((0, 1), repeat=len(indices)):
                    p = policy[:]
                    for i, a in zip(indices, actions):
                        p[i] = a
                    yield value(game, p)
            self.assertEqual(exact_gap(game, policy), max(responses(p0)) - min(responses(p1)))
            artifact = policy_artifact(game, policy)
            self.assertEqual(verify(game, json.loads(json.dumps(artifact))), exact_gap(game, policy))
            artifact["body"]["probabilities"][0] = -1
            with self.assertRaises(ValueError):
                verify(game, artifact)

    def test_report_rejects_empty_duplicate_and_false_target(self):
        spots = json.loads(SPOTS.read_text())["spots"]
        row = measure(spots[0], 5, 2, 2)
        report = {"schema": "wide-river-reference/v1", "cases": [row]}
        expected = {(spots[0]["id"], 5, 2)}
        self.assertEqual(verify_report(report, spots, expected), 1)
        with self.assertRaises(ValueError):
            verify_report(report, spots)
        for rows in ([], [row, row], [dict(row, target_reached=not row["target_reached"])]):
            with self.subTest(rows=len(rows)), self.assertRaises(ValueError):
                verify_report(dict(report, cases=rows), spots, expected)

    def test_plo4_rank_parity_and_invalid_inputs(self):
        spot = json.loads(SPOTS.read_text())["spots"][0]
        game = fixture(spot, 4, 4)
        board = game["identity"]["board"]
        for side in game["identity"]["ranges"]:
            for hand in side:
                self.assertEqual(omaha_high_rank(hand, board), omaha(hand, board))
        with self.assertRaises(ValueError):
            fixture(spot, 7, 4)
        with self.assertRaises(ValueError):
            solve(game, 0)


if __name__ == "__main__":
    unittest.main()
