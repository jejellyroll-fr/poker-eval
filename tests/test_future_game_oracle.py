"""Independent rational enumeration of the bounded matched-blind policy."""

from fractions import Fraction as F
import json
import math
import subprocess
import sys
import unittest


def reference(stacks, prizes, bounties, blinds, antes, button, mode, cash, weights=None, stop_players=1):
    """Enumerate policy paths and ICM finish orders without native code."""
    n = len(stacks)
    prize_ev, bounty_ev = [F(0)] * n, [F(0)] * n

    def icm(s, seats, rank, mass):
        if not seats or rank >= len(prizes):
            return
        total = sum(s[p] for p in seats)
        for p in seats:
            probability = mass * s[p] / total
            prize_ev[p] += probability * prizes[rank]
            icm(s, [q for q in seats if q != p], rank + 1, probability)

    def visit(s, heads, btn, hand, mass):
        active = [p for p in range(n) if s[p] > 0]
        if hand == len(blinds) or len(active) <= stop_players:
            icm(s, active, 0, mass)
            return
        clockwise = sorted(active, key=lambda p: (p - btn) % n)
        raw = {p: s[p] for p in active} if weights is None else dict(zip(clockwise, weights))
        denominator = sum(raw.values())
        stake = min(blinds[hand] + antes[hand], *(s[p] for p in active))
        for winner in active:
            branch = mass * raw[winner] / denominator
            new = [s[p] - stake if p in active else s[p] for p in range(n)]
            new[winner] += len(active) * stake
            out = [p for p in active if new[p] == 0]
            next_heads = heads.copy()
            if out:
                # All simultaneous eliminations share the occupied places.
                award = sum(prizes[len(active) - len(out):len(active)]) / F(len(out))
                for p in out:
                    prize_ev[p] += branch * award
                    if mode != 'none':
                        fraction = F(1) if mode == 'fixed' else cash
                        bounty_ev[winner] += branch * heads[p] * fraction
                        next_heads[winner] += heads[p] * (1 - fraction)
                        next_heads[p] = F(0)
            next_btn = min((p for p in range(n) if new[p] > 0),
                           key=lambda p: (p - btn - 1) % n)
            visit(new, next_heads, next_btn, hand + 1, branch)

    visit(list(map(F, stacks)), list(map(F, bounties)), button, 0, F(1))
    return prize_ev, bounty_ev


