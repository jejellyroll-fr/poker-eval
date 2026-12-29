import unittest
from unittest.mock import patch
from fractions import Fraction as F

from research.node_lock_wave1.plo4_best_response import _solve, best_response, rank_five
from research.node_lock_wave1.plo4_vector_control import evaluate


class LegalBestResponseTests(unittest.TestCase):
    def test_fixed_profile_matches_independent_reference(self):
        for locks in ((F(1, 2), F(1, 2)), (F(4, 5), F(1, 5))):
            expected = evaluate(locks)
            for hero in (0, 1):
                values = [_solve(locks, hero, hand, (F(1, 2), F(1, 2)),
                                 False, fixed_profile=True)[0] for hand in range(2)]
                self.assertEqual(sum(values) / 2, expected if hero == 0 else -expected)

    def test_independent_rank_categories_and_wheel(self):
        def rank(cards):
            return rank_five(tuple(cards.split()))
        self.assertLess(rank("As 2s 3s 4s 5s"), rank("2h 3h 4h 5h 6h"))
        self.assertGreater(rank("As Ah Ad Ac Ks"), rank("Ks Kh Kd As Ah"))
        self.assertEqual(rank("As Kh Qd Jc 9s"), rank("Ah Kd Qc Js 9h"))
        self.assertLess(rank("As 2h 3d 4c 5s"), rank("2h 3d 4c 5s 6h"))

    def test_showdown_mutation_breaks_independent_reference(self):
        locks = (F(4, 5), F(1, 5))
        expected = evaluate(locks)
        with patch("research.node_lock_wave1.plo4_best_response.showdown", return_value=F(0)):
            actual = sum(_solve(locks, 0, hand, (F(1, 2), F(1, 2)),
                                False, fixed_profile=True)[0] for hand in range(2)) / 2
        self.assertNotEqual(actual, expected)

    def test_fixture_identity_and_no_lock_change(self):
        a = best_response((F(1, 2), F(1, 2)), 0)
        b = best_response((F(4, 5), F(1, 5)), 0)
        self.assertNotEqual(a["fixture_sha256"], b["fixture_sha256"])
        self.assertFalse(a["certified_equilibrium"])
        # The target is unreachable when IP always checks the river.
        ip = (1, 1, 1, 1, 1, 1)
        self.assertEqual(best_response((0, 0), 0, True, ip)["value_bb"],
                         best_response((1, 1), 0, True, ip)["value_bb"])

    def test_hidden_hands_are_aggregated_before_choosing(self):
        locks = (F(4, 5), F(1, 5))
        for hero, expected, clairvoyant_gap in (
                (0, F(383, 8), F(123, 80)),
                (1, F(-5409, 1600), F(1397, 3200))):
            result = best_response(locks, hero)
            self.assertEqual(result["value_bb"], expected)
            clairvoyant = sum(
                _solve(locks, hero, hand, weights, False)[0]
                for hand in range(2)
                for weights in ((F(1), F(0)), (F(0), F(1)))) / 4
            self.assertEqual(clairvoyant - result["value_bb"], clairvoyant_gap)

    def test_lock_restricts_only_oop_and_validation(self):
        for locks in ((F(0), F(1)), (F(4, 5), F(1, 5))):
            free = best_response(locks, 0)["value_bb"]
            locked = best_response(locks, 0, True)["value_bb"]
            self.assertLessEqual(locked, free)
            self.assertEqual(best_response(locks, 1)["value_bb"],
                             best_response(locks, 1, True)["value_bb"])
            self.assertGreaterEqual(free, evaluate(locks))
            self.assertGreaterEqual(best_response(locks, 1)["value_bb"], -evaluate(locks))
        for locks, hero in (((F(1),), 0), ((F(2), F(0)), 0), ((F(0), F(1)), 2)):
            with self.assertRaises(ValueError):
                best_response(locks, hero)

    def test_upstream_value_under_fixed_ip_pressure(self):
        # IP checks or folds on earlier streets, then bets or folds on river.
        ip = (1, 1, 1, 1, 0, 1)
        free = best_response((F(1), F(1)), 0, ip_policy=ip)["value_bb"]
        call = best_response((F(0), F(0)), 0, True, ip)["value_bb"]
        fold = best_response((F(1), F(1)), 0, True, ip)["value_bb"]
        mixed = best_response((F(4, 5), F(1, 5)), 0, True, ip)["value_bb"]
        self.assertEqual((free, call, fold, mixed), (F(15), F(15), F(10), F(23, 2)))
        with self.assertRaises(ValueError):
            best_response(ip_policy=(1, 0))


if __name__ == "__main__":
    unittest.main()
