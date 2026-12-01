"""Independent checks for bounded PLO4/PLO5/PLO6 chance and showdown."""

import unittest
from pathlib import Path

from plo_reference import (
    enumerate_weighted_plo_showdowns,
    load_weighted_plo_fixture,
    omaha_high_rank,
)


class OmahaHighReferenceTests(unittest.TestCase):
    def test_omaha_uses_exactly_two_private_cards_and_three_board_cards(self):
        board = ["As", "Ks", "Qs", "Js", "Ts"]
        hero = ["9s", "8s", "2c", "3c"]
        opponent = ["2d", "3d", "4h", "5h"]
        self.assertEqual(omaha_high_rank(hero, board), (8, 12))
        self.assertGreater(omaha_high_rank(hero, board),
                           omaha_high_rank(opponent, board))

    def test_equal_omaha_hands_tie_without_using_board_as_a_hand(self):
        board = ["2c", "3d", "4h", "8s", "9c"]
        player_0 = ["As", "Kd", "Qc", "Jh"]
        player_1 = ["Ad", "Ks", "Qd", "Jc"]
        self.assertEqual(omaha_high_rank(player_0, board),
                         omaha_high_rank(player_1, board))

    def test_turn_enumerates_only_legal_rivers_and_normalizes_chance(self):
        board = ["2c", "3d", "4h", "8s"]
        ranges = [
            [{"cards": ["As", "Ad", "Kc", "Qc"], "weight": 1.0},
             {"cards": ["Ah", "Ac", "Kd", "Qd"], "weight": 0.5}],
            [{"cards": ["Ks", "Kd", "Js", "Th"], "weight": 1.0},
             {"cards": ["As", "5d", "6h", "7h"], "weight": 2.0}],
        ]
        report = enumerate_weighted_plo_showdowns(board, ranges)
        self.assertEqual(report["compatible_hand_pairs"], 2)
        self.assertEqual(report["terminal_deals"], 2 * 40)
        self.assertAlmostEqual(report["probability_sum"], 1.0)
        self.assertAlmostEqual(sum(x["probability"] for x in report["outcomes"]
                                   if x["player_0_cards"] == tuple(ranges[0][0]["cards"])),
                               0.5)
        self.assertTrue(all(x["river"] not in board for x in report["outcomes"]))

    def test_river_supports_four_five_and_six_card_asymmetric_ranges(self):
        board = ["2c", "3d", "4h", "8s", "9c"]
        player_0_cards = ["As", "Ad", "Kc", "Qc", "Jh", "Td"]
        player_1_cards = ["Ks", "Kd", "Js", "Th", "7c", "6c"]
        for hole_count in (4, 5, 6):
            with self.subTest(hole_count=hole_count):
                ranges = [
                    [{"cards": player_0_cards[:hole_count], "weight": 0.75}],
                    [{"cards": player_1_cards[:hole_count], "weight": 1.25}],
                ]
                report = enumerate_weighted_plo_showdowns(board, ranges)
                self.assertEqual(report["hole_card_count"], hole_count)
                self.assertEqual(report["compatible_hand_pairs"], 1)
                self.assertEqual(report["terminal_deals"], 1)
                self.assertAlmostEqual(report["probability_sum"], 1.0)

    def test_turn_supports_four_five_and_six_card_ranges(self):
        board = ["2c", "3d", "4h", "8s"]
        player_0_cards = ["As", "Ad", "Kc", "Qc", "Jh", "Td"]
        player_1_cards = ["Ks", "Kd", "Js", "Th", "7c", "6c"]
        for hole_count in (4, 5, 6):
            with self.subTest(hole_count=hole_count):
                ranges = [
                    [{"cards": player_0_cards[:hole_count], "weight": 0.75}],
                    [{"cards": player_1_cards[:hole_count], "weight": 1.25}],
                ]
                report = enumerate_weighted_plo_showdowns(board, ranges)
                self.assertEqual(report["hole_card_count"], hole_count)
                self.assertEqual(report["compatible_hand_pairs"], 1)
                self.assertEqual(report["terminal_deals"], 52 - 4 - 2 * hole_count)
                self.assertAlmostEqual(report["probability_sum"], 1.0)

    def test_invalid_or_incompatible_ranges_are_rejected(self):
        board = ["2c", "3d", "4h", "8s", "9c"]
        with self.assertRaisesRegex(ValueError, "duplicate cards"):
            omaha_high_rank(["As", "As", "Kc", "Qc"], board)
        with self.assertRaisesRegex(ValueError, "no compatible"):
            enumerate_weighted_plo_showdowns(board, [
                [{"cards": ["As", "Ad", "Kc", "Qc"], "weight": 1.0}],
                [{"cards": ["As", "Ad", "Kc", "Qc"], "weight": 1.0}],
            ])

    def test_extreme_finite_weights_normalize_without_overflow_or_underflow(self):
        board = ["2c", "3d", "4h", "8s", "9c"]
        for weight in (1e-200, 1e200):
            with self.subTest(weight=weight):
                ranges = [
                    [{"cards": ["As", "Ad", "Kc", "Qc"], "weight": weight}],
                    [{"cards": ["Ks", "Kd", "Js", "Th"], "weight": weight}],
                ]
                report = enumerate_weighted_plo_showdowns(board, ranges)
                self.assertEqual(report["compatible_hand_pairs"], 1)
                self.assertEqual(report["terminal_deals"], 1)
                self.assertAlmostEqual(report["probability_sum"], 1.0)
                self.assertAlmostEqual(report["outcomes"][0]["probability"], 1.0)

    def test_versioned_fixtures_cover_plo4_5_6_turn_and_river(self):
        fixtures = Path(__file__).parent / "fixtures"
        for hole_count in (4, 5, 6):
            with self.subTest(hole_count=hole_count):
                path = fixtures / "weighted_plo{}_showdown_v1.json".format(hole_count)
                report = load_weighted_plo_fixture(path)
                self.assertEqual(report["fixture_id"],
                                 "weighted_plo{}_showdown_v1".format(hole_count))
                self.assertEqual(len(report["fixture_sha256"]), 64)
                self.assertEqual(report["hole_card_count"], hole_count)
                scenarios = {scenario["street"]: scenario
                             for scenario in report["scenarios"]}
                self.assertEqual(set(scenarios), {"turn", "river"})
                self.assertEqual(scenarios["turn"]["compatible_hand_pairs"], 3)
                self.assertEqual(scenarios["turn"]["terminal_deals"],
                                 3 * (52 - 4 - 2 * hole_count))
                self.assertEqual(scenarios["river"]["compatible_hand_pairs"], 3)
                self.assertTrue(any(
                    outcome["player_0_rank"] == outcome["player_1_rank"]
                    for outcome in scenarios["river"]["outcomes"]))
                self.assertAlmostEqual(scenarios["turn"]["probability_sum"], 1.0)
                self.assertAlmostEqual(scenarios["river"]["probability_sum"], 1.0)


if __name__ == "__main__":
    unittest.main()
