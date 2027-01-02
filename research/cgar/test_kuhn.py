import unittest
from unittest.mock import patch
from fractions import Fraction
from .kuhn import (KEYS, actions_and_reach, bucket_key, candidates, certificate,
                   identity, lift, mapping_for, retain_best, run, signatures, solve, split, validate)
from research.cd_cfr.kuhn_campaign import global_gap

class CgarTest(unittest.TestCase):
    def setUp(self):
        self.mapping = mapping_for([[[0,1],[2]], [[0,1],[2]]])

    def test_strict_lift_and_recall(self):
        m = self.mapping
        validate(m)
        abstract = {bucket_key(k,m): [0.3,0.7] for k in KEYS}
        self.assertEqual(len(lift(abstract,m)), len(KEYS))
        abstract.pop(next(iter(abstract)))
        with self.assertRaises(ValueError): lift(abstract,m)
        bad = dict(m)
        bad[(0,1,"pb")] = 1
        with self.assertRaises(ValueError): validate(bad)
        bad = dict(m)
        bad.pop(KEYS[0])
        with self.assertRaises(ValueError): validate(bad)
        refined = split(m,0,0)
        self.assertNotEqual(identity(m), identity(refined))
        with self.assertRaises(ValueError): split(refined,0,0)

    def test_original_certificate_matches_independent_reference(self):
        policy = solve(self.mapping,1.,1.,100)
        exact = global_gap({k: Fraction(p[1]) for k,p in policy.items()})
        self.assertAlmostEqual(certificate(policy,1.,1.), float(exact), places=11)
        self.assertGreaterEqual(certificate(policy,1.,1.) + 1e-10,
                                certificate(policy,1.,1.,self.mapping))

    def test_equal_equity_blocker_conflict(self):
        # Both hero hands win at showdown against every legal opponent.
        # Each blocks a different opponent, whose frozen call rate differs.
        hero = ({0,1}, {2,3})
        opp = (({0,4},0.1), ({2,5},0.9))
        q = []
        for h in hero:
            legal = [call for cards,call in opp if not h.intersection(cards)]
            self.assertEqual(len(legal),1)
            q.append([1., (1-legal[0])*1 + legal[0]*2])
        sig = {k: [] for k in KEYS}
        for k in KEYS:
            sig[k] = [(q[k[1]] if k[0] == 0 and k[1] < 2 else [0.,0.],1.)]
        conflict = candidates(self.mapping,sig)[0]
        self.assertEqual(conflict["player"],0)
        self.assertAlmostEqual(conflict["distance"],0.8)

    def test_budget_random_and_tiny_stakes(self):
        with patch("research.cgar.kuhn.signatures", side_effect=AssertionError):
            result = run(1., 1., 5, "random", max_buckets=5)
        self.assertLessEqual(max(s["buckets"] for s in result["snapshots"]), 5)
        policy = solve(self.mapping, 1e-15, 1e-15, 2)
        self.assertGreaterEqual(certificate(policy, 1e-15, 1e-15), 0)
        with self.assertRaises(ValueError):
            solve(self.mapping, 1e308, 1e308, 1)

    def test_invalid_target_rejected_before_solving(self):
        with patch("research.cgar.kuhn.solve", side_effect=AssertionError):
            for target in (-1., float("nan"), float("inf"), True, "0.1"):
                with self.subTest(target=target), self.assertRaisesRegex(ValueError, "target"):
                    run(1., 1., 5, "witness", target=target)

    def test_reproducibility_and_rollback(self):
        a = run(1.,1.,50,"witness")
        b = run(1.,1.,50,"witness")
        self.assertEqual([x["mapping_digest"] for x in a["snapshots"]],
                         [x["mapping_digest"] for x in b["snapshots"]])
        self.assertEqual(a["best_digest"], b["best_digest"])
        snapshots = [{"original_nashconv":0.2,"mapping_digest":"old"},
                     {"original_nashconv":0.4,"mapping_digest":"new"}]
        self.assertEqual(retain_best(snapshots)["mapping_digest"],"old")
        with self.assertRaises(ValueError): retain_best([])

if __name__ == "__main__":
    unittest.main()
