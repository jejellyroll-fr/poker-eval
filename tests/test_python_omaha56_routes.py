"""Independent checks for explicit PLO5/6 high and eight-or-better routes."""
from itertools import combinations, product
from functools import lru_cache
import unittest

from pokereval import PokerEval
from plo4_blocked_oracle import five

RANKS = "23456789TJQKA"
DECK = tuple(r + s for r in RANKS for s in "cdhs")


@lru_cache(None)
def low5(cards):
    ranks = {1 if c[0] == "A" else RANKS.index(c[0]) + 2 for c in cards}
    return tuple(sorted(ranks, reverse=True)) if len(ranks) == 5 and max(ranks) <= 8 else None


@lru_cache(None)
def hand_value(hand, board):
    candidates = [tuple(h + b) for h in combinations(hand, 2) for b in combinations(board, 3)]
    high = max(five(c) for c in candidates)
    lows = [v for c in candidates if (v := low5(c)) is not None]
    return high, min(lows) if lows else None


def shares(hands, board, hilo):
    values = [hand_value(tuple(h), tuple(board)) for h in hands]
    high = max(v[0] for v in values)
    winners = [i for i, v in enumerate(values) if v[0] == high]
    lows = [v[1] for v in values if v[1] is not None] if hilo else []
    result = [0.] * len(hands)
    for i in winners:
        result[i] += (0.5 if lows else 1.) / len(winners)
    if lows:
        winners = [i for i, v in enumerate(values) if v[1] == min(lows)]
        for i in winners:
            result[i] += 0.5 / len(winners)
    return result


