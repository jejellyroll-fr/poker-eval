import random
import unittest
from fractions import Fraction

from local_regret_bound import audit_local_regret, audit_stored_local_regret


class LocalRegretBoundTests(unittest.TestCase):
    def test_exact_feedback(self):
        result = audit_local_regret([{"true": [1, 0], "estimated": [1, 0], "epsilon": 0}] * 2)
        self.assertEqual(result["policies"], [[Fraction(1, 2)] * 2, [1, 0]])
        self.assertEqual(result["true_regret"], [Fraction(1, 2), Fraction(-3, 2)])
        self.assertTrue(result["combined_bound_holds"])

    def test_adversarial_bounded_feedback(self):
        rng = random.Random(355)  # nosec B311  # nosemgrep
        for actions in (2, 3, 7):
            steps = []
            for _ in range(7):
                true = [Fraction(rng.randrange(-20, 21), 10) for _ in range(actions)]
                errors = [Fraction(rng.randrange(-3, 4), 10) for _ in range(actions)]
                steps.append({"true": true, "estimated": [v + e for v, e in zip(true, errors)],
                              "epsilon": Fraction(3, 10)})
            result = audit_local_regret(steps)
            self.assertTrue(result["potential_bound_holds"])
            self.assertTrue(result["true_vs_estimated_bound_holds"])
            self.assertTrue(result["combined_bound_holds"])

    def test_understated_error_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "exceeds"):
            audit_local_regret([{"true": [0, 1], "estimated": [0, 0], "epsilon": "0.9"}])

    def test_storage_rounding_and_feedback(self):
        rng = random.Random(9355)  # nosec B311  # nosemgrep
        for count in (1, 2, 5):
            stored = [Fraction(0)] * count
            steps = []
            for _ in range(12):
                true = [Fraction(rng.randrange(-20, 21), 10) for _ in stored]
                estimated = [v + Fraction(rng.randrange(-2, 3), 10) for v in true]
                positive = [max(0, r) for r in stored]
                total = sum(positive)
                policy = ([r / total for r in positive] if total else
                          [Fraction(1, count)] * count)
                value = sum(p * v for p, v in zip(policy, estimated))
                stored = [Fraction(round((r + v - value) * 4), 4)
                          for r, v in zip(stored, estimated)]
                steps.append({"true": true, "estimated": estimated, "epsilon": "0.2",
                              "stored": stored, "storage_l2_bound": Fraction(count, 8)})
            self.assertTrue(audit_stored_local_regret(steps)["combined_bound_holds"])

    def test_storage_error_is_checked_in_l2(self):
        step = {"true": [0, 0], "estimated": [0, 0], "epsilon": 0,
                "stored": [3, 4], "storage_l2_bound": 5}
        self.assertTrue(audit_stored_local_regret([step])["combined_bound_holds"])
        with self.assertRaisesRegex(ValueError, "storage exceeds"):
            audit_stored_local_regret([{**step, "storage_l2_bound": 4}])
        with self.assertRaisesRegex(ValueError, "invalid action"):
            audit_stored_local_regret([{**step, "storage_l2_bound": -5}])

    def test_storage_changes_next_policy(self):
        steps = [
            {"true": [0, 0], "estimated": [0, 0], "epsilon": 0,
             "stored": [0, 2], "storage_l2_bound": 2},
            {"true": [1, 0], "estimated": [1, 0], "epsilon": 0,
             "stored": [1, 2], "storage_l2_bound": 0},
        ]
        result = audit_stored_local_regret(steps)
        self.assertEqual(result["policies"], [[Fraction(1, 2)] * 2, [0, 1]])
        self.assertEqual(result["true_regret"], [1, 0])
        self.assertTrue(result["combined_bound_holds"])


if __name__ == "__main__":
    unittest.main()
