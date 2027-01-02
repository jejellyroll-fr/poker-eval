"""Check fixed-deal multi-board betting and settlement together."""

import json
from pathlib import Path
import unittest

from hand_replay import replay
from settlement import ModelError

FIXTURE = Path(__file__).with_name("three-street-replay-v1.json")


def fixture():
    data = json.loads(FIXTURE.read_text())
    del data["schema"]
    return data


class HandReplayTests(unittest.TestCase):
    def test_turn_all_in_reveals_both_boards_and_settles(self):
        result = replay(**fixture())
        self.assertEqual(result["status"], "runout")
        self.assertEqual(result["final_stacks"], [130, 0, 25])
        self.assertEqual(result["settlement"]["awards"], [130, 0, 0])
        trace = result["trace"]
        self.assertEqual([len(b) for b in trace[0]["boards"]], [3, 3])
        self.assertEqual([len(b) for b in trace[3]["boards"]], [4, 4])
        self.assertEqual([len(b) for b in trace[-1]["boards"]], [4, 4])
        self.assertEqual([len(b) for b in result["final_boards"]], [5, 5])
        self.assertEqual([e["actor"] for e in trace[1:]], [1, 2, 0, 1, 2, 0])

    def test_short_call_refunds_unmatched_chips(self):
        data = fixture()
        data.update(stacks=[100, 40, 20], actions=["all-in", "call", "fold"])
        result = replay(**data)
        self.assertEqual(result["status"], "runout")
        self.assertEqual(result["final_stacks"], [90, 70, 0])
        self.assertEqual(result["trace"][-1]["state"]["contributions"], (10, 20, 20))
        self.assertEqual(sum(result["final_stacks"]), 160)

    def test_uncontested_does_not_reveal_future_cards(self):
        data = fixture()
        data.update(actions=["all-in", "fold", "fold"])
        result = replay(**data)
        self.assertEqual(result["status"], "uncontested")
        self.assertEqual([len(b) for b in result["final_boards"]], [3, 3])
        self.assertEqual(result["final_stacks"], [50, 80, 25])
        self.assertEqual(result["settlement"]["awards"], [0, 30, 0])

    def test_full_check_through(self):
        data = fixture()
        data["actions"] = ["check"] * 9
        result = replay(**data)
        self.assertEqual(result["status"], "showdown")
        self.assertEqual(result["final_stacks"], [80, 50, 25])
        self.assertEqual([e["street"] for e in result["trace"][1:]], [0]*3 + [1]*3 + [2]*3)

    def test_six_seat_plo_hilo_check_through(self):
        source = json.loads(FIXTURE.with_name("six-player-plo4-v1.json").read_text())
        data = {k: source[k] for k in ("deck", "private", "dead", "boards", "button")}
        data.update(stacks=[100] * 6, ante=10, limit="pl",
                    variant="plo4_hilo8", actions=["check"] * 18)
        result = replay(**data)
        self.assertEqual(result["status"], "showdown")
        self.assertEqual(sum(result["final_stacks"]), 600)
        self.assertEqual(sum(result["settlement"]["awards"]), 60)
        self.assertIn("low_winners", result["settlement"]["pots"][0])

    def test_initial_all_in_runs_out_without_actions(self):
        data = fixture()
        data.update(stacks=[5, 10, 10], actions=[])
        result = replay(**data)
        self.assertEqual(result["status"], "runout")
        self.assertEqual(len(result["trace"]), 1)
        self.assertEqual(sum(result["final_stacks"]), 25)

    def test_five_seat_restricted_replay(self):
        data = json.loads(FIXTURE.with_name("five-player-restricted-replay-v1.json").read_text())
        del data["schema"]
        result = replay(**data)
        self.assertEqual(result["status"], "runout")
        self.assertEqual([row["actor"] for row in result["trace"][1:]], [1, 2, 3, 4, 0])
        self.assertEqual([row["legal"] for row in result["trace"][2:]],
                         [["fold", "call"], ["fold"], ["fold"], ["fold"]])
        self.assertEqual(result["trace"][-1]["state"]["contributions"], (2, 5, 5, 2, 2))
        self.assertEqual(sum(result["final_stacks"]), 173)
        self.assertEqual(sum(result["settlement"]["awards"]), 16)
        ordinary = dict(data, fold_or_allin=False, actions=["all-in", "call", "call", "fold", "fold"])
        self.assertEqual(replay(**ordinary)["status"], "runout")
        with self.assertRaises(ModelError):
            replay(**dict(ordinary, fold_or_allin=True))
        with self.assertRaises(ModelError):
            replay(**dict(data, fold_or_allin=1))

    def test_invalid_deals_and_sequences(self):
        for change in (
            {"actions": ["check"]},
            {"actions": ["all-in", "fold", "fold", "check"]},
            {"actions": ["fold"]},
            {"dead": ["As"]},
            {"boards": [["2c", "3d", "4h", "8s", "9c"], ["2d", "3h", "4s", "8c", "9c"]]},
            {"variant": "plo4"},
        ):
            with self.subTest(change=change), self.assertRaises(ModelError):
                replay(**(fixture() | change))


if __name__ == "__main__":
    unittest.main()