class Omaha56Routes(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()

    def check_routes(self, game, hands, board, expected):
        direct = self.pe.poker_eval(game=game, pockets=[list(h) for h in hands], board=list(board))
        ranges = [["".join(h)] for h in hands]
        ranged = self.pe.calculate_range_equity(game, ranges, board_card_strings=list(board))
        multi = self.pe.calculate_multiway_equity(game, ranges, [100.] * len(hands),
                                                  board_card_strings=list(board))
        for i, share in enumerate(expected):
            self.assertAlmostEqual(direct["eval"][i]["ev"] / 1000, share, delta=.0011)
            self.assertAlmostEqual(ranged["eval"][i]["ev"], share, places=8)
            self.assertAlmostEqual(multi["players"][i]["equity"], share, places=8)

    def test_exact_high_low_and_aliases(self):
        board = ("2c", "3d", "4h", "Ks", "Kd")
        hands = (("As", "5s", "9c", "9d", "7c", "6c"),
                 ("Kc", "Kh", "Qc", "Qh", "Jc", "Jh"),
                 ("Ad", "5d", "8c", "8d", "7h", "6h"))
        for game, n, hilo in (("omaha5", 5, False), ("omaha6", 6, False),
                               ("omaha85", 5, True), ("omaha86", 6, True),
                               ("omaha5_8", 5, True), ("omaha6_8", 6, True),
                               ("o5", 5, False), ("o6", 6, False), ("o86", 6, True)):
            with self.subTest(game=game):
                selected = tuple(h[:n] for h in hands)
                expected = shares(selected, board, hilo)
                self.check_routes(game, selected, board, expected)
                if hilo:
                    self.assertEqual(expected, [.25, .5, .25])

    def test_last_card_changes_low(self):
        board = ("2c", "3d", "4h", "Ks", "Kd")
        for game, hero in (("omaha85", ("9c", "9d", "Js", "As", "5s")),
                           ("omaha86", ("9c", "9d", "Js", "Tc", "As", "5s"))):
            villain = ("Kc", "Kh", "Qc", "Qh", "Jc", "Jh")[:len(hero)]
            self.assertEqual(shares((hero, villain), board, True), [.5, .5])
            self.check_routes(game, (hero, villain), board, [.5, .5])
            changed = hero[:-1] + ("Qs",)
            self.check_routes(game, (changed, villain), board, [0., 1.])

    def test_no_low_and_three_way_high_tie(self):
        board = ("As", "Kd", "Qh", "2c", "3d")
        hands = (("Jc", "Tc", "6c", "7c", "8c", "9c"),
                 ("Jd", "Td", "6d", "7d", "8d", "9d"),
                 ("Jh", "Th", "6h", "7h", "8h", "9h"))
        for game, n in (("omaha85", 5), ("omaha86", 6)):
            selected = tuple(h[:n] for h in hands)
            self.assertEqual(shares(selected, board, True), [1/3] * 3)
            self.check_routes(game, selected, board, [1/3] * 3)

    def test_turn_exact_and_seeded_sampling(self):
        board = ("2c", "3d", "8h", "Ks")
        hands = (("Kh", "4c", "Qs", "Js", "9h", "Kc"),
                 ("8c", "8s", "9c", "9s", "Ts", "4s"))
        dead = ("Ad", "Ah")
        for game, n, hilo in (("omaha5", 5, False), ("omaha6", 6, False),
                               ("omaha85", 5, True), ("omaha86", 6, True)):
            selected = tuple(h[:n] for h in hands)
            remaining = sorted(set(DECK) - set(board) - set(dead) - set(sum(selected, ())))
            expected = [sum(shares(selected, board + (c,), hilo)[i] for c in remaining)
                        / len(remaining) for i in range(2)]
            kwargs = dict(game=game, pockets=[list(h) for h in selected],
                          board=list(board), dead=list(dead))
            exact = self.pe.poker_eval(**kwargs)
            self.assertEqual(exact["info"][0], len(remaining))
            for i, target in enumerate(expected):
                self.assertAlmostEqual(exact["eval"][i]["ev"] / 1000, target, delta=.0011)
            sample = self.pe.poker_eval(**kwargs, iterations=20000, seed=7351)
            self.assertEqual(sample, self.pe.poker_eval(**kwargs, iterations=20000, seed=7351))
            for i, target in enumerate(expected):
                self.assertAlmostEqual(sample["eval"][i]["ev"] / 1000, target, delta=.025)

    def test_weighted_ranges_joint_blockers(self):
        board = ("2c", "3d", "8h", "Ks", "Kd")
        a = (("Kh", "4c", "Qs", "Js", "9h", "Kc"),
             ("Ad", "Ah", "7s", "7d", "3h", "Tc"))
        b = (("8c", "8s", "9c", "9s", "Ts", "4s"),
             ("Ad", "Ac", "6c", "6d", "5h", "Jh"))
        for game, n, hilo in (("omaha5", 5, False), ("omaha6", 6, False),
                               ("omaha85", 5, True), ("omaha86", 6, True)):
            total, expected = 0, [0., 0.]
            for i, j in product(range(2), repeat=2):
                hands = (a[i][:n], b[j][:n])
                if set(hands[0]) & set(hands[1]):
                    continue
                weight = (i + 1) * (j + 1)
                total += weight
                for seat, share in enumerate(shares(hands, board, hilo)):
                    expected[seat] += weight * share
            ranges = [["".join(h[:n]) + "{" + str(i + 1) + "}" for i, h in enumerate(r)]
                      for r in (a, b)]
            r = self.pe.calculate_range_equity(game, ranges, board_card_strings=list(board))
            m = self.pe.calculate_multiway_equity(game, ranges, [100., 100.],
                                                  board_card_strings=list(board))
            for i in range(2):
                self.assertAlmostEqual(r["eval"][i]["ev"], expected[i] / total, places=8)
                self.assertAlmostEqual(m["players"][i]["equity"], expected[i] / total, places=8)

    def test_flop_and_range_sampling(self):
        board = ("2c", "3d", "8h")
        hands = (("Kh", "4c", "Qs", "Js", "9h", "Kc"),
                 ("8c", "8s", "9c", "9s", "Ts", "4s"))
        for game, n, hilo in (("omaha5", 5, False), ("omaha86", 6, True)):
            selected = tuple(h[:n] for h in hands)
            runouts = ("Ks", "Kd", "Ad", "Ah", "5s", "6d", "7c", "Tc")
            dead = sorted(set(DECK) - set(board) - set(sum(selected, ())) - set(runouts))
            expected = [sum(shares(selected, board + runout, hilo)[i]
                            for runout in combinations(runouts, 2)) / 28 for i in range(2)]
            direct = self.pe.poker_eval(game=game, pockets=[list(h) for h in selected],
                                        board=list(board), dead=dead)
            self.assertEqual(direct["info"][0], 28)
            for i in range(2):
                self.assertAlmostEqual(direct["eval"][i]["ev"] / 1000, expected[i], delta=.0011)
            ranges = [["".join(h)] for h in selected]
            options = dict(board_card_strings=list(board), dead_card_strings=dead,
                           num_board_cards_to_deal=2)
            exact = self.pe.calculate_range_equity(game, ranges, **options)
            sampled = self.pe.calculate_range_equity(game, ranges, **options, use_montecarlo=True,
                                                     iterations=10000, seed=7351)
            self.assertEqual(sampled, self.pe.calculate_range_equity(
                game, ranges, **options, use_montecarlo=True, iterations=10000, seed=7351))
            for i in range(2):
                self.assertAlmostEqual(exact["eval"][i]["ev"], expected[i], places=8)
                self.assertAlmostEqual(sampled["eval"][i]["ev"], expected[i], delta=.035)

    def test_side_pot(self):
        board = ("2c", "3d", "4h", "Ks", "Kd")
        hands = (("As", "5s", "9c", "9d", "7c", "6c"),
                 ("Kc", "Kh", "Qc", "Qh", "Jc", "Jh"),
                 ("Ad", "5d", "8c", "8d", "7h", "6h"))
        for game, n, hilo in (("omaha5", 5, False), ("omaha6", 6, False),
                               ("omaha85", 5, True), ("omaha86", 6, True)):
            selected = tuple(h[:n] for h in hands)
            main = shares(selected, board, hilo)
            side = shares(selected[1:], board, hilo)
            expected = [300 * main[i] + (200 * side[i - 1] if i else 0) for i in range(3)]
            result = self.pe.calculate_multiway_equity(
                game, [["".join(h)] for h in selected], [100., 200., 200.],
                board_card_strings=list(board))
            for i, ev in enumerate(expected):
                self.assertAlmostEqual(result["players"][i]["ev"], ev, places=7)

    def test_joint_weighted_flop_matrix(self):
        board = ("2c", "3d", "4h")
        runouts = ("Ks", "Kd", "5c", "8s", "7d")
        pockets = (
            (("As", "5s", "9c", "9d", "7c", "6c"), ("Ah", "6h", "Td", "Jh", "8d", "7s")),
            (("Kc", "Kh", "Qc", "Qh", "Jc", "Js"), ("As", "Ts", "9s", "8h", "6d", "5h")),
            (("Ad", "5d", "8c", "8d", "7h", "6s"), ("Ac", "4c", "Tc", "Th", "Qd", "Jd")),
            (("2d", "2h", "3c", "3h", "4d", "4s"),),
        )
        for game, n, hilo in (("omaha5", 5, False), ("omaha6", 6, False),
                               ("omaha85", 5, True), ("omaha86", 6, True)):
            for players in (3, 4):
                with self.subTest(game=game, players=players):
                    ranges = [[(h[:n], i + 1) for i, h in enumerate(seat)]
                              for seat in pockets[:players]]
                    used = set(board + runouts) | {c for seat in ranges for h, _ in seat for c in h}
                    dead = sorted(set(DECK) - used)
                    expected, mass = [0.] * players, 0
                    for assignment in product(*ranges):
                        hands = tuple(h for h, _ in assignment)
                        if len(set(sum(hands, ()))) != n * players:
                            continue
                        weight = 1
                        for _, w in assignment:
                            weight *= w
                        remaining = sorted(set(DECK) - set(board) - set(dead) - set(sum(hands, ())))
                        boards = list(combinations(remaining, 2))
                        for extra in boards:
                            for i, share in enumerate(shares(hands, board + extra, hilo)):
                                expected[i] += weight * share / len(boards)
                        mass += weight
                    expected = [v / mass for v in expected]
                    definitions = [["".join(h) + "{" + str(w) + "}" for h, w in seat]
                                   for seat in ranges]
                    options = dict(board_card_strings=list(board), dead_card_strings=dead,
                                   num_board_cards_to_deal=2)
                    exact = self.pe.calculate_range_equity(game, definitions, **options)
                    multi = self.pe.calculate_multiway_equity(game, definitions, [100.] * players, **options)
                    for i, target in enumerate(expected):
                        self.assertAlmostEqual(exact["eval"][i]["ev"], target, places=8)
                        self.assertAlmostEqual(multi["players"][i]["equity"], target, places=8)
                    for seed in (89, 177, 7351):
                        sampled = self.pe.calculate_range_equity(
                            game, definitions, **options, use_montecarlo=True, iterations=40000, seed=seed)
                        sampled_multi = self.pe.calculate_multiway_equity(
                            game, definitions, [100.] * players, **options,
                            use_montecarlo=True, iterations=40000, seed=seed)
                        for i, target in enumerate(expected):
                            self.assertAlmostEqual(sampled["eval"][i]["ev"], target, delta=.025)
                            self.assertAlmostEqual(sampled_multi["players"][i]["equity"], target, delta=.025)

    def test_invalid_sizes_duplicates_and_legacy(self):
        for game, n in (("omaha5", 5), ("omaha86", 6)):
            hand = list(DECK[:n])
            for bad in (hand[:-1], hand + ["As"], hand[:-1] + [hand[0]]):
                with self.assertRaises(ValueError):
                    self.pe.poker_eval(game=game, pockets=[bad], board=["As", "Kd", "Qh"])
            with self.assertRaises(ValueError):
                self.pe.poker_eval(game=game, pockets=[hand], board=[hand[0], "As", "Kd"])
            with self.assertRaises(ValueError):
                self.pe.calculate_range_equity(game, [["AsKdQhJc"]], board_card_strings=[])
        self.assertEqual(self.pe.poker_eval(game="holdem", pockets=[["As", "Ad"], ["Kc", "Ks"]],
                                             board=["2c", "3d", "8h", "9s", "Tc"])["eval"][0]["ev"], 1000)


if __name__ == "__main__":
    unittest.main()
