import os
import sys
import unittest
import pypokereval

# CTest supplies the source wrapper and the built extension separately.
if os.environ.get("WAVE2_SOURCE_WRAPPER"):
    sys.path.insert(0, os.environ["WAVE2_SOURCE_WRAPPER"])

from pokereval import PokerEval


class SplitDrawProfiles(unittest.TestCase):
    def setUp(self):
        self.pe = PokerEval()
        self.a = "badacey_a5_v1"
        self.d = "badeucey_27_v1"

    def test_components(self):
        hand = ["As", "2d", "3h", "4c", "5s"]
        other = ["2s", "3d", "4h", "5c", "7s"]
        for rule, low, ace in ((self.a, "a5", "low"), (self.d, "low_27", "high")):
            caps = self.pe.ranking_capabilities()["rules"][rule]
            self.assertTrue(caps["operations"]["rank"])
            self.assertTrue(caps["operations"]["exact_equity"])
            rank = self.pe.split_rank(rule, hand)
            self.assertEqual(rank, self.pe.rank(rule, hand))
            self.assertEqual(rank["components"]["badugi"]["ace"], "low")
            self.assertEqual(len(rank["components"]["badugi"]["cards"]), 4)
            self.assertEqual(rank["components"][low]["ace"], ace)
            self.assertEqual(len(rank["components"][low]["cards"]), 5)
            other_rank = self.pe.rank(rule, other)
            if rule == self.a:
                self.assertLess(rank["components"][low]["value"], other_rank["components"][low]["value"])
            else:
                self.assertGreater(rank["components"][low]["value"], other_rank["components"][low]["value"])
            self.assertEqual(self.pe.rank(rule, hand[:4])["status"], "insufficient_cards")

    def test_equity(self):
        players = [["As", "2d", "3h", "4c", "5s"], ["2s", "3d", "4h", "5c", "7s"]]
        for rule in (self.a, self.d):
            r = self.pe.split_equity(rule, players)
            self.assertEqual(r["deals"], 1)
            den = r["denominator"]
            self.assertEqual(sum(r["share_units"]), den)
            self.assertEqual(sum(r["badugi_units"]), den // 2)
            self.assertEqual(sum(r["low_units"]), den // 2)
            rev = self.pe.split_equity(rule, players[::-1])
            self.assertEqual(rev["share_units"], r["share_units"][::-1])
            for i in range(2):
                self.assertEqual(r["share_units"][i], r["badugi_units"][i]+r["low_units"][i])
        self.assertNotEqual(self.pe.split_equity(self.a, players)["low_units"],
                            self.pe.split_equity(self.d, players)["low_units"])

    def test_incomplete_and_dead(self):
        players = [["As", "2d", "3h", "4c"], ["2s", "3d", "4h", "5c", "7s"]]
        dead = ["Ah", "Ad"]
        for rule in (self.a, self.d):
            exact = self.pe.split_equity(rule, players, dead)
            self.assertEqual(exact["deals"], 41)
            mc = self.pe.split_equity(rule, players, dead, samples=100000, seed=7351)
            self.assertEqual(mc, self.pe.split_equity(rule, players, dead, samples=100000, seed=7351))
            self.assertLess(abs(mc["share_units"][0]/mc["denominator"] -
                                exact["share_units"][0]/exact["denominator"]), 0.009487)

    def test_native_sampling_arguments(self):
        for samples, seed in ((2**64, 0), (0, -1), (False, 0), (0, True)):
            with self.assertRaises((TypeError, OverflowError)):
                pypokereval.split_equity_native(1, [[12, 13, 27, 38, 42], [1, 2, 3, 4, 5]], [], samples, seed)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            self.pe.rank(self.a, ["As"]*5)
        with self.assertRaises(ValueError):
            self.pe.rank(self.a, ["As", "2d", "3h", "4c", "5s", "6d"])
        with self.assertRaises(ValueError):
            self.pe.split_equity(self.a, [["As"], ["As"]])
        with self.assertRaises(ValueError):
            self.pe.split_equity(self.a, [["As"], ["Kd"]], ["As"])
        with self.assertRaises(NotImplementedError):
            self.pe.split_equity("a5", [["As"], ["Kd"]])
        with self.assertRaises(NotImplementedError):
            self.pe.split_equity(self.a, [[], []])


class SplitCapabilities(unittest.TestCase):
    def test_legacy_winners_not_advertised(self):
        from pokereval import PokerEval
        rules = PokerEval().ranking_capabilities()["rules"]
        for rule in ("badacey_a5_v1", "badeucey_27_v1"):
            self.assertFalse(rules[rule]["operations"]["winners"])
            self.assertTrue(rules[rule]["operations"]["exact_equity"])


if __name__ == "__main__":
    unittest.main()
