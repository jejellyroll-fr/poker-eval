"""Draw games checked against independent references written from the rules (#534).

The Python binding routes badugi, A-5 lowball and 2-7 lowball to the core
evaluators.  Each reference below is a few lines of Python built from the
game's definition, sharing nothing with the C code, so a disagreement points at
one of the two.

* ``lowball`` (A-5): ace low, straights and flushes ignored, a pair is worse
  than any unpaired hand;
* ``lowball27``: ace high, straights and flushes count against the hand, the
  worst poker hand wins;
* ``badugi``: the most cards of different ranks and different suits wins, then
  the lowest high card, ace low.

The last class compares the binding with an external pure-Python evaluator when
``POKEREVAL_ORACLE`` names its file.  Nothing of that file is kept here, and it
is loaded under another name so it cannot shadow the real ``pokereval``.
"""
import importlib.util
import itertools
import os
import random
import sys
import unittest
from collections import Counter
from functools import lru_cache

try:
    # An installed wheel ships pokereval.py next to the extension.
    import pokereval
except ImportError:
    # A CMake build only has pypokereval on PYTHONPATH; take the wrapper
    # from the source tree.
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "bindings", "python"))
    import pokereval
from pokereval import PokerEval  # noqa: E402

RANKS_ACE_LOW = "A23456789TJQK"
RANKS_ACE_HIGH = "23456789TJQKA"
SUITS = "hdcs"
DEALS = 3000


def deck():
    return [rank + suit for rank in RANKS_ACE_LOW for suit in SUITS]


def deal(rng, pockets, size):
    cards = deck()
    rng.shuffle(cards)
    return [cards[i * size:(i + 1) * size] for i in range(pockets)]


def best_indices(keys):
    """The positions holding the smallest key: lower keys are better hands."""
    top = min(keys)
    return [i for i, key in enumerate(keys) if key == top]


# --- the references --------------------------------------------------------------------------


def ace_low(card):
    return RANKS_ACE_LOW.index(card[0]) + 1


def ace_high(card):
    return RANKS_ACE_HIGH.index(card[0]) + 2


# From no pair to four of a kind: the more of a kind, the worse a low hand.
PAIR_PROFILES = {(1, 1, 1, 1, 1): 0, (2, 1, 1, 1): 1, (2, 2, 1): 2, (3, 1, 1): 3, (3, 2): 4, (4, 1): 5}


def a5_low_key(cards):
    """A-5 lowball: pairs count against the hand, straights and flushes do not."""
    counts = {}
    for card in cards:
        counts[ace_low(card)] = counts.get(ace_low(card), 0) + 1
    profile = tuple(sorted(counts.values(), reverse=True))
    ranks = tuple(sorted(counts, key=lambda rank: (counts[rank], rank), reverse=True))
    return PAIR_PROFILES[profile], ranks


def poker_rank_key(cards):
    """A high-hand rank to compare: category first, then the ranks by weight; higher is better."""
    values = [ace_high(card) for card in cards]
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    ordered = tuple(sorted(counts, key=lambda value: (counts[value], value), reverse=True))
    shape = tuple(sorted(counts.values(), reverse=True))
    flush = len({card[1] for card in cards}) == 1
    distinct = sorted(set(values))
    straight = len(distinct) == 5 and (distinct[-1] - distinct[0] == 4 or distinct == [2, 3, 4, 5, 14])
    top = 5 if distinct == [2, 3, 4, 5, 14] else max(values)
    if straight and flush:
        return 8, (top,)
    if shape == (4, 1):
        return 7, ordered
    if shape == (3, 2):
        return 6, ordered
    if flush:
        return 5, ordered
    if straight:
        return 4, (top,)
    if shape == (3, 1, 1):
        return 3, ordered
    if shape == (2, 2, 1):
        return 2, ordered
    if shape == (2, 1, 1, 1):
        return 1, ordered
    return 0, ordered


def lowball_27_key(cards):
    """Five-card 2-7 key, smallest first. An ace is always fourteen.

    Classify multiplicities and suits directly. In particular A2345 is
    never a straight, even when suited. Within each category the tuple
    lists the ranks that decide ties, in decreasing significance.
    """
    ranks = tuple(sorted((ace_high(card) for card in cards), reverse=True))
    return _low27_rank_key(ranks, len({card[1] for card in cards}) == 1)


@lru_cache(maxsize=None)
def _low27_rank_key(ranks, flush):
    counts = Counter(ranks)
    shape = sorted(counts.values(), reverse=True)
    straight = len(counts) == 5 and ranks[0] - ranks[-1] == 4
    ordered = tuple(sorted(counts, key=lambda rank: (counts[rank], rank), reverse=True))
    if straight and flush:
        return 8, (ranks[0],)
    if shape == [4, 1]:
        return 7, ordered
    if shape == [3, 2]:
        return 6, ordered
    if flush:
        return 5, ordered
    if straight:
        return 4, (ranks[0],)
    if shape == [3, 1, 1]:
        return 3, ordered
    if shape == [2, 2, 1]:
        return 2, ordered
    if shape == [2, 1, 1, 1]:
        return 1, ordered
    return 0, ordered


