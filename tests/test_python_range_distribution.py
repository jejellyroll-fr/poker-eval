"""Distribution contract, native classification and historical fixtures."""
from itertools import combinations
import json
import math
from pathlib import Path
import random
import unittest
from unittest.mock import patch

import poker_range_distribution as d
import poker_range_exchange as x
from test_python_range_exchange import header, row, lines

REFERENCES = Path(__file__).parent / "fixtures/range_distribution/reference-v1.json"
MAPPING = {
    (2, 0, 0): ("holdem", None),
    (2, 1, 0): ("short_deck", "short_deck_trips_first_v1"),
    (2, 2, 0): ("short_deck", "short_deck_straight_first_v1"),
    (4, 0, 0): ("plo4", None), (4, 0, 1): ("plo4_hi_lo_8", None),
    (5, 0, 0): ("plo5", None), (5, 0, 1): ("plo5_hi_lo_8", None),
    (6, 0, 0): ("plo6", None),
}


class DistributionTests(unittest.TestCase):
    def assertSeries(self, result):
        n = result["eligible_count"]
        for series in (result["high"], result["low"]):
            if series is None:
                continue
            self.assertEqual(sum(series["counts"].values()), n)
            self.assertAlmostEqual(sum(series["weights"].values()), result["denominator"])
            if result["status"] == "complete":
                self.assertAlmostEqual(sum(series["shares"].values()), 1)
            else:
                self.assertIsNone(series["shares"])

    def test_historical_32_histograms(self):
        cases = json.loads(REFERENCES.read_text())
        self.assertEqual(len(cases), 32)
        for i, case in enumerate(cases):
            variant, profile = MAPPING[case["n"], case["s"], case["l"]]
            board = [case["board"][j:j+2] for j in range(0, len(case["board"]), 2)]
            with self.subTest(case=i, variant=variant):
                result = d.full_distribution(variant, board, profile=profile, batch_size=262144)
                self.assertSeries(result)
                high = result["high"]["counts"]
                # Historical bins follow strength order for Short Deck.
                order = list(d.HIGH)
                if profile:
                    order[5], order[6] = order[6], order[5]
                    if profile == "short_deck_trips_first_v1":
                        order[3], order[4] = order[4], order[3]
                low = result["low"]["counts"] if result["low"] else dict.fromkeys(d.LOW, 0)
                actual = [high[k] for k in order] + [low[k] for k in reversed(d.LOW)]
                self.assertEqual(actual, case["expected"])

    def test_native_chunks_against_individual_ranks(self):
        p, native = d._backend()
        rng = random.Random(417)
        for variant, profile in MAPPING.values():
            width = x.VARIANTS[variant][0]
            for board in (["Js", "Ts", "9s"], ["As", "2d", "3h", "Ac"],
                          ["As", "2d", "3h", "Ac", "8d"]):
                if variant == "short_deck" and any(c[0] in "2345" for c in board):
                    continue
                deck = [x.RANKS[i % 13] + "hdcs"[i // 13] for i in range(52)
                        if (not profile or i % 13 >= 4)]
                deck = [c for c in deck if c not in board]
                # Restrict to a small physical deck so every ordinal is checked.
                pool = deck[:min(10, len(deck))]
                dead = [c for c in deck if c not in pool]
                hands = list(combinations(pool, width))
                variant_id = d.PROFILES[profile] if profile else d.NATIVE[variant]
                for index in rng.sample(range(len(hands)), min(12, len(hands))):
                    hand = hands[index]
                    high, low = d._classify(p, variant, profile, board, [list(hand)])[0]
                    chunk = native.range_distribution_chunk(variant_id, list(map(d._numeric, board)),
                             list(map(d._numeric, dead)), index, 1)
                    with self.subTest(variant=variant, board=board, hand=hand):
                        self.assertEqual(chunk["total"], len(hands))
                        self.assertEqual(chunk["high_counts"][d.HIGH.index(high)], 1)
                        if low is not None:
                            self.assertEqual(chunk["low_counts"][d.LOW.index(low)], 1)

    def test_weighted_independent_high_low_and_no_low(self):
        h = header("plo4_hi_lo_8")
        h["context"]["board"] = ["3s", "4s", "5s"]
        h["context"]["public_dead"] = ["Ac"]
        inputs = lines(h, row(["As", "2d", "Ks", "Qs"], 2),
                       row(["Kh", "Kd", "Qd", "Jc"], 3),
                       row(["Ac", "Ad", "Jh", "Tc"], 7),
                       row(["9c", "9d", "8h", "8s"], 0))
        result = d.distribution(inputs, batch_size=1)
        self.assertSeries(result)
        self.assertEqual(result["denominator"], 5)
        self.assertEqual(result["high"]["weights"]["flush"], 2)
        self.assertEqual(result["low"]["weights"]["5"], 2)
        self.assertEqual(result["low"]["weights"]["no_low"], 3)
        self.assertEqual(result["excluded_counts"]["public_or_conditional"], 1)
        self.assertEqual(result["excluded_counts"]["zero"], 1)
        hero = d.distribution(inputs, hero=["Kh", "2c", "6c", "7c"])
        self.assertEqual(hero["denominator"], 2)
        self.assertEqual(hero["excluded_counts"]["hero"], 1)

    def test_cancellation_unknown_and_empty(self):
        h = header()
        inputs = lines(h, row(["As", "Kd"], 2), row(["Qs", "Jd"], None, state="unknown"))
        result = d.distribution(inputs, batch_size=1)
        self.assertEqual(result["status"], "incomplete")
        self.assertSeries(result)
        self.assertEqual(d.distribution(lines(h, row(["As", "Kd"], 0)))["status"], "empty")
        calls = iter((False, True))
        result = d.distribution(inputs, batch_size=1, cancelled=lambda: next(calls))
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["eligible_count"], 1)
        self.assertSeries(result)
        calls = iter((False, True))
        result = d.full_distribution("plo6", ["Js", "Ts", "9s"], batch_size=100,
                                     cancelled=lambda: next(calls))
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(result["eligible_count"], 100)
        self.assertGreater(result["diagnostics"]["remaining_rows"], 0)
        self.assertSeries(result)

    def test_full_counts_and_removal(self):
        for variant, count in (("holdem", 1176), ("plo4", 211876),
                               ("plo5", 1906884), ("plo6", 13983816)):
            result = d.full_distribution(variant, ["Js", "Ts", "9s"])
            self.assertEqual(result["eligible_count"], count)
            self.assertSeries(result)
        result = d.full_distribution("short_deck", ["Js", "Ts", "9s"],
                                     profile="short_deck_trips_first_v1")
        self.assertEqual(result["eligible_count"], 528)
        result = d.full_distribution("plo4", ["Js", "Ts", "9s"], dead=["As"],
                                     hero=["Ks", "Qh", "Jh", "2c"],
                                     conditional_exclusions=[{"when": "branch", "cards": ["3c"]}],
                                     active_conditions=["branch"])
        self.assertEqual(result["eligible_count"], math.comb(43, 4))
        self.assertEqual(sum(result["excluded_counts"].values()) + result["eligible_count"], math.comb(52, 4))

    def test_native_independent_high_low(self):
        _, native = d._backend()
        board = ["3s", "4s", "5s"]
        hand = ["As", "2d", "Ks", "Qs"]
        dead = [x.RANKS[i % 13] + "hdcs"[i // 13] for i in range(52)
                if x.RANKS[i % 13] + "hdcs"[i // 13] not in board + hand]
        chunk = native.range_distribution_chunk(4, list(map(d._numeric, board)),
                                                list(map(d._numeric, dead)), 0, 1)
        self.assertEqual(chunk["high_counts"][d.HIGH.index("flush")], 1)
        self.assertEqual(chunk["low_counts"][d.LOW.index("5")], 1)

    def test_native_boundaries_and_last_ordinal(self):
        _, native = d._backend()
        board = [0, 14, 28]
        for args in ((99, board, [], 0, 1), (0, board, [0], 0, 1),
                     (0, board, [], 0, 0), (0, board, [], 0, 262145),
                     (1, board, [], 0, 1), (0, board, [], 1177, 1)):
            with self.assertRaises((ValueError, OverflowError)):
                native.range_distribution_chunk(*args)
        last = native.range_distribution_chunk(0, board, [], 1175, 1)
        end = native.range_distribution_chunk(0, board, [], 1176, 1)
        self.assertEqual(sum(last["high_counts"]), 1)
        self.assertEqual(end["processed"], 0)

    def test_typed_errors(self):
        with self.assertRaises(d.DistributionError) as err:
            d.full_distribution("short_deck", ["Js", "Ts", "9s"])
        self.assertEqual(err.exception.code, "exchange_profile")
        with self.assertRaises(d.DistributionError) as err:
            d.full_distribution("holdem", ["Js", "Ts", "9s"], hero=["Js", "As"])
        self.assertEqual(err.exception.code, "hero")
        with self.assertRaises(d.DistributionError) as err:
            d.distribution(lines(header(), row(["As"])))
        self.assertEqual(err.exception.code, "exchange_cards")
        with self.assertRaises(d.DistributionError) as err:
            d.distribution(lines(header(), row(["As", "Kd"], 1e308), row(["Qs", "Jd"], 1e308)))
        self.assertEqual(err.exception.code, "weight_overflow")
        preflop = header()
        preflop["context"]["street"], preflop["context"]["board"] = "preflop", []
        with self.assertRaises(d.DistributionError) as err:
            d.distribution(lines(preflop, row(["As", "Kd"])))
        self.assertEqual(err.exception.code, "street")
        for board in ([], ["Js"], ["Js", "Ts", "9s", "8s", "7s", "6s"]):
            with self.assertRaises(d.DistributionError) as err:
                d.full_distribution("holdem", board)
            self.assertEqual(err.exception.code, "street")
        with patch.object(d, "_backend", side_effect=d.DistributionError("capability", "missing")):
            with self.assertRaises(d.DistributionError) as err:
                d.capabilities()
            self.assertEqual(err.exception.code, "capability")


if __name__ == "__main__":
    unittest.main()
