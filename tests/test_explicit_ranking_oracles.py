"""Independent rule references for explicit low rankings (#757).

These keys are ordered best first and do not use native scores.  In particular,
A-5 ignores straights and flushes and Badugi selects a distinct rank and suit.
"""
import itertools
import json
from collections import Counter
import os
import random
import sys
import unittest

try:
    from pokereval import PokerEval
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bindings", "python"))
    from pokereval import PokerEval

RANKS = "A23456789TJQK"
SUITS = "cdhs"
DECK = tuple(r + s for r in RANKS for s in SUITS)


def a5_key(cards):
    """Five-card ace-to-five key, lowest first. Ranks range from 1 to 13."""
    counts = Counter(RANKS.index(c[0]) + 1 for c in cards)
    groups = sorted(((n, r) for r, n in counts.items()), reverse=True)
    shape = tuple(n for n, _ in groups)
    category = {(1, 1, 1, 1, 1): 0, (2, 1, 1, 1): 1,
                (2, 2, 1): 2, (3, 1, 1): 3, (3, 2): 4, (4, 1): 5}[shape]
    return category, tuple(r for _, r in groups)


def qualifies_eight(cards):
    ranks = {RANKS.index(c[0]) + 1 for c in cards}
    return len(ranks) == 5 and max(ranks) <= 8


def best_a5(cards):
    return min(a5_key(h) for h in itertools.combinations(cards, 5))


def badugi_key(cards):
    """Most distinct ranks/suits, then smallest descending rank tuple."""
    for size in range(min(4, len(cards)), 0, -1):
        keys = [tuple(sorted((RANKS.index(c[0]) + 1 for c in h), reverse=True))
                for h in itertools.combinations(cards, size)
                if len({c[0] for c in h}) == size and len({c[1] for c in h}) == size]
        if keys:
            return -size, min(keys)
    raise ValueError("empty hand")


def short_five_key(cards, trips_first):
    """Independent 36-card high ranking, ordered strongest first."""
    ranks = sorted(("23456789TJQKA".index(c[0]) + 2 for c in cards), reverse=True)
    counts = Counter(ranks)
    groups = sorted(((n, r) for r, n in counts.items()), reverse=True)
    flush = len({c[1] for c in cards}) == 1
    straight = 0
    if len(counts) == 5:
        if ranks[0] - ranks[-1] == 4:
            straight = ranks[0]
        elif ranks == [14, 9, 8, 7, 6]:
            straight = 9
    if flush and straight:
        return (8, straight)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if flush:
        return (6, *ranks)
    if groups[0][0] == 3 and groups[1][0] == 2:
        return (5, groups[0][1], groups[1][1])
    if groups[0][0] == 3:
        return (4 if trips_first else 3, groups[0][1],
                *sorted((r for r in counts if r != groups[0][1]), reverse=True))
    if straight:
        return (3 if trips_first else 4, straight)
    if groups[0][0] == 2:
        return (2 if groups[1][0] == 2 else 1, *(r for _, r in groups))
    return (0, *ranks)


def short_runout_counts(hero, villain, flop, trips_first):
    used = hero + villain + flop
    deck = [r + s for r in "6789TJQKA" for s in SUITS]
    if len(set(used)) != len(used) or not set(used) <= set(deck):
        raise ValueError("invalid Short Deck deal")
    counts = [0, 0, 0]
    for runout in itertools.combinations((c for c in deck if c not in used), 2):
        def best(hole):
            return max(short_five_key(five, trips_first)
                       for five in itertools.combinations(hole + flop + list(runout), 5))
        a, b = best(hero), best(villain)
        counts[0 if a > b else 1 if a == b else 2] += 1
    return counts


def combinatorial_a5_counts():
    # Choose ranks, suits and, for repeated ranks, their multiplicities.
    from math import comb
    return (comb(13, 5) * 4**5,
            13 * comb(4, 2) * comb(12, 3) * 4**3,
            comb(13, 2) * comb(4, 2)**2 * 11 * 4,
            13 * comb(4, 3) * comb(12, 2) * 4**2,
            13 * comb(4, 3) * 12 * comb(4, 2),
            13 * 12 * 4)