def best_lowball_27_key(cards):
    """Best five of a five-, six-, or seven-card holding."""
    return min(lowball_27_key(five) for five in itertools.combinations(cards, 5))


class Low27ReferenceTest(unittest.TestCase):
    def test_category_distribution(self):
        # Nine consecutive rank sequences, 23456 through TJQKA. A2345
        # is deliberately absent. Count suit assignments independently.
        from math import comb
        sequences = 13 - 4
        distinct = comb(13, 5) - sequences
        expected = (
            distinct * (4**5 - 4),
            13 * comb(4, 2) * comb(12, 3) * 4**3,
            comb(13, 2) * comb(4, 2)**2 * 11 * 4,
            13 * comb(4, 3) * comb(12, 2) * 4**2,
            sequences * (4**5 - 4),
            distinct * 4,
            13 * comb(4, 3) * 12 * comb(4, 2),
            13 * 12 * 4,
            sequences * 4,
        )
        self.assertEqual(expected, (1303560, 1098240, 123552, 54912, 9180, 5112, 3744, 624, 36))
        counts = [0] * 9
        for five in itertools.combinations(deck(), 5):
            counts[lowball_27_key(five)[0]] += 1
        self.assertEqual(tuple(counts), expected)
        self.assertEqual(sum(counts), 2598960)

    def test_wheel_and_kickers(self):
        wheel = 'As 2d 3c 4h 5s'.split()
        pair = 'Kc Kd 3h 4s 6s'.split()
        suited = 'As 2s 3s 4s 5s'.split()
        self.assertEqual(lowball_27_key(wheel), (0, (14, 5, 4, 3, 2)))
        self.assertEqual(lowball_27_key(suited), (5, (14, 5, 4, 3, 2)))
        self.assertEqual(poker_rank_key(wheel), (4, (5,)))
        self.assertLess(lowball_27_key(wheel), lowball_27_key(pair))
        self.assertGreater(lowball_27_key(suited), lowball_27_key(pair))
        self.assertEqual(lowball_27_key('2c 3d 4h 5s 6c'.split()), (4, (6,)))
        self.assertEqual(lowball_27_key('2s 3s 4s 5s 6s'.split()), (8, (6,)))
        self.assertLess(lowball_27_key('7c 5d 4h 3s 2c'.split()),
                        lowball_27_key('7d 6h 4s 3c 2d'.split()))
        self.assertLess(lowball_27_key('2c 2d 5h 7s 9c'.split()),
                        lowball_27_key('3c 3d 4h 6s 8c'.split()))

    def test_real_binding_against_reference(self):
        pe = PokerEval()
        wheel = 'As 2d 3c 4h 5s'.split()
        pair = 'Kc Kd 3h 4s 6s'.split()
        suited = 'As 2s 3s 4s 5s'.split()
        for game in ('lowball27', 'l27', '27_triple_draw', '27td'):
            for first, other, winner in ((wheel, pair, 0),
                                         (suited, 'Kc Kd 3h 4d 6c'.split(), 1)):
                for hands, seat in (([first, other], winner), ([other, first], 1 - winner)):
                    with self.subTest(game=game, hands=hands):
                        self.assertEqual(pe.winners(game=game, pockets=hands, board=[]), {'low': [seat]})
                        result = pe.poker_eval(game=game, pockets=hands, board=[])
                        self.assertEqual(result['info'][0], 1)
                        self.assertEqual(result['eval'][seat]['winlo'], 1)
        high = pe.winners(game='5draw_std', pockets=[wheel, pair], board=[])
        self.assertEqual(high, {'hi': [0]})

    def test_seeded_rank_comparisons(self):
        # Compare actual winners and equity counters for both routes. A fixed
        # seed makes any failure reproducible. Equal ranks must split.
        pe = PokerEval()
        rng = random.Random(756)
        for _ in range(500):
            hands = deal(rng, 2, 5)
            expected = best_indices([lowball_27_key(hand) for hand in hands])
            for game in ('lowball27', '27_triple_draw'):
                with self.subTest(game=game, hands=hands):
                    self.assertEqual(pe.winners(game=game, pockets=hands, board=[]), {'low': expected})
                    result = pe.poker_eval(game=game, pockets=hands, board=[])
                    self.assertEqual(result['info'][0], 1)
                    for seat in range(2):
                        field = ('tie' if len(expected) == 2 else 'win') if seat in expected else 'lose'
                        self.assertEqual(result['eval'][seat][field + 'lo'], 1)
        tied = ['2h 3d 4c 5s 7h'.split(), '2d 3c 4s 5h 7d'.split()]
        self.assertEqual(lowball_27_key(tied[0]), lowball_27_key(tied[1]))
        for game in ('lowball27', '27_triple_draw'):
            self.assertEqual(pe.winners(game=game, pockets=tied, board=[]), {'low': [0, 1]})

    def test_best_five_reference_and_permutations(self):
        cases = (
            ('As 2d 3c 4h 5s 6d 7c', (0, (7, 5, 4, 3, 2))),
            ('2s 3s 4s 5s 6s Kd Qh', (0, (12, 5, 4, 3, 2))),
            ('2c 2d 2h 3s 3c 3d 4h', (2, (3, 2, 4))),
        )
        for text, expected in cases:
            cards = text.split()
            with self.subTest(cards=cards):
                self.assertEqual(best_lowball_27_key(cards), expected)
                self.assertEqual(best_lowball_27_key(list(reversed(cards))), expected)
                rotated = [card[0] + 'hdcs'[('hdcs'.index(card[1]) + 1) % 4] for card in cards]
                self.assertEqual(best_lowball_27_key(rotated), expected)


