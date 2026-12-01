"""Tests for the optional Gambit extensive-form adapter."""

import os
import shutil
import unittest
from fractions import Fraction
from unittest.mock import patch

from akq_game import AkqPokerGame, AkqPokerState
from gambit_crosscheck import (
    _parse_equilibrium, cross_check_with_gambit, export_gambit_efg,
)


_GAMBIT_LP = os.environ.get("GAMBIT_LP_BIN", "gambit-lp")
_HAS_GAMBIT_LP = shutil.which(_GAMBIT_LP) is not None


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

    def test_gambit_behavior_profile_maps_by_player_and_tree_order(self):
        probabilities = []
        for player_records in self.info_records:
            for record in player_records.values():
                probabilities.extend([1.0 / len(record["actions"])]
                                     * len(record["actions"]))
        strategies = _parse_equilibrium(
            "banner\nNE," + ",".join(str(value) for value in probabilities),
            self.info_records)
        self.assertEqual([len(player) for player in strategies], [6, 6])
        self.assertTrue(all(abs(sum(row.values()) - 1.0) < 1e-12
                            for player in strategies for row in player.values()))

    def test_gambit_behavior_profile_rejects_corrupted_probabilities(self):
        probabilities = []
        first = True
        for player_records in self.info_records:
            for record in player_records.values():
                row = [1.0 / len(record["actions"])] * len(record["actions"])
                if first:
                    row = [2.0] + [0.0] * (len(row) - 1)
                    first = False
                probabilities.extend(row)
        output = "NE," + ",".join(str(value) for value in probabilities)
        with self.assertRaisesRegex(RuntimeError, "invalid behavior distribution"):
            _parse_equilibrium(output, self.info_records)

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

    @unittest.skipUnless(_HAS_GAMBIT_LP, "optional gambit-lp is not installed")
    def test_external_gambit_lp_matches_akq_value_and_best_response(self):
        result = cross_check_with_gambit(
            self.game, shutil.which(_GAMBIT_LP), float(Fraction(-1, 18)),
            max_nodes=1000, timeout_seconds=30, decimal_digits=12)
        self.assertLessEqual(result["value_absolute_difference"], 1e-6)
        self.assertLessEqual(result["original_game_br_exploitability"], 1e-6)


if __name__ == "__main__":
    unittest.main()
