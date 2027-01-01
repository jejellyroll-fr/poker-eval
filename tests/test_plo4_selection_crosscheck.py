"""Cross-check ordered selection against the explicit #789 PLO4 control."""
from dataclasses import replace
from fractions import Fraction as F
import os
import unittest

from research.node_lock_wave1.plo4_vector_control import HANDS, evaluate
from research.runout_locks.locks import ComboPolicy, NativeLockStore
from research.runout_locks.selector import Action, Combo, Decision, Selection, Snapshot, resolve

D, S, B = ("sha256:" + digit * 64 for digit in "123")
HISTORY = (
    Action("BB", "flop", "check", "check"), Action("BTN", "flop", "check", "check"),
    Action("BB", "turn", "check", "check"), Action("BTN", "turn", "check", "check"),
    Action("BB", "river", "check", "check"), Action("BTN", "river", "pot", "bet", 10, 10),
)
LEGAL = (Action("BB", "river", "fold", "fold"), Action("BB", "river", "call", "call"))


def example():
    combos = tuple(Combo(str(i), hand, .25) for i, hand in enumerate(HANDS[0]))
    first = Decision("2d", "3d", HISTORY, "BB", "target-a", LEGAL, combos)
    second = replace(first, river="3s", infoset="target-b")
    sibling = replace(first, turn="2s", infoset="sibling")
    reverse = replace(first, turn="3d", river="2d", infoset="reverse")
    lead = replace(first, history=HISTORY[:4], actor="BTN", infoset="lead",
                   actions=(Action("BTN", "river", "check", "check"),))
    snapshot = Snapshot(("Ks", "9d", "6d"), (first, second, sibling, reverse, lead),
                        D, S, 1, B, weight_definition="synthetic joint reach")
    selection = Selection("BB", HISTORY, D, S, 1, B, mode="list",
                          runouts=(("2d", "3d"), ("2d", "3s")))
    return snapshot, selection


class SelectionCrosscheck(unittest.TestCase):
    def test_expansion_matches_manual_lock_and_reference(self):
        snapshot, selection = example()
        result = resolve(snapshot, selection)
        expected = {(turn, river, str(hand)) for turn, river in selection.runouts for hand in range(2)}
        actual = {(r["turn"], r["river"], r["combo"]) for r in result["rows"]}
        self.assertEqual(actual, expected)
        singles = [resolve(snapshot, replace(selection, mode="single", runouts=(board,)))
                   for board in selection.runouts]
        self.assertEqual([r for single in singles for r in single["rows"]], result["rows"])
        self.assertEqual(result["counts"]["proposed_locks"], 4)
        probabilities = (F(4, 5), F(1, 5))
        self.assertEqual(evaluate(probabilities), F(81373, 5120))
        gaps = [evaluate(probabilities, (i, 1), i) - evaluate(probabilities, (i, 0), i)
                for i in range(2)]
        self.assertEqual(gaps, [F(3433, 640), F(987, 160)])

    @unittest.skipUnless(os.environ.get("POKER_EVAL_SOLVER_LIBRARY"), "native solver library required")
    def test_detached_native_slots_match_explicit_policy(self):
        snapshot, selection = example()
        policy = ComboPolicy("issue-789-explicit", {
            (name, str(i)): {"fold": p, "call": 1-p}
            for name in ("target-a", "target-b") for i, p in enumerate((.8, .2))
        })
        with NativeLockStore(os.environ["POKER_EVAL_SOLVER_LIBRARY"], snapshot,
                             allow_synthetic=True) as store:
            receipt = store.apply(selection, policy)
            self.assertEqual(receipt["applied_combos"], 4)
            self.assertEqual(set(store.native_locks()), {"target-a", "target-b"})
            for values in store.native_locks().values():
                for actual, expected in zip(values, (.8, .2, .2, .8)):
                    self.assertAlmostEqual(actual, expected)
                folds = tuple(F(str(p)) for p in values[:2])
                self.assertEqual(evaluate(folds), F(81373, 5120))
            self.assertEqual(store.apply(selection, policy)["applied_combos"], 0)


if __name__ == "__main__":
    unittest.main()
