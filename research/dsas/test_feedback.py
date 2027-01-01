"""Joint counterfactual feedback checked by exhaustive legal triples."""
import random
import unittest
from fractions import Fraction as F
from .operator import Hand
from .feedback import exhaustive, feedback, regret_step, tree


def fixture(seed):
    # nosemgrep
    rng = random.Random(seed)  # nosec B311
    ranges = []
    for p in range(3):
        masks = set()
        while len(masks) < 4:
            masks.add(sum(1 << x for x in rng.sample(range(14), 3)))
        ranges.append([Hand(m, F(rng.randrange(1, 8), 11), rng.randrange(3))
                       for m in sorted(masks)])
    nodes, _ = tree()
    policy = {}
    for history, p in nodes.items():
        for h in ranges[p]:
            x = F(rng.randrange(5), 4)
            policy[p, h.mask, history] = (x, 1-x)
    return ranges, policy


class FeedbackTests(unittest.TestCase):
    def test_synchronous_updates_against_exhaustive(self):
        ranges, initial = fixture(5)
        regrets = {key: (F(0), F(0)) for key in initial}
        reference = dict(regrets)
        for _ in range(6):
            policy, values, updated = regret_step(ranges, regrets)
            expected_policy = {}
            for key, row in reference.items():
                positive = [max(0, x) for x in row]
                total = sum(positive)
                expected_policy[key] = tuple(F(x, total) for x in positive) if total else (F(1,2), F(1,2))
            self.assertEqual(policy, expected_policy)
            oracle = exhaustive(ranges, expected_policy)
            self.assertEqual(values, oracle)
            reference = {key: tuple(a+b for a,b in zip(reference[key], oracle[key]["regret"]))
                         for key in reference}
            self.assertEqual(updated, reference)
            regrets = updated

    def test_exact_against_triples(self):
        for seed in range(8):
            ranges, policy = fixture(seed)
            actual = feedback(ranges, policy)
            self.assertEqual(actual, exhaustive(ranges, policy))
            for key, row in actual.items():
                self.assertEqual(sum(p*r for p,r in zip(policy[key], row["regret"])), 0)

    def test_float_extremes_ties_and_seat_rotation(self):
        ranges, policy = fixture(7)
        for shift in range(3):
            rotated = ranges[shift:] + ranges[:shift]
            tied = [[Hand(h.mask, 1e-250, 1) for h in hands] for hands in rotated]
            nodes, _ = tree()
            mix = {(p, h.mask, hist): (.5, .5) for hist, p in nodes.items() for h in tied[p]}
            self.assertEqual(feedback(tied, mix), exhaustive(tied, mix))
        with self.assertRaisesRegex(ValueError, "work limit"):
            feedback(ranges, policy, work_limit=1)
        regrets = {key: (1e308, 1e308) for key in policy}
        p, _, _ = regret_step(ranges, regrets)
        self.assertTrue(all(x == (F(1,2), F(1,2)) for x in p.values()))

    def test_zero_joint_support_and_bad_policy(self):
        ranges, policy = fixture(0)
        policy.pop(next(iter(policy)))
        with self.assertRaises(ValueError):
            feedback(ranges, policy)
        ranges = [[Hand(3, F(1), 0)] for _ in range(3)]
        nodes, _ = tree()
        policy = {(p, 3, hist): (F(1,2), F(1,2)) for hist,p in nodes.items()}
        for fn in (feedback, exhaustive):
            with self.assertRaisesRegex(ValueError, "zero joint"):
                fn(ranges, policy)


if __name__ == "__main__":
    unittest.main()
