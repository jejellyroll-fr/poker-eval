"""Mutation checks for the bounded sequence-form equilibrium oracle."""

import unittest

import numpy as np
import pyspiel

from fixture import DEFAULT_FIXTURE, load_sequence_form_game
from solve import SequenceFormOracle


def make_oracle(oracle_type=SequenceFormOracle):
    return oracle_type(
        pyspiel.load_game("kuhn_poker"),
        max_nodes=10000,
        max_sequences=1000,
        max_matrix_cells=100000,
        max_dense_cells=100000,
    )


class NegatedPayoffOracle(SequenceFormOracle):
    """Simulate a payoff-export sign mutation while keeping the game fixed."""

    def _payoff_matrix(self):
        return -super()._payoff_matrix()


class ScaledPayoffOracle(SequenceFormOracle):
    """Simulate a positive payoff-scale mutation in the sequence export."""

    def _payoff_matrix(self):
        return 2.0 * super()._payoff_matrix()


class SequenceFormOracleMutationTests(unittest.TestCase):
    def test_valid_kuhn_equilibrium_passes_all_certificate_gates(self):
        report = make_oracle().solve()
        self.assertLessEqual(report["duality_gap"],
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)
        self.assertLessEqual(report["player_0_flow_residual"],
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)
        self.assertLessEqual(report["player_1_flow_residual"],
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)
        self.assertLessEqual(report["br_exploitability"],
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)

    def test_corrupted_behavior_probabilities_are_rejected(self):
        oracle = make_oracle()
        oracle._walk(oracle.game.new_initial_state(), (0, 0), 1.0)
        _, _, infos = oracle._flow_matrix(0)
        info_state, record = infos[0]
        bad_strategy = {
            info_state: {action: 0.9 for action in record["actions"]}
        }

        with self.assertRaisesRegex(RuntimeError, "probabilities are invalid"):
            oracle._validate_behavior_strategy(bad_strategy, infos)

    def test_corrupted_realization_flow_is_rejected(self):
        oracle = make_oracle()
        oracle._walk(oracle.game.new_initial_state(), (0, 0), 1.0)
        flow, rhs, _ = oracle._flow_matrix(0)
        bad_realization = np.zeros(len(oracle.sequence_keys[0]))
        bad_realization[0] = 0.5
        residual = oracle._residual(flow, bad_realization, rhs)

        with self.assertRaisesRegex(RuntimeError, "player-0 realization flow"):
            oracle._require_residual("player-0 realization flow", residual)

    def test_tiny_parent_reach_uses_absolute_flow_error_before_normalizing(self):
        oracle = make_oracle()
        oracle._walk(oracle.game.new_initial_state(), (0, 0), 1.0)
        _, _, infos = oracle._flow_matrix(0)
        info_state, record = infos[0]
        realization = np.zeros(len(oracle.sequence_keys[0]))
        realization[record["parent"]] = 1e-10
        realization[oracle.sequence_ids[0][(info_state, record["actions"][0])]] = 5e-11
        realization[oracle.sequence_ids[0][(info_state, record["actions"][1])]] = 5.00001e-11

        strategy = oracle._behavior_strategy(0, realization, [(info_state, record)])
        self.assertAlmostEqual(sum(strategy[info_state].values()), 1.0)

    def test_corrupted_payoff_export_fails_independent_best_response(self):
        with self.assertRaisesRegex(
                RuntimeError, "original-game best-response exploitability"):
            make_oracle(NegatedPayoffOracle).solve()

    def test_positive_payoff_scaling_fails_original_game_value_check(self):
        with self.assertRaisesRegex(RuntimeError, "original-game expected payoff"):
            make_oracle(ScaledPayoffOracle).solve()

    def test_weighted_nlhe_river_fixture_certifies_with_blocked_deals(self):
        game, provenance = load_sequence_form_game(fixture_path=DEFAULT_FIXTURE)
        oracle = SequenceFormOracle(
            game, max_nodes=10000, max_sequences=1000,
            max_matrix_cells=100000, max_dense_cells=100000)
        report = oracle.solve()
        self.assertEqual(provenance["fixture_id"], "weighted_nlhe_river_v1")
        self.assertEqual(report["game"], "universal_poker")
        self.assertEqual(report["terminal_histories"], 9)
        self.assertEqual(report["zero_probability_chance_outcomes_skipped"],
                         (52 * 51 * 50 * 49 // 4) - 3)
        self.assertAlmostEqual(report["value_player_0"], -6.0 / 13.0)
        self.assertLessEqual(report["duality_gap"],
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)
        self.assertLessEqual(report["br_exploitability"],
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)
        self.assertLessEqual(abs(report["value_player_0"] -
                                 report["expected_profile_payoff_player_0"]),
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)
        tie_count = 0
        for action, _ in oracle.chance_support_cache[()]:
            state = game.new_initial_state().child(action)
            state.apply_action(1)
            state.apply_action(1)
            if state.returns() == [0.0, 0.0]:
                tie_count += 1
        self.assertEqual(tie_count, 1)

    def test_weighted_nlhe_turn_fixture_certifies_river_chance(self):
        fixture_path = DEFAULT_FIXTURE.with_name("weighted_nlhe_turn_v1.json")
        game, provenance = load_sequence_form_game(fixture_path=fixture_path)
        oracle = SequenceFormOracle(
            game, max_nodes=10000, max_sequences=2000,
            max_matrix_cells=1000000, max_dense_cells=3000000)
        oracle.MAX_EXHAUSTIVE_BR_STRATEGIES = 1
        report = oracle.solve()
        self.assertEqual(provenance["fixture_id"], "weighted_nlhe_turn_v1")
        self.assertGreater(report["terminal_histories"], 9)
        self.assertEqual(report["original_game_br_method"],
                         "sequence_form_exact_best_response")
        self.assertLessEqual(report["duality_gap"],
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)
        self.assertLessEqual(report["br_exploitability"],
                             SequenceFormOracle.CERTIFICATE_TOLERANCE)


if __name__ == "__main__":
    unittest.main()
