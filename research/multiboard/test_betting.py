import json
from fractions import Fraction as F
from itertools import product
from pathlib import Path
import contextlib
import io
from unittest.mock import patch
import sys
import unittest

from betting import actions, main, start_betting, step
from hu_oracle import evaluate
from settlement import ModelError


class BettingTests(unittest.TestCase):
    def test_fold_or_allin_responses(self):
        state = start_betting([80, 60, 35], 0, 10, "nl", fold_or_allin=True)
        state = step(state, "all-in")  # Seat 1 jams 50.
        self.assertEqual(actions(state), ("fold", "call"))  # Seat 2 is short.
        state = step(state, "call")
        self.assertEqual(actions(state), ("fold",))  # Seat 0 cannot call 50 with 70.
        with self.assertRaises(ModelError):
            step(state, "call")
        state = step(state, "fold")
        self.assertEqual(state.status, "runout")
        self.assertEqual(state.contributions, (10, 35, 35))  # Uncalled 25 is refunded.
        ordinary = step(step(start_betting([80, 60, 35], 0, 10, "nl"), "all-in"), "call")
        self.assertEqual(actions(ordinary), ("fold", "call"))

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

    def test_aggregate_pot_above_seat_limit(self):
        state = start_betting([10**15, 10**15], 0, 500000000000001, "nl")
        self.assertIn("check", actions(state))
        self.assertEqual(step(state, "check").status, "betting")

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

    def test_aggregate_pot_can_exceed_one_stack_limit(self):
        state = start_betting([10**15, 10**15], 0, 500000000000001, "nl")
        self.assertEqual(actions(state), ("check", "all-in"))
        self.assertEqual(step(state, "check").status, "betting")

    def test_cli_fixture(self):
        here = Path(__file__).parent
        output = io.StringIO()
        with patch.object(sys, "argv", ["betting", str(here / "bomb-betting-v1.json")]), contextlib.redirect_stdout(output):
            main()
        result = json.loads(output.getvalue())
        self.assertEqual(result["schema"], "pe-bomb-betting-result/v1")
        self.assertEqual(result["state"]["contributions"], [10, 20, 20])
        self.assertEqual(result["state"]["status"], "runout")

    def test_flop_transitions_match_independent_hu_oracle(self):
        # Compare every pure policy with the independently implemented flop
        # payoff formula. Seat zero acts first, and equal stacks make a call
        # to a jam end betting immediately.
        for opening, facing0, after_check, facing1 in product((0, 1), repeat=4):
            state = start_betting([10, 10], 1, 1, "nl")
            while state.status == "betting" and state.street == 0:
                actor = state.pending[0]
                if state.target:
                    call = facing0 if actor == 0 else facing1
                    action = "call" if call else "fold"
                else:
                    jam = opening if actor == 0 else after_check
                    action = "all-in" if jam else "check"
                state = step(state, action)
            if state.status == "uncontested":
                value = -1 if 0 in state.folded else 1
            elif state.status == "runout":
                value = 6
            else:
                self.assertEqual(state.street, 1)
                value = 2
            policies = [[(F(opening), F(facing0))], [(F(after_check), F(facing1))]]
            self.assertEqual(value, evaluate([(0, 0, F(1), F(2), F(6))], policies, 1))


if __name__ == "__main__":
    unittest.main()
