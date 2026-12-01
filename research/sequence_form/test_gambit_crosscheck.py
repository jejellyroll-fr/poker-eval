"""Tests for the optional Gambit extensive-form adapter."""

import importlib.util
import unittest
from fractions import Fraction
from unittest.mock import patch

from akq_game import AkqPokerGame, AkqPokerState
from gambit_crosscheck import (
    _pygambit_behavior_strategy, cross_check_with_gambit, export_gambit_efg,
)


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

    @unittest.skipUnless(_HAS_PYGAMBIT, "optional PyGambit is not installed")
    def test_external_gambit_lp_matches_akq_value_and_best_response(self):
        result = cross_check_with_gambit(
            self.game, float(Fraction(-1, 18)),
            max_nodes=1000)
        self.assertLessEqual(result["value_absolute_difference"], 1e-6)
        self.assertLessEqual(result["original_game_br_exploitability"], 1e-6)


if __name__ == "__main__":
    unittest.main()
