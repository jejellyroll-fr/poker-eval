import json
import tempfile
import unittest
from pathlib import Path

from research.common.fixture import load_game
from research.strategy_interop.verify_neural_policies import load_fixture, verify, verify_artifact


def uniform_rows(game):
    rows = {}
    stack = [game.new_initial_state()]
    while stack:
        state = stack.pop()
        if state.is_terminal():
            continue
        if state.is_chance_node():
            stack.extend(state.child(a) for a, _ in state.chance_outcomes())
            continue
        player = state.current_player()
        info = state.information_state_string(player)
        legal = state.legal_actions(player)
        rows[player, info] = {"player": player, "information_state": info,
                              "actions": [{"action": a, "probability": 1 / len(legal)} for a in legal]}
        stack.extend(state.child(a) for a in legal)
    return list(rows.values())


class FrozenVerificationTests(unittest.TestCase):
    def test_uniform_kuhn_matches_independent_lp(self):
        game, _ = load_game()
        rows = uniform_rows(game)
        result = verify(game, rows)
        self.assertAlmostEqual(result["sequence_form_exploitability"], 11 / 24)
        self.assertAlmostEqual(result["openspiel_exploitability"], 11 / 24)
        for invalid in (rows[:-1], rows + rows[:1]):
            with self.assertRaises(ValueError):
                verify(game, invalid)
        rows[0]["actions"][0]["probability"] = float("nan")
        with self.assertRaises(ValueError):
            verify(game, rows)

    def test_provenance_and_bounds_fail_closed(self):
        game, fixture = load_game()
        rows = uniform_rows(game)
        with self.assertRaises(ValueError):
            verify(game, rows, max_nodes=1)
        with self.assertRaises(ValueError):
            verify(game, rows, max_flow_cells=1)
        with tempfile.TemporaryDirectory() as temporary:
            artifact = Path(temporary)
            (artifact / "report.json").write_text(json.dumps({"game": "kuhn_poker", "fixture": {}}))
            (artifact / "policy.json").write_text(json.dumps(rows))
            with self.assertRaises(ValueError):
                verify_artifact(game, fixture, artifact, 1000, 10000)
            (artifact / "report.json").write_text(json.dumps({"game": "kuhn_poker", "fixture": fixture}))
            self.assertAlmostEqual(verify_artifact(game, fixture, artifact, 1000, 10000)
                                   ["sequence_form_exploitability"], 11 / 24)

    def test_versioned_fixture_loader(self):
        path = Path(__file__).resolve().parents[1] / "fixtures" / "kuhn_poker_v1.json"
        game, fixture = load_fixture(path)
        self.assertEqual(game.get_type().short_name, "kuhn_poker")
        self.assertEqual(fixture["fixture_id"], "kuhn_poker_v1")


if __name__ == "__main__":
    unittest.main()
