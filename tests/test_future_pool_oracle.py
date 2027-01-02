"""Independent physical-ticket and rational path oracle for future mystery pools."""
from research.cd_cfr.native_library import load_library

import ctypes as C
from fractions import Fraction as F
from itertools import permutations
import math
import os
import unittest


class Config(C.Structure):
    _fields_ = [(name, C.c_int) for name in ('players', 'payouts', 'hands', 'button')] + [
        (name, C.c_double * count) for name, count in (
            ('stacks', 6), ('prize', 6), ('bounty', 6))] + [
        ('bounty_mode', C.c_int), ('cash_fraction', C.c_double),
        ('small_blind', C.c_double * 8), ('big_blind', C.c_double * 8),
        ('ante', C.c_double * 8), ('winner_weight', C.c_double * 6)]


class Result(C.Structure):
    _fields_ = [(name, C.c_double * 6) for name in (
        'prize_ev', 'bounty_ev', 'total_ev', 'standard_error')] + [
        (name, C.c_uint64) for name in ('nodes', 'samples', 'seed')]


class Moments(C.Structure):
    _fields_ = [('result', Result)] + [(name, C.c_double * 6) for name in (
        'path_variance', 'reward_variance', 'total_variance', 'total_standard_error')]


def oracle(stacks, prizes, blinds, antes, button, weights, tickets):
    """Enumerate winner paths and physical ticket permutations independently."""
    n = len(stacks)
    prize_ev, cash_ev, conditional_second, reward_var = ([F(0)] * n for _ in range(4))

    def icm(s, seats, rank, mass, values):
        if not seats or rank == len(prizes):
            return
        total = sum(s[p] for p in seats)
        for p in seats:
            chance = mass * s[p] / total
            values[p] += chance * prizes[rank]
            icm(s, [q for q in seats if q != p], rank + 1, chance, values)

    def visit(s, btn, hand, mass, paid, draws):
        active = [p for p in range(n) if s[p] > 0]
        if hand == len(blinds) or len(active) == 1:
            prize = paid.copy()
            icm(s, active, 0, F(1), prize)
            # Ticket indices distinguish equal-valued physical tickets.
            sums, squares, count = [F(0)] * n, [F(0)] * n, 0
            for indices in permutations(range(len(tickets)), len(draws)):
                cash = [F(0)] * n
                for seat, index in zip(draws, indices):
                    cash[seat] += tickets[index]
                count += 1
                for p in range(n):
                    sums[p] += cash[p]
                    squares[p] += cash[p] ** 2
            if not count:
                raise ValueError('insufficient tickets')
            for p in range(n):
                mean = sums[p] / count
                prize_ev[p] += mass * prize[p]
                cash_ev[p] += mass * mean
                conditional_second[p] += mass * (prize[p] + mean) ** 2
                reward_var[p] += mass * (squares[p] / count - mean ** 2)
            return
        clockwise = sorted(active, key=lambda p: (p - btn) % n)
        total = sum(weights[:len(active)])
        stake = min(blinds[hand] + antes[hand], *(s[p] for p in active))
        for winner, weight in zip(clockwise, weights):
            if not weight:
                continue
            next_stacks = [s[p] - stake if p in active else s[p] for p in range(n)]
            next_stacks[winner] += len(active) * stake
            eliminated = [p for p in active if not next_stacks[p]]
            next_paid = paid.copy()
            remaining = len(active) - len(eliminated)
            if eliminated:
                award = sum(prizes[remaining:len(active)]) / F(len(eliminated))
                for p in eliminated:
                    next_paid[p] += award
            next_btn = min((p for p in range(n) if next_stacks[p] > 0),
                           key=lambda p: (p - btn - 1) % n)
            visit(next_stacks, next_btn, hand + 1, mass * weight / total,
                  next_paid, draws + [winner] * len(eliminated))

    visit(list(map(F, stacks)), button, 0, F(1), [F(0)] * n, [])
    path_var = [conditional_second[p] - (prize_ev[p] + cash_ev[p]) ** 2 for p in range(n)]
    return prize_ev, cash_ev, path_var, reward_var