class FutureOracleTests(unittest.TestCase):
    binary = None

    def test_satellite_qualification(self):
        cases = (([10, 20, 30], 2, [10, 20]), ([10, 10, 10], 2, [10, 10]),
                 ([30, 20, 10], 1, [5, 10]), ([10, 20, 30], 3, [10, 20]))
        for stacks, seats, blinds in cases:
            args = [self.binary, '--stacks', ','.join(map(str, stacks)), '--weights', '1,1,1',
                    '--qualification-seats', str(seats), '--hands', '2',
                    '--big-blinds', ','.join(map(str, blinds)), '--small-blinds', '1,1']
            expected, _ = reference(stacks, [1] * seats, [0] * 3, blinds, [0, 0],
                                    0, 'none', F(0), weights=[1, 1, 1], stop_players=seats)
            report = json.loads(subprocess.check_output(args, text=True))
            self.assertEqual(report['utility'], 'qualification-probability')
            self.assertEqual(report['qualification_seats'], seats)
            for row, value in zip(report['players'], expected):
                self.assertAlmostEqual(row['total_ev'], float(value), places=11)
        for samples in ('0', '2'):
            report = json.loads(subprocess.check_output(
                [self.binary, '--stacks', '10000000000000000,1,1', '--policy', 'stack',
                 '--qualification-seats', '3', '--hands', '0', '--samples', samples], text=True))
            self.assertEqual([p['total_ev'] for p in report['players']], [1, 1, 1])
        invalid = subprocess.run([self.binary, '--qualification-seats', '2', '--payouts', '1,1'],
                                 capture_output=True, check=False)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertFalse(invalid.stdout)
        for fraction in ('0.5', '-0.5', 'nan'):
            invalid = subprocess.run([self.binary, '--qualification-seats', '2',
                                      '--cash-fraction', fraction], capture_output=True, check=False)
            self.assertNotEqual(invalid.returncode, 0)
            self.assertFalse(invalid.stdout)
        subprocess.run([self.binary, '--qualification-seats', '2', '--cash-fraction', '0'],
                       capture_output=True, check=True)

    def test_finite_pool_covariance_cli(self):
        args = [self.binary, '--stacks', '10,10,10', '--payouts', '60,30,10',
                '--weights', '1,1,1', '--hands', '1', '--big-blinds', '10',
                '--small-blinds', '5', '--pool-tickets', '0,20,40']
        exact = json.loads(subprocess.check_output(args, text=True))
        self.assertEqual(exact['reward_model'], 'finite-pool')
        for p in range(3):
            for q in range(3):
                path = 12800 / 9 if p == q else -6400 / 9
                reward = 800 / 9 if p == q else 0
                self.assertAlmostEqual(exact['path_covariance'][p][q], path)
                self.assertAlmostEqual(exact['reward_covariance'][p][q], reward)
                self.assertAlmostEqual(exact['total_covariance'][p][q], path + reward)
            self.assertAlmostEqual(exact['players'][p]['total_variance'], exact['total_covariance'][p][p])
        for extra in (['--joint-rewards', '0,40', '--joint-probabilities', '0.5,0.5'],
                      ['--mode', 'fixed', '--bounties', '1,1,1']):
            self.assertNotEqual(subprocess.run(args + extra, capture_output=True).returncode, 0)
        sampled_args = args + ['--samples', '10000', '--seed', '123', '--max-nodes', '20000']
        sampled = json.loads(subprocess.check_output(sampled_args, text=True))
        self.assertEqual(sampled, json.loads(subprocess.check_output(sampled_args, text=True)))
        for p in range(3):
            self.assertLess(abs(sampled['path_covariance'][p][p] - exact['path_covariance'][p][p]), 50)

    def test_joint_mystery_cli(self):
        args = [self.binary, '--stacks', '10,10,10', '--payouts', '60,30,10',
                '--weights', '1,1,1', '--hands', '1', '--big-blinds', '10', '--small-blinds', '5',
                '--joint-rewards', '0,40', '--joint-probabilities', '0.5,0.5']
        exact = json.loads(subprocess.check_output(args, text=True))
        self.assertEqual(exact['reward_model'], 'joint-event-total')
        for player in exact['players']:
            self.assertAlmostEqual(player['prize_ev'], 100 / 3)
            self.assertAlmostEqual(player['bounty_ev'], 20 / 3)
            self.assertAlmostEqual(player['path_variance'], 800)
            self.assertAlmostEqual(player['reward_variance'], 400 / 3)
            self.assertAlmostEqual(player['total_variance'], 800 + 400 / 3)
        for invalid in (args[:-2], args[:-1] + ['0.1,0.1'], args[:-1] + ['nan,1']):
            self.assertNotEqual(subprocess.run(invalid, capture_output=True).returncode, 0)
        sampled_args = args + ['--samples', '10000', '--seed', '123', '--max-nodes', '20000']
        sampled = json.loads(subprocess.check_output(sampled_args, text=True))
        self.assertEqual(sampled, json.loads(subprocess.check_output(sampled_args, text=True)))
        for player in sampled['players']:
            self.assertLess(abs(player['total_ev'] - 40), 5 * player['total_standard_error'])

    def test_multiway_paths(self):
        stacks, prizes, heads = [12, 18, 30], [60, 30, 10], [10, 20, 40]
        blinds, antes = [6, 12, 16], [0, 1, 2]
        for mode, weights in [('none', None), ('fixed', [3, 2, 1]), ('progressive', None)]:
            for horizon in range(4):
                with self.subTest(mode=mode, horizon=horizon):
                    bounty = heads if mode != 'none' else [0, 0, 0]
                    expected = reference(stacks, prizes, bounty, blinds[:horizon],
                                         antes[:horizon], 1, mode, F(1, 2), weights)
                    csv = lambda values: ','.join(map(str, values))
                    args = [self.binary, '--stacks', csv(stacks), '--payouts', csv(prizes),
                            '--bounties', csv(bounty), '--button', '1', '--hands', str(horizon),
                            '--mode', mode]
                    if horizon:
                        args += ['--small-blinds', csv([3] * horizon), '--big-blinds', csv(blinds[:horizon]),
                                 '--antes', csv(antes[:horizon])]
                    if mode == 'progressive':
                        args += ['--cash-fraction', '0.5']
                    if weights is None:
                        args += ['--policy', 'stack']
                    else:
                        args += ['--weights', csv(weights)]
                    exact = json.loads(subprocess.check_output(args, text=True))['players']
                    sampled = json.loads(subprocess.check_output(
                        args + ['--samples', '50000', '--seed', '123', '--max-nodes', '250000'],
                        text=True))['players']
                    self.assertAlmostEqual(sum(expected[0]), sum(prizes))
                    for p in range(len(stacks)):
                        self.assertAlmostEqual(exact[p]['prize_ev'], float(expected[0][p]), places=9)
                        self.assertAlmostEqual(exact[p]['bounty_ev'], float(expected[1][p]), places=9)
                        target = float(expected[0][p] + expected[1][p])
                        self.assertLessEqual(abs(sampled[p]['total_ev'] - target),
                                             5 * sampled[p]['standard_error'] + 1e-9)
                        self.assertTrue(math.isfinite(sampled[p]['standard_error']))


if __name__ == '__main__':
    FutureOracleTests.binary = sys.argv.pop(1)
    unittest.main()
