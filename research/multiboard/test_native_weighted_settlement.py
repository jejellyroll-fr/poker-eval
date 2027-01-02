"""Compare native weighted settlement with independent integer pot allocation."""
from research.cd_cfr.native_library import load_library

import ctypes as C
from itertools import product
import os
import random
import unittest

from research.multiboard.settlement import settle_hilo_pots, settle_pots


class Input(C.Structure):
    _fields_ = [(name, C.c_int) for name in ('players', 'boards', 'button', 'hilo')] + [
        ('folded', C.c_uint32), ('contributions', C.c_int64 * 8),
        ('high', (C.c_uint64 * 8) * 4), ('low', (C.c_uint64 * 8) * 4),
        ('low_qualified', C.c_uint32 * 4)]


class Result(C.Structure):
    _fields_ = [('awards', C.c_int64 * 8), ('refunds', C.c_int64 * 8), ('pots', C.c_int)]


class Weights(C.Structure):
    _fields_ = [('board', C.c_uint64 * 4)]


def reference(data, weights):
    """Derive contribution layers and winners using Python integers and lists."""
    n, boards = data.players, data.boards
    contributions = list(data.contributions)[:n]
    refunds = [0] * n
    pots = []
    previous = 0
    for level in sorted(set(contributions) - {0}):
        contributors = [p for p in range(n) if contributions[p] >= level]
        amount = (level - previous) * len(contributors)
        previous = level
        if len(contributors) == 1:
            player = contributors[0]
            if data.folded & (1 << player):
                raise ValueError('folded uncalled contribution')
            refunds[player] += amount
            continue
        eligible = tuple(p for p in contributors if not data.folded & (1 << p))
        if not eligible:
            raise ValueError('no eligible player')
        if pots and pots[-1][1] == eligible:
            pots[-1] = (pots[-1][0] + amount, eligible)
        else:
            pots.append((amount, eligible))
    rows = []
    for (amount, eligible), weight in zip(pots, weights):
        high, low = [], []
        for b in range(boards):
            best = max(data.high[b][p] for p in eligible)
            high.append([p for p in eligible if data.high[b][p] == best])
            qualified = [p for p in eligible if data.hilo and data.low_qualified[b] & (1 << p)]
            best_low = min((data.low[b][p] for p in qualified), default=None)
            low.append([p for p in qualified if data.low[b][p] == best_low])
        rows.append(dict(amount=amount, eligible=list(eligible), winners=high, board_weights=weight))
        if data.hilo:
            rows[-1]['low_winners'] = low
    if len(weights) != len(pots):
        raise ValueError('incorrect pot count')
    settle = settle_hilo_pots if data.hilo else settle_pots
    awards = settle(n, data.button, boards, rows) if rows else [0] * n
    return [a + r for a, r in zip(awards, refunds)], refunds, len(pots)


@unittest.skipUnless(os.environ.get('PE_MULTIBOARD_SOLVER_LIB'), 'native shared library required')
class NativeWeightedSettlementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = load_library(os.environ['PE_MULTIBOARD_SOLVER_LIB'])
        cls.settle = cls.library.pe_mb_settle_weighted
        cls.settle.argtypes = [C.POINTER(Input), C.POINTER(Weights), C.c_size_t, C.POINTER(Result)]
        cls.settle.restype = C.c_int

    def check_case(self, data, weight_rows):
        weights = (Weights * max(1, len(weight_rows)))()
        for row, values in zip(weights, weight_rows):
            row.board[:len(values)] = values
        result = Result()
        C.memset(C.byref(result), 0xA5, C.sizeof(result))
        untouched = bytes(result)
        try:
            expected = reference(data, weight_rows)
        except ValueError:
            self.assertNotEqual(self.settle(C.byref(data), weights, len(weight_rows), C.byref(result)), 0)
            self.assertEqual(bytes(result), untouched)
            return
        self.assertEqual(self.settle(C.byref(data), weights, len(weight_rows), C.byref(result)), 0)
        awards, refunds, pots = expected
        self.assertEqual(list(result.awards)[:data.players], awards)
        self.assertEqual(list(result.refunds)[:data.players], refunds)
        self.assertEqual(result.pots, pots)
        self.assertEqual(sum(awards), sum(data.contributions))

    def test_seeded_weighted_side_pots(self):
        # Deterministic test fixtures, not a security-sensitive use.
        rng = random.Random(532)  # nosec B311
        for n in range(2, 9):
            for case in range(100):
                boards = rng.randrange(2, 5)
                data = Input(players=n, boards=boards, button=rng.randrange(n), hilo=case % 2)
                data.folded = rng.randrange((1 << n) - 1)
                scale = 10**14 if case % 7 == 0 else 1
                for p in range(n):
                    data.contributions[p] = rng.randrange(0, 9) * scale
                    for b in range(boards):
                        data.high[b][p] = rng.randrange(4)
                        data.low[b][p] = rng.randrange(4)
                        if data.hilo and rng.randrange(2):
                            data.low_qualified[b] |= 1 << p
                # Count merged pots independently of ranks and allocations.
                eligibility = []
                for level in sorted(set(data.contributions[:n]) - {0}):
                    contributors = [p for p in range(n) if data.contributions[p] >= level]
                    if len(contributors) < 2:
                        continue
                    eligible = tuple(p for p in contributors if not data.folded & (1 << p))
                    if not eligibility or eligibility[-1] != eligible:
                        eligibility.append(eligible)
                rows = []
                for _ in eligibility:
                    weights = [rng.choice((0, 1, 3, 10**15, 10**15 - 1)) for _ in range(boards)]
                    if not any(weights):
                        weights[0] = 1
                    rows.append(weights)
                with self.subTest(players=n, case=case):
                    self.check_case(data, rows)

    def test_small_exhaustive_contributions_and_folds(self):
        for contributions in product(range(4), repeat=3):
            for folded in range(7):
                data = Input(players=3, boards=2, button=1, folded=folded)
                data.contributions[:3] = contributions
                data.high[0][:3] = [2, 2, 1]
                data.high[1][:3] = [1, 2, 2]
                eligibility = []
                for level in sorted(set(contributions) - {0}):
                    contributors = [p for p in range(3) if contributions[p] >= level]
                    if len(contributors) < 2:
                        continue
                    eligible = tuple(p for p in contributors if not folded & (1 << p))
                    if not eligibility or eligibility[-1] != eligible:
                        eligibility.append(eligible)
                with self.subTest(contributions=contributions, folded=folded):
                    self.check_case(data, [[3, 1] if i % 2 == 0 else [0, 1]
                                           for i in range(len(eligibility))])

    def test_invalid_weights_and_count_leave_result_unchanged(self):
        data = Input(players=2, boards=2, button=0)
        data.contributions[:2] = [5, 5]
        for rows in ([], [[0, 0]], [[10**15 + 1, 1]], [[1, 1, 1]], [[1, 1], [1, 1]]):
            with self.subTest(rows=rows):
                self.check_case(data, rows)


if __name__ == '__main__':
    unittest.main()
