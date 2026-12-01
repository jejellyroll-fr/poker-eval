"""Mutation checks for the bounded sequence-form equilibrium oracle."""

import itertools
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pyspiel

from akq_game import AkqPokerGame, AkqPokerState
from fixture import DEFAULT_FIXTURE, load_sequence_form_game
from solve import SequenceFormOracle, _ProfilePolicy
from research.common.fixture import load_game as load_shared_game


_RANKS = "23456789TJQKA"


def _independent_seven_card_rank(cards):
    """Evaluate seven cards without using OpenSpiel's poker evaluator."""
    best = None
    for five in itertools.combinations(cards, 5):
        ranks = sorted((_RANKS.index(card[0]) + 2 for card in five), reverse=True)
        suits = [card[1] for card in five]
        counts = {rank: ranks.count(rank) for rank in set(ranks)}
        groups = sorted(((count, rank) for rank, count in counts.items()), reverse=True)
        unique = sorted(set(ranks), reverse=True)
        straight_high = 0
        if len(unique) == 5:
            sequence = unique + ([1] if unique[0] == 14 else [])
            for index in range(len(sequence) - 4):
                window = sequence[index:index + 5]
                if window[0] - window[-1] == 4:
                    straight_high = window[0]
                    break
        flush = len(set(suits)) == 1
        if flush and straight_high:
            rank = (8, straight_high)
        elif groups[0][0] == 4:
            rank = (7, groups[0][1], groups[1][1])
        elif groups[0][0] == 3 and groups[1][0] == 2:
            rank = (6, groups[0][1], groups[1][1])
        elif flush:
            rank = (5, *ranks)
        elif straight_high:
            rank = (4, straight_high)
        elif groups[0][0] == 3:
            rank = (3, groups[0][1], *sorted(
                (value for value in ranks if value != groups[0][1]), reverse=True))
        elif groups[0][0] == 2 and groups[1][0] == 2:
            pairs = sorted((groups[0][1], groups[1][1]), reverse=True)
            kicker = next(value for value in ranks if value not in pairs)
            rank = (2, *pairs, kicker)
        elif groups[0][0] == 2:
            pair = groups[0][1]
            rank = (1, pair, *sorted(
                (value for value in ranks if value != pair), reverse=True))
        else:
            rank = (0, *ranks)
        best = rank if best is None or rank > best else best
    return best


def _independent_river_deals(manifest):
    board = set(manifest["game"]["board_cards"])
    legal = {}
    for hand0 in manifest["weighted_ranges"][0]:
        cards0 = tuple(sorted(hand0["cards"]))
        for hand1 in manifest["weighted_ranges"][1]:
            cards1 = tuple(sorted(hand1["cards"]))
            if board.intersection(cards0 + cards1) or set(cards0).intersection(cards1):
                continue
            deal = (cards0, cards1)
            legal[deal] = float(hand0["weight"]) * float(hand1["weight"])
    total = sum(legal.values())
    return {deal: weight / total for deal, weight in legal.items()}


