import unittest

from .plo4 import initial_mapping, load_game, lift, propose, solve, witnesses


class WitnessStressTests(unittest.TestCase):
    def test_subset_and_reach_filter(self):
        import random
        game = load_game("k9_certified")
        mapping = initial_mapping(game)
        policy = lift(game, mapping, solve(game, mapping, 3))
        all_profiles = witnesses(game, policy)
        self.assertEqual(witnesses(game, policy, "policy"), all_profiles[:1])
        self.assertEqual(witnesses(game, policy, "uniform"), all_profiles[1:2])
        self.assertEqual(witnesses(game, policy, "best_response"), all_profiles[2:])
        self.assertIsNone(propose(game, mapping, policy, "advantage", random.Random(1),
                                  min_reach=10))
        with self.assertRaises(ValueError):
            propose(game, mapping, policy, "advantage", random.Random(1), min_reach=float("nan"))
        with self.assertRaises(ValueError):
            witnesses(game, policy, "missing")


if __name__ == "__main__":
    unittest.main()
