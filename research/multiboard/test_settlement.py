import itertools
import unittest

from settlement import ModelError, joint_boards, settle_pots


class SharedDeckTests(unittest.TestCase):
    def test_ordered_deals_exclude_all_private_dead_and_public_cards(self):
        deck = ["2c", "3c", "4c", "5c", "6c", "7c", "8c", "9c", "Tc"]
        actual = set(joint_boards(deck, [["2c", "3c"], ["4c", "5c"]], ["6c"],
                                  [["7c"], []], [1, 1]))
        expected = {(('7c', a), (b,)) for a, b in itertools.product(("8c", "9c", "Tc"), repeat=2)
                    if a != b}
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual), 6)

    def test_multiple_slots_keep_reveal_order(self):
        deck = ["2c", "3c", "4c", "5c"]
        actual = list(joint_boards(deck, [], [], [[], []], [2, 1]))
        self.assertEqual(len(actual), 24)
        self.assertIn((("2c", "3c"), ("4c",)), actual)
        self.assertIn((("3c", "2c"), ("4c",)), actual)
        self.assertTrue(all(len(set(a + b)) == 3 for a, b in actual))

    def test_scheduled_joint_deals_preserve_reveal_order_and_outcomes(self):
        deck = ["2c", "3c", "4c", "5c", "6c"]
        boards, counts = [["2c"], []], [2, 1]
        grouped = list(joint_boards(deck, [], [], boards, counts))
        scheduled = list(joint_boards(deck, [], [], boards, counts, schedule=[1, 0, 0]))
        self.assertEqual(scheduled[0], (("2c", "4c", "5c"), ("3c",)))
        self.assertEqual(set(grouped), set(scheduled))
        self.assertNotEqual(grouped, scheduled)
        for schedule in ([0, 1], [0, 0, 0], [0, 1, 2], [True, 0, 0], "100"):
            with self.subTest(schedule=schedule), self.assertRaises(ModelError):
                list(joint_boards(deck, [], [], boards, counts, schedule=schedule))
        self.assertEqual(list(joint_boards(deck, [], [], [[], []], [0, 0], schedule=[])),
                         [((), ())])

    def test_duplicate_cards_and_budget_rejected(self):
        with self.assertRaises(ModelError):
            list(joint_boards(["2c", "3c"], [["2c"]], [], [["2c"], []], [0, 0]))
        with self.assertRaises(ModelError):
            list(joint_boards(["2c", "3c", "4c"], [], [], [[], []], [1, 1], max_deals=5))
        with self.assertRaises(ModelError):
            list(joint_boards(["2c"], [], [], [[], []], [1, 1]))

    def test_side_pots_ties_and_odd_chips(self):
        pots = [{"amount": 11, "eligible": [0, 1, 2], "winners": [[0, 1], [2]]},
                {"amount": 5, "eligible": [0, 2], "winners": [[0], [2]]}]
        awards = settle_pots(3, 0, 2, pots)
        # Main board 0: 6 split 3/3; board 1: 5 to seat 2.
        # Side board 0: 3 to seat 0; board 1: 2 to seat 2.
        self.assertEqual(awards, [6, 3, 7])
        self.assertEqual(sum(awards), 16)
        self.assertEqual(settle_pots(3, 0, 2, [
            {"amount": 5, "eligible": [0, 1], "winners": [[0, 1], [0]]}]), [3, 2, 0])

    def test_ineligible_winner_and_missing_board_rejected(self):
        for winners in ([[0], [2]], [[0]], [[], [0]]):
            with self.assertRaises(ModelError):
                settle_pots(3, 0, 2, [{"amount": 5, "eligible": [0, 1], "winners": winners}])


if __name__ == "__main__":
    unittest.main()
