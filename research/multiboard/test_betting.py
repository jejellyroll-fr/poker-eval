import json
from pathlib import Path
import subprocess
import sys
import unittest

from betting import actions, start_betting, step
from settlement import ModelError


class BettingTests(unittest.TestCase):
    def test_short_call_fold_and_uncalled_refund(self):
        state = start_betting([100, 40, 20], 0, 10, "nl")
        self.assertEqual(state.pending, (1, 2, 0))
        state = step(state, "all-in")
        self.assertEqual(actions(state), ("fold", "call"))
        state = step(state, "call")
        state = step(state, "fold")
        self.assertEqual(state.status, "runout")
        self.assertEqual(state.contributions, (10, 20, 20))
        self.assertEqual(state.remaining, (90, 20, 0))
        self.assertEqual(state.target, 10)
        self.assertEqual(state.folded, (0,))
        self.assertEqual(sum(state.contributions) + sum(state.remaining), 160)
        self.assertEqual(actions(state), ())
        with self.assertRaises(ModelError):
            step(state, "call")

    def test_check_through_all_streets(self):
        state = start_betting([100, 100, 100], 1, 10, "pl")
        for street in range(3):
            self.assertEqual(state.street, street)
            self.assertEqual(state.pending, (2, 0, 1))
            for _ in range(3):
                state = step(state, "check")
        self.assertEqual(state.status, "showdown")
        self.assertEqual(state.contributions, (10, 10, 10))

    def test_uncontested_and_limits(self):
        state = start_betting([100, 100], 0, 10, "nl")
        state = step(step(state, "all-in"), "fold")
        self.assertEqual(state.status, "uncontested")
        self.assertEqual(state.contributions, (10, 10))
        self.assertEqual(state.remaining, (90, 90))
        self.assertEqual(actions(start_betting([100, 100], 0, 10, "pl")), ("check",))
        self.assertEqual(actions(start_betting([30, 30], 0, 10, "pl")), ("check", "all-in"))
        self.assertEqual(actions(start_betting([20, 20], 0, 10, "fl", 10)), ("check", "all-in"))
        self.assertEqual(actions(start_betting([30, 30], 0, 10, "fl", 10)), ("check",))
        with self.assertRaises(ModelError):
            start_betting([20, 20], 0, 10, "fl")

    def test_all_in_ante_and_illegal_action(self):
        state = start_betting([5, 10, 20], 0, 10, "nl")
        self.assertEqual(state.status, "runout")
        self.assertEqual(state.contributions, (5, 10, 10))
        with self.assertRaises(ModelError):
            step(start_betting([100, 100], 0, 10, "pl"), "all-in")

    def test_cli_fixture(self):
        here = Path(__file__).parent
        output = subprocess.check_output([sys.executable, str(here / "betting.py"),
                                          str(here / "bomb-betting-v1.json")], text=True)
        result = json.loads(output)
        self.assertEqual(result["schema"], "pe-bomb-betting-result/v1")
        self.assertEqual(result["state"]["contributions"], [10, 20, 20])
        self.assertEqual(result["state"]["status"], "runout")


if __name__ == "__main__":
    unittest.main()
