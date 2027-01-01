"""Independent transition checks and fixed-policy oracle for issue 535."""

import itertools
import json
import tempfile
import unittest
from fractions import Fraction as F
from pathlib import Path

from research.persistent_side_games.adapter import build_port, context_identity, classify_compatibility
from research.persistent_side_games.__main__ import load_fixture
from research.persistent_side_games.model import (
    Outcome, Rules, State, WinnerPlayerPolicy, apply_outcome, change_membership, distribution,
    evaluate, settle,
)

FIXTURE = Path(__file__).resolve().parents[1] / (
    "research/persistent_side_games/fixtures/three_player_v1.json"
)


def fixture():
    raw = json.loads(FIXTURE.read_text())
    r = raw["rules"]
    rules = Rules(F(r["penalty"]), F(r["chip_to_utility"]), r["unit"])
    s = raw["state"]
    state = State(s["players"], tuple(s["seats"]), frozenset(s["marked"]), s["hand"])
    actions = {name: tuple(Outcome(tuple(o["winners"]), tuple(map(F, o["chips"])),
                                   F(o["probability"])) for o in outcomes)
               for name, outcomes in raw["actions"].items()}
    p = raw["future_policy"]
    def policy(current, remaining):
        del remaining
        winner = current.seats.index(p["winner_player"])
        return (Outcome((winner,), (F(0),) * len(current.seats), F(1)),)
    return state, rules, actions, policy, p