def decode_card(card):
    """Decode the documented numeric card representation."""
    return "23456789TJQKA"[card % 13] + "hdcs"[card // 13]


def check_order(test, scores):
    # Equal reference keys must have equal values, and every adjacent distinct
    # reference key must be ordered in the same direction by the engine.
    ordered = sorted(scores.items())
    for (a, x), (b, y) in zip(ordered, ordered[1:]):
        test.assertLess(x, y, (a, x, b, y))


def record_score(test, scores, key, value, hand):
    if key in scores:
        test.assertEqual(scores[key], value, hand)
    else:
        scores[key] = value


class ReferenceCounts(unittest.TestCase):
    def test_short_deck_consumer_vectors(self):
        path = os.path.join(os.path.dirname(__file__), "fixtures", "wave1-ranking-v1.json")
        with open(path, encoding="utf-8") as source:
            vectors = json.load(source)
        for case in vectors["short_deck"]:
            for profile, trips_first in (("straight_first", False), ("trips_first", True)):
                counts = short_runout_counts(case["hero"].split(), case["villain"].split(),
                                             case["flop"].split(), trips_first)
                self.assertEqual(sum(counts), case["runouts"])
                self.assertEqual(counts, case[profile], (case["hero"], profile))

    def test_a5_and_eight_qualifier_exhaustive(self):
        # C(8,5)*4**5 independently counts qualifying rank/suit choices.
        from math import comb
        expected = combinatorial_a5_counts()
        self.assertEqual(expected, (1317888, 1098240, 123552, 54912, 3744, 624))
        counts = [0] * 6
        qualified = total = 0
        for hand in itertools.combinations(DECK, 5):
            counts[a5_key(hand)[0]] += 1
            qualified += qualifies_eight(hand)
            total += 1
        self.assertEqual(total, comb(52, 5))
        self.assertEqual(tuple(counts), expected)
        self.assertEqual(qualified, comb(8, 5) * 4**5)

    def test_badugi_exhaustive(self):
        counts = Counter(-badugi_key(hand)[0] for hand in itertools.combinations(DECK, 4))
        self.assertEqual(counts, {4: 17160, 3: 154440, 2: 96252, 1: 2873})
        self.assertEqual(sum(counts.values()), 270725)

    def test_reference_boundaries(self):
        self.assertEqual(a5_key("As 2d 3c 4h 5s".split()), (0, (5, 4, 3, 2, 1)))
        self.assertLess(a5_key("9c 8d 6h 3s 2c".split()), a5_key("As 2d 3c 3h 4s".split()))
        self.assertFalse(qualifies_eight("9c 8d 6h 3s 2c".split()))
        self.assertTrue(qualifies_eight("8c 7d 6h 3s Ac".split()))
        self.assertEqual(badugi_key("6d 6s 9h 7s".split()), (-3, (9, 7, 6)))
        self.assertEqual(badugi_key("Ah As Ad Ac".split()), (-1, (1,)))
        self.assertEqual(badugi_key("2h 2s 3s Kh".split()), (-2, (3, 2)))
        self.assertEqual(best_a5("2s 3h 4d 5c 6s 8h 9d".split()), (0, (6, 5, 4, 3, 2)))


class ExplicitRankingTest(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()

    def test_native_a5_and_eight_exhaustive(self):
        from math import comb
        scores = {}
        qualified = total = 0
        for hand in itertools.combinations(DECK, 5):
            key = a5_key(hand)
            result = self.pe.rank("a5", hand)
            self.assertEqual(result["status"], "evaluated", hand)
            self.assertEqual(result["direction"], "lower", hand)
            record_score(self, scores, key, result["value"], hand)
            low = self.pe.rank("low_8", hand)
            if key[0] == 0 and key[1][0] <= 8:
                self.assertEqual(low["status"], "evaluated", hand)
                self.assertEqual(low["value"], result["value"], hand)
                qualified += 1
            else:
                self.assertEqual(low["status"], "unqualified", hand)
                self.assertIsNone(low["value"], hand)
            total += 1
        self.assertEqual((total, qualified), (comb(52, 5), comb(8, 5) * 4**5))
        check_order(self, scores)

    def test_native_badugi_exhaustive(self):
        scores = {}
        counts = Counter()
        for hand in itertools.combinations(DECK, 4):
            key = badugi_key(hand)
            result = self.pe.rank("badugi", hand)
            self.assertEqual(result["status"], "evaluated", hand)
            self.assertEqual(result["direction"], "lower", hand)
            selected = tuple(map(decode_card, result["cards"]))
            self.assertTrue(set(selected) <= set(hand), (hand, selected))
            self.assertEqual(len(selected), -key[0], (hand, selected))
            self.assertEqual(badugi_key(selected), key, (hand, selected))
            counts[len(selected)] += 1
            record_score(self, scores, key, result["value"], hand)
        self.assertEqual(counts, {4: 17160, 3: 154440, 2: 96252, 1: 2873})
        check_order(self, scores)

    def test_best_five_razz_and_legacy(self):
        cases = [
            "9c 8d 6h 3s 2c",
            "As 2d 3c 4h 5s",
            "8c 7d 6h 3s Ac",
            "As Ad 2c 3h 4s",
            "2s 3h 4d 5c 6s 8h",
            "2s 3h 4d 5c 6s 8h 9d",
            "Ah As 3d 3c 4h 4c Ks",
        ]
        for text in cases:
            hand = text.split()
            expected = best_a5(hand)
            for rule in ("a5", "razz"):
                with self.subTest(hand=hand, rule=rule):
                    result = self.pe.rank(rule, hand)
                    self.assertEqual(result["status"], "evaluated")
                    selected = tuple(map(decode_card, result["cards"]))
                    self.assertEqual(len(selected), 5)
                    self.assertTrue(set(selected) <= set(hand))
                    self.assertEqual(a5_key(selected), expected)
        nine = "9c 8d 6h 3s 2c".split()
        wheel = "As 2d 3c 4h 5s".split()
        self.assertEqual(self.pe.rank("low_8", nine)["status"], "unqualified")
        self.assertEqual(self.pe.rank("low_8", wheel)["status"], "evaluated")
        self.assertEqual(self.pe.best("low", nine, [])[1], ["Nothing"])
        self.assertEqual(self.pe.best("low", wheel, [])[1][0], "NoPair")
        self.assertEqual(self.pe.best("hi", wheel, [])[1][0], "Straight")

    def test_winners_match_references_and_ties(self):
        for game, hands, reference in (
            ("lowball", ["9c 8d 6h 3s 2c", "As 2d 3c 4h 5s"], a5_key),
            ("razz", ["2s 3h 4d 5c 6s 8h 9d", "As 2h 4c 5d 7s Kh Qc"], best_a5),
            ("badugi", ["6d 6s 9h 7s", "Jd 3s 5h 5c"], badugi_key),
            ("badugi", ["Ah As Ad Ac", "2h 3h 4h 5h"], badugi_key),
        ):
            hands = [h.split() for h in hands]
            for ordered in (hands, hands[::-1]):
                keys = [reference(h) for h in ordered]
                expected = [i for i, key in enumerate(keys) if key == min(keys)]
                with self.subTest(game=game, hands=ordered):
                    winners = self.pe.winners(game=game, pockets=ordered, board=[])
                    self.assertEqual(sorted(winners["low"]), expected)
                    equity = self.pe.poker_eval(game=game, pockets=ordered, board=[])
                    self.assertEqual(len(equity), len(ordered))

    def test_omaha_eight_qualifier(self):
        board = "2c 3d 7h".split()
        no_low = self.pe.rank("low_8", "9c 8d Ks Qs".split(), board)
        low = self.pe.rank("low_8", "8c 6d Ks Qs".split(), board)
        self.assertEqual(no_low["status"], "unqualified")
        self.assertEqual(low["status"], "evaluated")
        selected = set(map(decode_card, low["cards"]))
        self.assertEqual(selected, set("8c 6d 2c 3d 7h".split()))

    def test_explicit_27_best_five(self):
        from test_python_draw_oracles import best_lowball_27_key

        cases = (
            "As 2d 3c 4h 5s",
            "As 2s 3s 4s 5s",
            "Kc Kd 3h 4s 6s",
            "As 2d 3c 4h 5s 6d 7c",
            "2s 3s 4s 5s 6s Kd Qh",
        )
        for rule in ("low_27", "razz_27"):
            results = []
            for case in cases:
                hand = case.split()
                result = self.pe.rank(rule, hand)
                self.assertEqual(result["status"], "evaluated", case)
                selected = tuple(map(decode_card, result["cards"]))
                self.assertEqual(len(selected), 5, case)
                self.assertTrue(set(selected) <= set(hand), case)
                key = best_lowball_27_key(hand)
                self.assertEqual(best_lowball_27_key(selected), key, case)
                results.append((key, result["value"]))
            for a, b in itertools.combinations(results, 2):
                self.assertEqual((a[0] > b[0]) - (a[0] < b[0]),
                                 (a[1] > b[1]) - (a[1] < b[1]))

    def test_versioned_consumer_vectors(self):
        from test_python_draw_oracles import best_lowball_27_key

        path = os.path.join(os.path.dirname(__file__), "fixtures", "wave1-ranking-v1.json")
        with open(path, encoding="utf-8") as source:
            vectors = json.load(source)
        self.assertEqual(vectors["version"], 1)
        for case in vectors["ranking"]:
            keys, values = [], []
            rule = case["rule"]
            dealt = [card for hand in case["hands"] for card in hand.split()]
            self.assertEqual(len(dealt), len(set(dealt)), case)
            for hand in case["hands"]:
                cards = hand.split()
                if rule in ("low_27", "razz_27"):
                    key = best_lowball_27_key(cards)
                elif rule == "badugi":
                    key = badugi_key(cards)
                else:
                    key = best_a5(cards)
                    if rule == "low_8" and not qualifies_eight(cards):
                        key = None
                keys.append(key)
                result = self.pe.rank(rule, cards)
                self.assertEqual(result["status"], "unqualified" if key is None else "evaluated")
                values.append(result["value"])
            self.assertEqual(json.loads(json.dumps(keys)), case["rank_keys"])
            best = min(key for key in keys if key is not None)
            winners = [i for i, key in enumerate(keys) if key == best]
            for i, share in enumerate(case["shares"]):
                self.assertEqual(share, {"numerator": int(i in winners), "denominator": len(winners)})
            for i, j in itertools.combinations(range(len(keys)), 2):
                if keys[i] is not None and keys[j] is not None:
                    self.assertEqual((keys[i] > keys[j]) - (keys[i] < keys[j]),
                                     (values[i] > values[j]) - (values[i] < values[j]))

    def test_invalid_and_unsupported(self):
        hand = "As 2d 3c 4h 5s".split()
        self.assertEqual(self.pe.rank("a5", hand[:4])["status"], "insufficient_cards")
        for invalid in (hand + ["As"], ["__"] + hand[1:], hand + ["6c", "7c", "8c"],
                        ["éS"] + hand[1:], ["\ud800s"] + hand[1:]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.pe.rank("a5", invalid)
        with self.assertRaises(ValueError):
            self.pe.rank("a5", hand, ["6c"])
        with self.assertRaises(NotImplementedError):
            self.pe.rank("dramaha", hand)
        with self.assertRaises(NotImplementedError):
            self.pe.rank("a5", hand, version=999)
        with self.assertRaises(TypeError):
            self.pe.rank("a5", None)
        caps = self.pe.ranking_capabilities()
        self.assertEqual(caps["version"], 1)
        self.assertTrue(caps["rules"]["badugi"]["operations"]["rank"])
        self.assertTrue(caps["rules"]["badugi"]["operations"]["exact_equity"])
        self.assertFalse(caps["rules"]["razz_27"]["operations"]["exact_equity"])
        self.assertFalse(caps["rules"]["razz_27"]["operations"]["winners"])
        for rule in ("high", "low_8"):
            self.assertEqual(caps["rules"][rule]["omaha_cards"],
                             {"hand_cards": (4, 6), "board_cards": (3, 5)})
        self.assertIsNone(caps["rules"]["razz_27"]["omaha_cards"])
        for operation in (self.pe.winners, self.pe.poker_eval):
            with self.subTest(operation=operation), self.assertRaises(RuntimeError):
                operation(game="razz_27", pockets=[hand], board=[])


if __name__ == "__main__":
    unittest.main()
