"""Tests for the optional Gambit extensive-form adapter."""

import importlib.util
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from akq_game import AkqPokerGame, AkqPokerState
from gambit_crosscheck import (
    _pygambit_behavior_strategy, _read_gambit_efg, cross_check_with_gambit,
    export_gambit_efg,
)
from plo_game import WeightedPloSubgame
from solve import SequenceFormOracle


_HAS_PYGAMBIT = importlib.util.find_spec("pygambit") is not None


class _FakeGambitAction:
    def __init__(self, label):
        self.label = label


class _FakeGambitInfoset:
    def __init__(self, label, action_labels):
        self.label = label
        self.actions = [_FakeGambitAction(label) for label in action_labels]


class _FakeGambitProfile:
    def __init__(self, rows):
        self.rows = rows

    def __getitem__(self, infoset):
        return {action: self.rows[infoset.label][action.label]
                for action in infoset.actions}


class GambitCrossCheckTests(unittest.TestCase):
    def setUp(self):
        self.game = AkqPokerGame()
        self.efg, self.info_ids, self.info_records, self.counts = (
            export_gambit_efg(self.game, max_nodes=1000))

    def test_akq_efg_export_has_bounded_tree_and_hidden_information_sets(self):
        self.assertTrue(self.efg.startswith('EFG 2 R "poker-eval'))
        self.assertEqual(self.counts["terminals"], 30)
        self.assertEqual(self.counts["nodes"], 55)
        self.assertEqual([len(player) for player in self.info_ids], [6, 6])
        self.assertEqual(self.efg.count("\np "), 24)

    def test_pygambit_behavior_profile_maps_by_infoset_and_action_label(self):
        infosets = []
        rows = {}
        for player, player_records in enumerate(self.info_records):
            for info_state, record in player_records.items():
                info_id = self.info_ids[player][info_state]
                label = "P{}_I{}".format(player + 1, info_id)
                action_labels = ["a{}".format(action)
                                 for action in record["actions"]]
                infosets.append(_FakeGambitInfoset(label, action_labels))
                rows[label] = {action: 1.0 / len(action_labels)
                               for action in action_labels}
        gambit_game = type("FakeGame", (), {"infosets": infosets})()
        strategies = _pygambit_behavior_strategy(
            _FakeGambitProfile(rows), gambit_game, self.info_ids,
            self.info_records)
        self.assertEqual([len(player) for player in strategies], [6, 6])
        self.assertTrue(all(abs(sum(row.values()) - 1.0) < 1e-12
                            for player in strategies for row in player.values()))

    def test_pygambit_behavior_profile_rejects_corrupted_probabilities(self):
        infosets = []
        rows = {}
        first = True
        for player, player_records in enumerate(self.info_records):
            for info_state, record in player_records.items():
                info_id = self.info_ids[player][info_state]
                label = "P{}_I{}".format(player + 1, info_id)
                action_labels = ["a{}".format(action)
                                 for action in record["actions"]]
                infosets.append(_FakeGambitInfoset(label, action_labels))
                values = [1.0 / len(action_labels)] * len(action_labels)
                if first:
                    values = [2.0] + [0.0] * (len(action_labels) - 1)
                    first = False
                rows[label] = dict(zip(action_labels, values))
        gambit_game = type("FakeGame", (), {"infosets": infosets})()
        with self.assertRaisesRegex(RuntimeError, "invalid behavior distribution"):
            _pygambit_behavior_strategy(
                _FakeGambitProfile(rows), gambit_game, self.info_ids,
                self.info_records)

    def test_export_respects_node_limit(self):
        with self.assertRaisesRegex(ValueError, "node limit"):
            export_gambit_efg(self.game, max_nodes=1)

    def test_efg_reader_uses_current_format_specific_api(self):
        expected = object()

        def read_efg(stream):
            self.assertEqual(stream.read(), self.efg)
            return expected

        module = type("GambitModule", (), {"read_efg": staticmethod(read_efg)})
        self.assertIs(_read_gambit_efg(self.efg, module), expected)

    def test_efg_reader_supports_legacy_game_read_api(self):
        expected = object()

        def read_game(path):
            with open(path, encoding="utf-8") as stream:
                self.assertEqual(stream.read(), self.efg)
            return expected

        game_type = type("Game", (), {"read_game": staticmethod(read_game)})
        module = type("GambitModule", (), {"Game": game_type})
        self.assertIs(_read_gambit_efg(self.efg, module), expected)

    def test_export_reports_zero_probability_chance_outcomes(self):
        original_chance_outcomes = AkqPokerState.chance_outcomes

        def chance_outcomes_with_zero_mass(state):
            outcomes = original_chance_outcomes(state)
            first_probability = float(outcomes[0][1])
            return [(outcomes[0][0], 0.0)] + [
                (action, float(probability) / (1.0 - first_probability))
                for action, probability in outcomes[1:]
            ]

        with patch.object(AkqPokerState, "chance_outcomes",
                          chance_outcomes_with_zero_mass):
            _, _, _, counts = export_gambit_efg(self.game, max_nodes=1000)
        self.assertEqual(counts["zero_probability_chance_outcomes_skipped"], 1)

    def test_weighted_plo_information_state_supports_openspiel_default_player(self):
        game = WeightedPloSubgame(
            ["2c", "3d", "4h", "8s", "9c"],
            [{"probability": 1.0, "player_0_cards": ["As", "Kd", "Qc", "Jh"],
              "player_1_cards": ["Ad", "Ks", "Qd", "Jc"],
              "river": None, "player_0_payoff": 0.0}],
        )
        state = game.new_initial_state()
        state.apply_action(0)
        self.assertEqual(state.information_state_string(),
                         state.information_state_string(0))

    @unittest.skipUnless(_HAS_PYGAMBIT, "optional PyGambit is not installed")
    def test_external_gambit_lp_matches_akq_value_and_best_response(self):
        result = cross_check_with_gambit(
            self.game, float(Fraction(-1, 18)),
            max_nodes=1000)
        self.assertLessEqual(result["value_absolute_difference"], 1e-6)
        self.assertLessEqual(result["original_game_br_exploitability"], 1e-6)

    @unittest.skipUnless(_HAS_PYGAMBIT, "optional PyGambit is not installed")
    def test_external_gambit_lp_matches_weighted_plo_subgame(self):
        fixture_path = (Path(__file__).parent / "fixtures" /
                        "weighted_plo4_showdown_v1.json")
        from plo_reference import load_weighted_plo_fixture

        fixture = load_weighted_plo_fixture(fixture_path)
        scenario = next(item for item in fixture["scenarios"]
                        if item["street"] == "river")
        game = WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"])
        oracle = SequenceFormOracle(
            game, max_nodes=200000, max_sequences=20000,
            max_matrix_cells=10000000, max_dense_cells=10000000)
        reference = oracle.solve()
        result = cross_check_with_gambit(
            game, reference["value_player_0"], max_nodes=200000,
            best_response_oracle=oracle)
        self.assertLessEqual(result["value_absolute_difference"], 1e-6)
        self.assertLessEqual(result["original_game_br_exploitability"], 1e-6)


if __name__ == "__main__":
    unittest.main()
