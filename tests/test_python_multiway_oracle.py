"""Independent weighted multiway numerical controls for issue 798."""
from fractions import Fraction
from itertools import permutations, product
import unittest

from pokereval import PokerEval
from multiway_share_oracle import enumerate_shares, pot_units
from multiway_extended_fixture import BOARD as EXTENDED_BOARD, extended_fixture

BOARD = ("3h", "6d", "8c")
POCKETS = (
    (("Qs", "Qc", "6s", "6h"),),
    (("As", "Ah", "7h", "5h"), ("8d", "8s", "2c", "2s")),
    (("As", "Ks", "Jd", "Td"), ("Ad", "Kc", "9h", "7s")),
)


def fixture(size):
    return [[(h[:size], i + 1) for i, h in enumerate(seat)] for seat in POCKETS]


def native_ranges(ranges):
    return [["".join(h) + "{" + str(w) + "}" for h, w in seat] for seat in ranges]


class MultiwayOracle(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()

    def compare_native(self, game, ranges, board, dead=()):
        expected, evidence = enumerate_shares(ranges, board, game, dead)
        args = dict(board_card_strings=list(board), dead_card_strings=list(dead),
                    num_board_cards_to_deal=5 - len(board))
        native = self.pe.calculate_range_equity(game, native_ranges(ranges), **args)
        multi = self.pe.calculate_multiway_equity(game, native_ranges(ranges),
                                                  [100.] * len(ranges), **args)
        for i, share in enumerate(expected):
            self.assertAlmostEqual(native["eval"][i]["ev"], float(share), places=8)
            self.assertAlmostEqual(multi["players"][i]["equity"], float(share), places=8)
        return expected, evidence

    def test_published_flop_controls(self):
        cases = (("holdem", 2, (Fraction(27, 301), Fraction(1095, 1204), Fraction(1, 1204)), 903),
                 ("omaha", 4, (Fraction(599, 2664), Fraction(319, 592), Fraction(1259, 5328)), 666))
        for game, size, expected, runouts in cases:
            with self.subTest(game=game):
                actual, evidence = self.compare_native(game, fixture(size), BOARD)
                self.assertEqual(tuple(actual), expected)
                self.assertEqual([x["weight"] for x in evidence], ["2", "2", "4"])
                self.assertEqual([x["runouts"] for x in evidence], [runouts] * 3)
                self.assertEqual(sum(actual), 1)

    def test_sampling_multiple_seeds(self):
        for game, size in (("holdem", 2), ("omaha", 4)):
            ranges = fixture(size)
            expected, _ = enumerate_shares(ranges, BOARD, game)
            for seed in (89, 177, 7351):
                with self.subTest(game=game, seed=seed):
                    options = dict(board_card_strings=list(BOARD), num_board_cards_to_deal=2,
                                   use_montecarlo=True, iterations=40000, seed=seed)
                    result = self.pe.calculate_range_equity(game, native_ranges(ranges), **options)
                    repeat = self.pe.calculate_range_equity(game, native_ranges(ranges), **options)
                    self.assertEqual(result, repeat)
                    multi = self.pe.calculate_multiway_equity(
                        game, native_ranges(ranges), [100.] * len(ranges), **options)
                    self.assertEqual(multi, self.pe.calculate_multiway_equity(
                        game, native_ranges(ranges), [100.] * len(ranges), **options))
                    # Conservative fixed bound for 40k requested board samples.
                    for i, share in enumerate(expected):
                        self.assertAlmostEqual(result["eval"][i]["ev"], float(share), delta=.025)
                        self.assertAlmostEqual(multi["players"][i]["equity"], float(share), delta=.025)

    def test_direct_each_legal_assignment(self):
        for game, size in (("holdem", 2), ("omaha", 4)):
            for assignment in product(*fixture(size)):
                hands = [h for h, _ in assignment]
                if len(set(sum(hands, ()))) != sum(map(len, hands)):
                    continue
                expected, evidence = enumerate_shares([[(h, 1)] for h in hands], BOARD, game)
                result = self.pe.poker_eval(game=game, pockets=[list(h) for h in hands],
                                            board=list(BOARD) + ["__"] * (5 - len(BOARD)))
                self.assertEqual(result["info"][0], evidence[0]["runouts"])
                for i, share in enumerate(expected):
                    self.assertAlmostEqual(result["eval"][i]["ev"] / 1000, float(share), delta=.0011)

    def test_blockers_permutations_and_rescaling(self):
        board = ("2c", "3d", "8h", "Ks", "Kd")
        ranges = [[(("Kh", "4c", "Qs", "Js"), 2), (("Ad", "Ah", "7s", "7d"), 1)],
                  [(("8c", "8s", "9c", "9s"), 3), (("Ad", "Ac", "6c", "6d"), 2)],
                  [(("As", "5s", "Tc", "Th"), 1), (("Qd", "Qh", "Jd", "Jc"), 2)],
                  [(("2d", "2h", "4d", "5d"), 1)]]
        expected, _ = self.compare_native("omaha", ranges, board, ("6h",))
        for order in permutations(range(4)):
            permuted = [[(h, w * (i + 2)) for h, w in ranges[i]] for i in order]
            actual, _ = self.compare_native("omaha", permuted, board, ("6h",))
            self.assertEqual(actual, [expected[i] for i in order])
        self.compare_native("omaha", list(reversed(ranges)), board, ("6h",))

    def test_extended_weighted_matrix(self):
        for game, size in (("omaha5", 5), ("omaha6", 6), ("omaha85", 5), ("omaha86", 6)):
            for players in (2, 3, 4):
                with self.subTest(game=game, players=players):
                    ranges, dead = extended_fixture(size, players)
                    expected, evidence = self.compare_native(game, ranges, EXTENDED_BOARD, dead)
                    self.assertEqual(sum(expected), 1)
                    self.assertTrue(all(item["runouts"] > 0 for item in evidence))

    def test_no_joint_support_and_invalid_inputs(self):
        hand = ("As", "Ks", "Qd", "Jc")
        for ranges in ([[(hand, 1)], [(hand, 1)]], [[(hand, 0)], [(hand, 1)]]):
            with self.assertRaises(ValueError):
                enumerate_shares(ranges, BOARD, "omaha")
        with self.assertRaises(ValueError):
            enumerate_shares([[(hand, -1)], [(hand, 1)]], BOARD, "omaha")
        with self.assertRaises(ValueError):
            self.pe.calculate_range_equity("omaha", [["AsKsQdJc", "AsKsQdJc"], ["AhKhQsJs"]],
                                            board_card_strings=list(BOARD))
        with self.assertRaises(ValueError):
            self.pe.calculate_range_equity("omaha", [["AsKsQdJc{0}"], ["AhKhQsJs"]],
                                            board_card_strings=list(BOARD))
        blocked = [["AsKsQdJc"], ["AsKsQdJc"]]
        result = self.pe.calculate_range_equity("omaha", blocked, board_card_strings=list(BOARD),
                                                num_board_cards_to_deal=2)
        multi = self.pe.calculate_multiway_equity("omaha", blocked, [100., 100.],
                                                   board_card_strings=list(BOARD),
                                                   num_board_cards_to_deal=2)
        self.assertEqual(result["info"][0], 0)
        self.assertEqual(multi["matchups"], 0)

    def test_mutations_are_detected(self):
        ranges = fixture(4)
        correct, evidence = enumerate_shares(ranges, BOARD, "omaha")
        self.assertEqual(len(evidence), 3)  # ignoring the shared ace admits a fourth assignment
        heads_up = []
        for opponent in ranges[1:]:
            share, _ = enumerate_shares([ranges[0], opponent], BOARD, "omaha")
            heads_up.append(share[0])
        self.assertNotEqual(correct[0], sum(heads_up) / 2)
        board = ("2c", "3d", "4h", "Ks", "Kd")
        hands = (("As", "5s", "9c", "9d"), ("Kc", "Kh", "Qc", "Qh"),
                 ("Ad", "5d", "8c", "8d"))
        split, unit = pot_units(hands, board, "omaha8")
        self.assertEqual([Fraction(x, unit) for x in split], [Fraction(1, 4), Fraction(1, 2), Fraction(1, 4)])
        self.assertNotEqual(split, [0, unit, 0])

    def test_hilo_and_extended_reference_controls(self):
        board = ("2c", "3d", "4h", "Ks", "Kd")
        hands = (("As", "5s", "9c", "9d", "7c", "6c"),
                 ("Kc", "Kh", "Qc", "Qh", "Jc", "Jh"),
                 ("Ad", "5d", "8c", "8d", "7h", "6h"))
        for game, size in (("omaha8", 4), ("omaha85", 5), ("omaha86", 6)):
            selected = tuple(h[:size] for h in hands)
            split, unit = pot_units(selected, board, game)
            self.assertEqual([Fraction(x, unit) for x in split],
                             [Fraction(1, 4), Fraction(1, 2), Fraction(1, 4)])
        self.compare_native("omaha8", [[(h[:4], 1)] for h in hands], board)
        for game, size in (("omaha85", 5), ("omaha86", 6)):
            hero = ("9c", "9d", "Js", "Tc", "As", "5s") if size == 6 else (
                "9c", "9d", "Js", "As", "5s")
            villain = hands[1][:size]
            split, unit = pot_units((hero, villain), board, game)
            changed, _ = pot_units((hero[:-1] + ("Qs",), villain), board, game)
            self.assertEqual(split, [unit // 2, unit // 2])
            self.assertEqual(changed, [0, unit])


if __name__ == "__main__":
    unittest.main()
