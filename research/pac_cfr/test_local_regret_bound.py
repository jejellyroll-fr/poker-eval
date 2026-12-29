import random
import unittest
from fractions import Fraction

from local_regret_bound import audit_local_regret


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


if __name__ == "__main__":
    unittest.main()