def _private_cards(information_state):
    encoded = information_state.split("[Private: ", 1)[1].split("]", 1)[0]
    return tuple(sorted((encoded[:2], encoded[2:4])))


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

    def test_exhaustive_best_response_respects_node_visit_budget(self):
        oracle = make_oracle()
        oracle.MAX_EXHAUSTIVE_BR_NODE_VISITS = 1
        report = oracle.solve()
        self.assertEqual(report["original_game_br_method"],
                         "openspiel_exact_best_response")

    def test_profile_policy_rejects_missing_information_state(self):
        game = pyspiel.load_game("kuhn_poker")
        state = game.new_initial_state()
        with self.assertRaisesRegex(RuntimeError, "missing strategy"):
            _ProfilePolicy(game, [{}, {}]).action_probabilities(state, 0)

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

    def test_corrupted_chance_probability_mass_is_rejected(self):
        original_chance_outcomes = AkqPokerState.chance_outcomes

        def half_mass(state):
            return [(action, float(probability) * 0.5)
                    for action, probability in original_chance_outcomes(state)]

        oracle = SequenceFormOracle(
            AkqPokerGame(), max_nodes=1000, max_sequences=1000,
            max_matrix_cells=100000, max_dense_cells=100000)
        with patch.object(AkqPokerState, "chance_outcomes", half_mass):
            with self.assertRaisesRegex(ValueError, "probabilities.*sum to one"):
                oracle.solve()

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
        manifest = json.loads(DEFAULT_FIXTURE.read_text())
        expected_deals = _independent_river_deals(manifest)
        actual_deals = {}
        tie_count = 0
        independent_expected_payoff = 0.0
        for action, _ in oracle.chance_support_cache[()]:
            dealt = game.new_initial_state().child(action)
            deal = (_private_cards(dealt.information_state_string(0)),
                    _private_cards(dealt.information_state_string(1)))
            actual_deals[deal] = next(
                probability for outcome, probability in oracle.chance_support_cache[()]
                if outcome == action)
            independent0 = _independent_seven_card_rank(
                deal[0] + tuple(manifest["game"]["board_cards"]))
            independent1 = _independent_seven_card_rank(
                deal[1] + tuple(manifest["game"]["board_cards"]))
            expected_result = ((independent0 > independent1)
                               - (independent0 < independent1))
            state = dealt
            state.apply_action(1)
            state.apply_action(1)
            actual_payoff = state.returns()[0]
            expected_payoff = 2.0 * expected_result
            independent_expected_payoff += expected_deals[deal] * expected_payoff
            self.assertEqual(actual_payoff, expected_payoff)
            self.assertEqual((actual_payoff > 0) - (actual_payoff < 0),
                             expected_result)
            if expected_result == 0:
                tie_count += 1
        self.assertEqual(set(actual_deals), set(expected_deals))
        for deal, expected_probability in expected_deals.items():
            self.assertAlmostEqual(actual_deals[deal], expected_probability)
        self.assertAlmostEqual(independent_expected_payoff, -6.0 / 13.0)
        self.assertEqual(tie_count, 1)

    def test_weighted_fixture_rejects_corrupted_manifests(self):
        original = json.loads(DEFAULT_FIXTURE.read_text())
        cases = []

        for value in (-0.1, float("nan"), float("inf")):
            manifest = json.loads(json.dumps(original))
            manifest["weighted_ranges"][0][0]["weight"] = value
            cases.append((manifest, "finite and nonnegative"))

        manifest = json.loads(json.dumps(original))
        manifest["weighted_ranges"][0].append(
            json.loads(json.dumps(manifest["weighted_ranges"][0][0])))
        cases.append((manifest, "duplicate hand"))

        manifest = json.loads(json.dumps(original))
        manifest["weighted_ranges"][0][0]["cards"][0] = "9s"
        cases.append((manifest, "board card"))

        manifest = json.loads(json.dumps(original))
        manifest["game"]["board_cards"][1] = manifest["game"]["board_cards"][0]
        cases.append((manifest, "duplicate cards"))

        manifest = json.loads(json.dumps(original))
        for hand in manifest["weighted_ranges"][0]:
            hand["weight"] = 0.0
        cases.append((manifest, "positive mass"))

        manifest = json.loads(json.dumps(original))
        manifest["weighted_ranges"][0] = [{"cards": ["Kc", "4c"], "weight": 1.0}]
        manifest["weighted_ranges"][1] = [{"cards": ["Kc", "5h"], "weight": 1.0}]
        cases.append((manifest, "no compatible legal hand pair"))

        with tempfile.TemporaryDirectory() as directory:
            for index, (manifest, message) in enumerate(cases):
                with self.subTest(case=index, message=message):
                    path = Path(directory) / (str(index) + ".json")
                    path.write_text(json.dumps(manifest))
                    with self.assertRaisesRegex(ValueError, message):
                        load_sequence_form_game(fixture_path=path)

    def test_shared_fixture_loader_rejects_weighted_ranges(self):
        with self.assertRaisesRegex(ValueError, "sequence-form runner"):
            load_shared_game(fixture_path=DEFAULT_FIXTURE)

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
