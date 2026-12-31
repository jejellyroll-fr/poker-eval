import random
import unittest
from fractions import Fraction as F
from dataclasses import replace
from .operator import Hand, SupportLimit, direct, sparse, subsets

def hand(cards, weight, rank):
    return Hand(sum(1 << c for c in cards), weight, rank)

class DisjointMassTest(unittest.TestCase):
    def test_subsets(self):
        self.assertEqual(set(subsets(0b101)), {0, 1, 4, 5})

    def test_collisions_ties_and_zero(self):
        ranges = [[hand([0,1], F(1), 2), hand([2,3], F(2), 3)],
                  [hand([4,5], F(2,7), 2), hand([0,6], F(3,7), 4)],
                  [hand([4,7], F(1,3), 2), hand([8,9], F(2,3), 2)]]
        a, _ = sparse(ranges, pot=F(12), invested=F(4))
        self.assertEqual(a, direct(ranges, pot=F(12), invested=F(4)))
        # The opponents' first hands collide, even though both fit Hero.
        self.assertEqual(a[0][0], F(4,21))
        self.assertEqual(a[0][1], F(4,63))
        impossible = [[hand([0,1], 1, 0)], [hand([2,3], 1, 0)],
                      [hand([2,4], 1, 0)]]
        self.assertEqual(sparse(impossible)[0], [(0, 0, 0)])

    def test_random_exact_seat_permutation_and_conservation(self):
        # nosemgrep
        rng = random.Random(7731)  # nosec B311
        for width in (2, 4, 5, 6):
            for _ in range(10):
                universe = set()
                while len(universe) < 15:
                    universe.add(tuple(sorted(rng.sample(range(20), width))))
                pool = sorted(universe)
                ranges = [[hand(cards, F(rng.randrange(5), 7), rng.randrange(4))
                           for cards in rng.sample(pool, 9)] for _ in range(3)]
                totals = []
                for i in range(3):
                    r = [ranges[i], ranges[(i+1)%3], ranges[(i+2)%3]]
                    actual, _ = sparse(r, pot=F(3), invested=F(1))
                    self.assertEqual(actual, direct(r, pot=F(3), invested=F(1)))
                    totals.append(tuple(sum(h.weight * v[k] for h,v in zip(r[0], actual))
                                        for k in range(3)))
                self.assertEqual(totals[0][0], totals[1][0])
                self.assertEqual(totals[1][0], totals[2][0])
                self.assertEqual(sum(t[1] for t in totals), totals[0][0])
                self.assertEqual(sum(t[2] for t in totals), 0)

    def test_action_reach_and_regret(self):
        ranges = [[hand([0,1], 1, 2), hand([2,3], 1, 1)],
                  [hand([4,5], F(1,3), 1), hand([6,7], F(2,3), 2)],
                  [hand([4,8], F(3,5), 0), hand([9,10], F(2,5), 2)]]
        # An action's probability multiplies the opponent reach before
        # computing joint compatible mass. No product of marginal masses.
        probs = ((F(1,4), F(3,4)), (F(3,4), F(1,4)))
        actions = []
        for per_hand in probs:
            r = [ranges[0], [replace(h, weight=h.weight*p)
                              for h,p in zip(ranges[1], per_hand)], ranges[2]]
            actual, _ = sparse(r, pot=F(9), invested=F(3))
            self.assertEqual(actual, direct(r, pot=F(9), invested=F(3)))
            actions.append(actual)
        for i in range(2):
            u = [a[i][2] for a in actions]
            played = (u[0]+u[1])/2
            self.assertEqual(sum(v-played for v in u), 0)
            self.assertEqual([v-played for v in u], [(u[0]-u[1])/2, (u[1]-u[0])/2])
        self.assertNotEqual(actions[0], actions[1])

    def test_validation_and_cap(self):
        h = hand([0,1], 1, 0)
        with self.assertRaises(ValueError):
            sparse([[h,h], [h], [h]])
        with self.assertRaises(ValueError):
            sparse([[h], [h], [h]], board=1)
        with self.assertRaises(SupportLimit):
            sparse([[h], [hand([2,3], 1, 0)], [hand([4,5], 1, 0)]], cap=2)
        with self.assertRaises(ValueError):
            sparse([[replace(h, weight=float("nan"))], [], []])

    def test_large_exact_values_and_overlapping_float_products(self):
        huge = 10**400
        ranges = [[hand([0,1], 1, huge)], [hand([2,3], huge, 0)],
                  [hand([4,5], 1, 0)]]
        self.assertEqual(sparse(ranges)[0], direct(ranges))
        floats = [[hand([0,1], 1., 2)], [hand([2,3], 1e300, 1)],
                  [hand([2,4], 1e300, 1), hand([5,6], 1e-300, 1)]]
        actual, _ = sparse(floats)
        self.assertGreater(actual[0][0], 0)

    def test_float_cancellation_uses_direct(self):
        ranges = [[hand([0,1], 1., 2)], [hand([2,3], 1., 1)],
                  [hand([2,4], 1., 1), hand([5,6], 1e-20, 1)]]
        stats = {}
        actual, _ = sparse(ranges, diagnostics=stats)
        self.assertEqual(actual, direct(ranges))
        self.assertEqual(stats["direct_fallback_heroes"], 1)

if __name__ == "__main__":
    unittest.main()
