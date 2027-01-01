import unittest

from bomb_pot import bomb_pot_start
from settlement import ModelError


class BombPotTests(unittest.TestCase):
    def test_six_seats_and_short_stack(self):
        state = bomb_pot_start([100, 4, 80, 50, 20, 10], 0, 10)
        self.assertEqual(state["contributions"], [10, 4, 10, 10, 10, 10])
        self.assertEqual(state["remaining"], [90, 0, 70, 40, 10, 0])
        self.assertEqual(state["action_order"], [2, 3, 4, 0])
        self.assertEqual(state["all_in"], [1, 5])
        self.assertEqual(state["pot"] + sum(state["remaining"]), 264)

    def test_no_betting_with_one_live_stack(self):
        self.assertEqual(bomb_pot_start([5, 10, 20], 1, 10)["action_order"], [])
        self.assertEqual(bomb_pot_start([20, 20], 0, 10)["action_order"], [1, 0])
        for stacks, button, ante in [([0, 10], 0, 1), ([10, 10], 2, 1), ([10, 10], 0, 0)]:
            with self.assertRaises(ModelError):
                bomb_pot_start(stacks, button, ante)


if __name__ == "__main__":
    unittest.main()