class SideGameTests(unittest.TestCase):
    def test_reference_all_three_player_transitions(self):
        rules = Rules(F(12), F(1), "utility")
        players = set(range(3))
        subsets = [set(c) for n in range(4) for c in itertools.combinations(players, n)]
        for marks in subsets:
            for winners in subsets[1:]:
                with self.subTest(marks=marks, winners=winners):
                    state = State(3, (0, 1, 2), frozenset(marks))
                    following, transfers = settle(state, winners, rules)
                    collected = marks.union(winners)
                    expected = [F(0)] * 3
                    if collected != marks and len(collected) == 2:
                        loser = (players - collected).pop()
                        expected[loser] = F(-12)
                        for winner in collected:
                            expected[winner] = F(6)
                        collected = set()
                    elif collected != marks and len(collected) == 3:
                        collected = set()
                    self.assertEqual(transfers, tuple(expected))
                    self.assertEqual(following.marked, collected)
                    self.assertEqual(following.seats, (1, 2, 0))
                    self.assertEqual(sum(transfers), 0)

    def test_entry_exit_and_tie(self):
        rules = Rules(F(12), F(1), "utility")
        state = State(4, (0, 1, 2), frozenset({0, 1}), 4)
        after_exit = change_membership(state, (0, 2, 3))
        self.assertEqual(after_exit.marked, {0})
        reentry = change_membership(after_exit, (0, 1, 2, 3))
        self.assertEqual(reentry.marked, {0})
        following, transfer = settle(after_exit, (2, 3), rules)
        self.assertEqual(following.marked, set())
        self.assertEqual(transfer, (0, 0, 0, 0))
        single = change_membership(state, (0,))
        self.assertEqual(settle(single, (0,), rules)[1], (0, 0, 0, 0))
        with self.assertRaises(ValueError):
            settle(after_exit, (1,), rules)

    def test_zero_penalty_and_units(self):
        state, _, actions, policy, _ = fixture()
        rules = Rules(F(0), F(2), "utility")
        _, utility, transfers = apply_outcome(state, actions["take_chip"][0], rules)
        self.assertEqual(utility, (2, -2, 0))
        self.assertEqual(transfers, (0, 0, 0))
        self.assertEqual(evaluate(state, rules, 2, policy)[0], (0, 0, 0))

    def test_weighted_two_hand_reference_with_rotation(self):
        state = State(3, (0, 1, 2))
        rules = Rules(F(10), F(1), "utility")

        def policy(current, remaining):
            def outcome(player, probability):
                position = current.seats.index(player)
                return Outcome((position,), (F(0),) * 3, probability)
            if remaining == 2:
                return (outcome(0, F(1, 4)), outcome(1, F(3, 4)))
            self.assertEqual(current.seats, (1, 2, 0))
            return (outcome(2, F(1)),)

        values, edges = evaluate(state, rules, 2, policy)
        # Player 0 gets 5 with probability 1/4 and pays 10 with probability 3/4.
        self.assertEqual(values, (F(-25, 4), F(5, 4), F(5)))
        self.assertEqual(edges, 4)
        self.assertEqual(sum(values), 0)

    def test_persistent_oracle_changes_best_action(self):
        state, rules, actions, policy, metadata = fixture()
        _, _, one = build_port(state, rules, actions, policy, 0, metadata["id"])
        port, campaign, report = build_port(state, rules, actions, policy, 1, metadata["id"])
        def hero_values(result):
            values = result["terminal_values_exact"]
            return [F(values[f"terminal:{i}:0"]["0"]) for i in range(2)]
        # Self then player one wins, leaving player two to pay ten split equally.
        self.assertEqual(hero_values(one), [0, 1])
        self.assertEqual(hero_values(report), [5, 1])
        self.assertEqual(port.acting_player(campaign["game"]["root"]), 0)
        self.assertEqual(port.action_count(campaign["game"]["root"]), 2)
        self.assertNotEqual(one["context"], report["context"])
        self.assertEqual(report["edges"], 4)
        for values in report["terminal_values_exact"].values():
            self.assertEqual(sum(map(F, values.values())), 0)

    def test_bounds_and_invalid_inputs(self):
        state, rules, actions, policy, metadata = fixture()
        with self.assertRaises(ValueError):
            evaluate(state, rules, 9, policy)
        with self.assertRaises(ValueError):
            evaluate(state, rules, 2, policy, max_nodes=1)
        with self.assertRaises(ValueError):
            build_port(state, rules, actions, policy, 1, metadata["id"], max_nodes=2)
        with self.assertRaises(ValueError):
            evaluate(state, rules, 1, lambda *_: [Outcome((0,), (F(0),) * 3, F(1, 2))])
        with self.assertRaises(ValueError):
            State(3, (0, 0, 1))
        with self.assertRaises(ValueError):
            context_identity({})

    def test_bounded_lazy_distribution(self):
        state, _, actions, _, _ = fixture()
        def outcomes():
            for i in range(17):
                yield actions["take_chip"][0]
            self.fail("consumed beyond the first excess outcome")
        with self.assertRaises(ValueError):
            distribution(outcomes())

    def test_context_and_policy_identity(self):
        state, rules, actions, _, _ = fixture()
        def report(policy, **parts):
            return build_port(state, rules, actions, policy, 1, "same-label",
                              context_parts=parts)[2]
        base = report(WinnerPlayerPolicy(1), rake=0, ordered_history=["check"])
        other_policy = report(WinnerPlayerPolicy(2), rake=0, ordered_history=["check"])
        self.assertNotEqual(base["context"]["hashes"]["frozen_policy"],
                            other_policy["context"]["hashes"]["frozen_policy"])
        for role, value in (("rake", 2), ("ordered_history", ["bet"]),
                            ("pot_commitments_stacks", [20, 50]), ("canonical_game", "other"),
                            ("payoff", "other"), ("seat_state", [2, 1, 0])):
            parts = {"rake": 0, "ordered_history": ["check"], role: value}
            changed = report(WinnerPlayerPolicy(1), **parts)
            self.assertNotEqual(base["context"]["hashes"][role], changed["context"]["hashes"][role])
            self.assertEqual(classify_compatibility(base["context"], changed["context"]), "incompatible")
        self.assertEqual(classify_compatibility(base["context"], base["context"]), "exact")
        self.assertEqual(classify_compatibility(base["context"], {}), "unknown")
        from research.strategic_constraints.constrained_equilibrium import canonical_digest
        mapping = {"source": canonical_digest(base["context"]),
                   "target": canonical_digest(other_policy["context"]), "description": "declared mapping",
                   "roles": [role for role, digest in base["context"]["hashes"].items()
                             if other_policy["context"]["hashes"][role] != digest]}
        self.assertEqual(classify_compatibility(base["context"], other_policy["context"], mapping=mapping),
                         "mapped")
        self.assertEqual(base["policy_provenance"], "verified_specification")
        self.assertEqual(report(fixture()[3])["policy_provenance"], "caller_declared")
        self.assertEqual(base["actions"]["take_chip"][0]["probability"], "1")

    def test_native_conversion_limits(self):
        state, rules, actions, policy, metadata = fixture()
        original = actions["take_chip"][0]
        tiny = F(1, 10**400)
        for changed, expected in (
            ((Outcome(original.winners, original.chips, tiny),
              Outcome(original.winners, original.chips, 1-tiny)), "probability"),
            ((Outcome(original.winners, (F(10**400), F(0), F(0)), F(1)),), "payoff"),
        ):
            with self.assertRaisesRegex(ValueError, "test outcome 0: " + expected):
                build_port(state, rules, {"test": changed}, policy, 0, metadata["id"])

    def test_cli_loader_preserves_decimal_tokens(self):
        raw = json.loads(FIXTURE.read_text())
        raw["actions"]["decimal"] = [
            {"winners": [0], "chips": [0.1, -0.1, 0], "probability": 0.1},
            {"winners": [1], "chips": [0, 0, 0], "probability": 0.9}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fixture.json"
            path.write_text(json.dumps(raw))
            state, rules, actions, policy, metadata = load_fixture(path)
        self.assertEqual(actions["decimal"][0].probability, F(1, 10))
        self.assertEqual(actions["decimal"][0].chips[0], F(1, 10))
        build_port(state, rules, actions, policy, 0, metadata["id"])


if __name__ == "__main__":
    unittest.main()