@unittest.skipUnless(os.environ.get('PE_FUTURE_SOLVER_LIB'), 'native shared library required')
class FuturePoolOracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = load_library(os.environ['PE_FUTURE_SOLVER_LIB'])
        cls.evaluate = cls.lib.pe_future_evaluate_mystery_pool_moments
        cls.evaluate.argtypes = [C.POINTER(Config), C.POINTER(C.c_double), C.c_size_t,
                                C.c_uint64, C.c_uint64, C.c_uint64, C.POINTER(Moments)]
        cls.evaluate.restype = C.c_int

    def test_insufficient_pool_rejects_without_publishing(self):
        config = Config(players=3, payouts=3, hands=1, button=0)
        config.stacks[:3] = [10, 10, 10]
        config.prize[:3] = [60, 30, 10]
        config.big_blind[0] = 10
        config.winner_weight[:3] = [1, 1, 1]
        tickets = (C.c_double * 1)(7)
        result = Moments()
        C.memset(C.byref(result), 0xA5, C.sizeof(result))
        original = bytes(result)
        for samples in (0, 100):
            self.assertNotEqual(self.evaluate(C.byref(config), tickets, 1, samples, 123, 1000,
                                              C.byref(result)), 0)
            self.assertEqual(bytes(result), original)

    def test_exact_and_sampled_pool_moments(self):
        cases = [([10, 10, 20], [60, 30, 10], [10, 20], [0, 0], 1, [3, 2, 1], [0, 7]),
                 ([10, 10, 30, 50], [60, 30, 10, 0], [10, 20, 40], [0, 1, 0],
                  3, [1, 3, 2, 4], [0, 3, 11, 26]),
                 ([12, 18, 30], [70, 30, 0], [6, 12, 16], [1, 0, 2],
                  0, [2, 1, 3], [0, 0, 0])]
        for stacks, prizes, blinds, antes, button, weights, tickets in cases:
            for horizon in range(len(blinds) + 1):
                with self.subTest(stacks=stacks, horizon=horizon):
                    n = len(stacks)
                    config = Config(players=n, payouts=n, hands=horizon, button=button)
                    config.stacks[:n], config.prize[:n], config.winner_weight[:n] = stacks, prizes, weights
                    config.big_blind[:horizon], config.ante[:horizon] = blinds[:horizon], antes[:horizon]
                    pool = (C.c_double * len(tickets))(*tickets)
                    exact = Moments()
                    self.assertEqual(self.evaluate(C.byref(config), pool, len(pool), 0, 0, 100000,
                                                   C.byref(exact)), 0)
                    prize, cash, path, reward = oracle(stacks, prizes, blinds[:horizon],
                                                       antes[:horizon], button, weights, tickets)
                    for p in range(n):
                        for actual, expected in ((exact.result.prize_ev[p], prize[p]),
                                (exact.result.bounty_ev[p], cash[p]), (exact.path_variance[p], path[p]),
                                (exact.reward_variance[p], reward[p]),
                                (exact.total_variance[p], path[p] + reward[p])):
                            self.assertTrue(math.isclose(actual, float(expected), rel_tol=1e-10, abs_tol=1e-9),
                                            (p, actual, expected))
                        self.assertEqual(exact.total_standard_error[p], 0)
                    if horizon == len(blinds):
                        sampled = Moments()
                        self.assertEqual(self.evaluate(C.byref(config), pool, len(pool), 20000, 123,
                                                       100000, C.byref(sampled)), 0)
                        for p in range(n):
                            self.assertLessEqual(abs(sampled.result.total_ev[p] - float(prize[p] + cash[p])),
                                                 5 * sampled.total_standard_error[p] + 1e-9)


if __name__ == '__main__':
    unittest.main()
