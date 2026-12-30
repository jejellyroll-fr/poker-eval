import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.sequence_form.plo_reference import omaha_high_rank
from plo_wide_time_to_quality import (BOARDS, SUITS, RANKS, bind_rank, board_cards,
                                      fixture, mask, matrices, quality, ranks, solve,
                                      isolated_case, write_fixture)


def cards(bits):
    return tuple(RANKS[i % 13] + SUITS[i // 13] for i in range(52) if bits >> i & 1)


class WideQualityTests(unittest.TestCase):
    def test_fixture_archive_is_independent_of_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "first.gz", Path(tmp) / "second.gz"
            write_fixture(a, b"fixture")
            write_fixture(b, b"fixture")
            self.assertEqual(a.read_bytes(), b.read_bytes())

    def test_quality_against_pure_policy_enumeration(self):
        j = np.array([[.10, .20, 0], [.05, 0, .15], [0, .30, .20]])
        m = 5*j*np.array([[1, 0, 0], [-1, 0, 1], [0, -1, 1]])
        p = [np.array(x) for x in ([.2, .7, .4], [.8, .3, .6],
                                   [.1, .9, .4], [.6, .2, .8])]
        x, y, z, w = p
        root, br0, br1 = 0., 0., 0.
        for i in range(3):
            check, bet, fold, call = 0., 0., 0., 0.
            for k in range(3):
                check += y[k]*m[i,k] + (1-y[k])*(z[i]*-5*j[i,k] + (1-z[i])*3*m[i,k])
                bet += w[k]*5*j[i,k] + (1-w[k])*3*m[i,k]
                fold += (1-y[k])*-5*j[i,k]
                call += (1-y[k])*3*m[i,k]
            root += x[i]*check + (1-x[i])*bet
            check_best = sum(y[k]*m[i,k] for k in range(3)) + max(fold, call)
            br0 += max(check_best, bet)
        for k in range(3):
            check = sum(-x[i]*m[i,k] for i in range(3))
            bet = sum(x[i]*(z[i]*5*j[i,k]-(1-z[i])*3*m[i,k]) for i in range(3))
            fold = sum((1-x[i])*-5*j[i,k] for i in range(3))
            call = sum((1-x[i])*-3*m[i,k] for i in range(3))
            br1 += max(check, bet) + max(fold, call)
        actual = quality(j, m, p)
        self.assertAlmostEqual(actual["oop_ev_bb"], root)
        self.assertAlmostEqual(actual["exploitability_bb"], (br0+br1)/2)
        self.assertAlmostEqual(actual["unilateral_gains_bb"][0], br0-root)
        self.assertAlmostEqual(actual["unilateral_gains_bb"][1], br1+root)
        for method in ("cfr+", "dcfr"):
            result = solve(j, m, method, (8, 32, 128))
            self.assertLess(result["checkpoints"][-1]["exploitability_bb"],
                            result["checkpoints"][0]["exploitability_bb"])
            self.assertEqual(result["stopping_reason"], "fixed_horizon")
            self.assertEqual(result["infosets"], 12)
            self.assertEqual(result["storage_bytes"]["joint"], j.nbytes)
            self.assertEqual(result["checkpoints"][-1]["exploitability_mbb_per_game"],
                             1000 * result["checkpoints"][-1]["exploitability_bb"])

    @unittest.skipUnless(os.environ.get("PLO_WIDE_RANK_LIBRARY"), "rank library not provided")
    def test_isolated_case_reports_memory(self):
        library = Path(os.environ["PLO_WIDE_RANK_LIBRARY"]).resolve()
        data = fixture(BOARDS[0], 5, 12)
        result = isolated_case(library, data, 12, "dcfr", (2, 4), 1)
        self.assertGreater(result["peak_rss_bytes"], 0)
        self.assertEqual(result["runs"][0]["iterations"], 4)

    @unittest.skipUnless(os.environ.get("PLO_WIDE_RANK_LIBRARY"), "rank library not provided")
    def test_independent_omaha_ranks_and_pair_values(self):
        lib = bind_rank(Path(os.environ["PLO_WIDE_RANK_LIBRARY"]).resolve())
        for width in (5, 6):
            for board in BOARDS:
                data = fixture(board, width, 12)
                board_mask = mask(board_cards(board))
                native, independent = [], []
                for seat in data["seats"]:
                    native.append(ranks(lib, seat["masks"], board_mask))
                    independent.append([omaha_high_rank(cards(h), board_cards(board))
                                        for h in seat["masks"]])
                j, m, _ = matrices(lib, data, 12)
                for i, a in enumerate(data["seats"][0]["masks"]):
                    for k, b in enumerate(data["seats"][1]["masks"]):
                        expected = (independent[0][i] > independent[1][k]) - (
                            independent[0][i] < independent[1][k])
                        self.assertEqual(int(native[0][i] > native[1][k]) -
                                         int(native[0][i] < native[1][k]), expected)
                        if a & b:
                            self.assertEqual(j[i,k], 0)
                        else:
                            self.assertAlmostEqual(m[i,k], j[i,k]*5*expected)


if __name__ == "__main__":
    unittest.main()