def badugi_key(cards):
    """Badugi: most cards of distinct ranks and suits, then the lowest high card first (ace low)."""
    for size in range(len(cards), 0, -1):
        best = None
        for combo in itertools.combinations(cards, size):
            if len({card[1] for card in combo}) == size and len({card[0] for card in combo}) == size:
                key = tuple(sorted((ace_low(card) for card in combo), reverse=True))
                if best is None or key < best:
                    best = key
        if best is not None:
            return -size, best
    return 0, ()


class DrawReferenceTest(unittest.TestCase):
    """Random deals through ``winners``, against the references."""

    def setUp(self):
        self.pe = PokerEval()

    def compare(self, game, size, key, pockets=4, seed=1):
        rng = random.Random(seed)
        wrong = []
        for _ in range(DEALS):
            hands = deal(rng, pockets, size)
            expected = best_indices([key(hand) for hand in hands])
            got = sorted(self.pe.winners(game=game, pockets=hands, board=[])["low"])
            if got != expected:
                wrong.append((hands, expected, got))
        return wrong

    def test_a5_lowball(self):
        wrong = self.compare("lowball", 5, a5_low_key)
        self.assertEqual(wrong[:1], [], f"{len(wrong)} of {DEALS} deals differ")

    def test_27_lowball(self):
        wrong = self.compare("lowball27", 5, lowball_27_key)
        self.assertEqual(wrong[:1], [], f"{len(wrong)} of {DEALS} deals differ")

    def test_badugi_when_the_lowest_card_of_a_suit_shares_its_rank_with_another(self):
        """6d 6s 9h 7s is the badugi 9-7-6 (6d, 7s, 9h), which beats J-5-3.

        The evaluator used to keep the lowest card of each suit (the 6s here), find
        that rank already taken by the 6d, and drop the whole suit instead of
        taking the 7s: the hand scored as a two-card badugi and lost to J-5-3.
        """
        hands = [["Jd", "3s", "5h", "5c"], ["6d", "6s", "9h", "7s"]]
        self.assertEqual(best_indices([badugi_key(hand) for hand in hands]), [1])
        self.assertEqual(self.pe.winners(game="badugi", pockets=hands, board=[])["low"], [1])

    def test_badugi(self):
        # About one deal in ten used to fail, for the reason the test above spells out.
        wrong = self.compare("badugi", 4, badugi_key)
        self.assertEqual(wrong[:1], [], f"{len(wrong)} of {DEALS} deals differ")


# --- an external evaluator as a second opinion, only when one is given -----------------------

# The games where an evaluator with this binding's API is expected to agree, by winners() name.
DIFFERENTIAL_GAMES = (
    ("holdem", 2, 5),
    ("holdem8", 2, 5),
    ("omaha", 4, 5),
    ("omaha8", 4, 5),
    ("7stud", 7, 0),
    ("7stud8", 7, 0),
    ("razz", 7, 0),
    ("5draw", 5, 0),
    ("lowball27", 5, 0),
)


def load_oracle(path):
    spec = importlib.util.spec_from_file_location("external_pokereval_oracle", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PokerEval()


def comparable(result, game):
    """Drop empty sides, and read the single side of a lowball game as ``low`` whatever it is called."""
    sides = {side: sorted(players) for side, players in result.items() if players}
    if game.startswith("lowball") and set(sides) == {"hi"}:
        return {"low": sides["hi"]}
    return sides


@unittest.skipUnless(os.environ.get("POKEREVAL_ORACLE"), "set POKEREVAL_ORACLE to an evaluator file to compare with")
class ExternalOracleTest(unittest.TestCase):
    def test_winners_agree(self):
        oracle = load_oracle(os.environ["POKEREVAL_ORACLE"])
        pe = PokerEval()
        for game, hole, board_size in DIFFERENTIAL_GAMES:
            with self.subTest(game=game):
                rng = random.Random(1)
                for _ in range(400):
                    cards = deck()
                    rng.shuffle(cards)
                    pockets = [cards[i * hole:(i + 1) * hole] for i in range(4)]
                    board = cards[4 * hole:4 * hole + board_size]
                    expected = comparable(pe.winners(game=game, pockets=pockets, board=board), game)
                    got = comparable(oracle.winners(game=game, pockets=pockets, board=board), game)
                    self.assertEqual(got, expected, f"{game}: {pockets} / {board}")


if __name__ == "__main__":
    unittest.main()
