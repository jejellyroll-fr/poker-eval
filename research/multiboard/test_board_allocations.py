import json
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
import unittest
from unittest.mock import patch

import settlement
from settlement import ModelError, allocate_boards, settle_hilo_pots, settle_pots
from showdown import showdown
from hand_replay import replay


class BoardAllocationTests(unittest.TestCase):
    def test_exact_remainders_and_zero_weights(self):
        self.assertEqual(allocate_boards(11, [3, 1]), [8, 3])
        self.assertEqual(allocate_boards(11, [1, 2, 3]), [2, 4, 5])
        self.assertEqual(allocate_boards(5, [0, 1, 1]), [0, 3, 2])
        for amount in range(50):
            for count in range(2, 5):
                q, r = divmod(amount, count)
                self.assertEqual(allocate_boards(amount, [1] * count),
                                 [q + (i < r) for i in range(count)])

    def test_independent_side_pot_weights(self):
        pots = [{"amount": 11, "eligible": [0, 1, 2], "winners": [[0, 1], [2]],
                 "board_weights": [3, 1]},
                {"amount": 5, "eligible": [0, 2], "winners": [[0], [2]],
                 "board_weights": [1, 3]}]
        self.assertEqual(settle_pots(3, 0, 2, pots), [5, 4, 7])
        hilo = [{"amount": 22, "eligible": [0, 1], "winners": [[0], [1]],
                 "low_winners": [[0, 1], []], "board_weights": [3, 1]}]
        self.assertEqual(settle_hilo_pots(2, 0, 2, hilo), [13, 9])

    def test_invalid_weights_are_rejected(self):
        for weights in ([0, 0], [1], [1, -1], [True, 1], [1, 1, 1], None):
            pot = {"amount": 5, "eligible": [0, 1], "winners": [[0], [1]],
                   "board_weights": weights}
            with self.subTest(weights=weights), self.assertRaises(ModelError):
                settle_pots(2, 0, 2, [pot])
        with self.assertRaises(ModelError):
            allocate_boards(-1, [1, 1])

    def test_showdown_and_cli_fixture(self):
        deck = [r + s for r in "23456789TJQKA" for s in "cdhs"]
        private = [["As", "Ad"], ["Ks", "Kd"], ["Qs", "Qd"]]
        boards = [["2c", "3d", "4h", "8s", "9c"], ["Kc", "Kh", "4s", "8c", "9d"]]
        result = showdown(deck, private, [], boards, [10, 20, 30], [], 0, "nlhe", [3, 1])
        self.assertEqual(result["awards"], [23, 27, 10])
        self.assertEqual(result["refunds"], [0, 0, 10])
        here = Path(__file__).parent
        output = StringIO()
        with patch("sys.argv", ["settlement", str(here / "weighted-boards-v1.json")]), redirect_stdout(output):
            self.assertEqual(settlement.main(), 0)
        self.assertEqual(json.loads(output.getvalue())["awards"], [8, 3])

    def test_replay_passes_weights_to_settlement(self):
        source = json.loads(Path(__file__).with_name("three-street-replay-v1.json").read_text())
        del source["schema"]
        result = replay(**source, board_weights=[0, 1])
        self.assertEqual(result["settlement"]["pots"][0]["board_weights"], [0, 1])
        self.assertEqual(sum(result["final_stacks"]), sum(source["stacks"]))
        with self.assertRaises(ModelError):
            replay(**source, board_weights=[0, 0])


if __name__ == "__main__":
    unittest.main()
