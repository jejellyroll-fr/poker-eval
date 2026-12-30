"""Pairwise checks for the benchmark-only static layout."""
import ctypes as C
import math
import random
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/solver"))
from plo4_static_cache_probe import bind_static, prefix_error_bound
from plo4_delta_cfr_trace_probe import F64, I64, U64


class StaticCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        library = Path(cls.temp.name) / "static-cache.so"
        subprocess.run(["cc", "-O2", "-std=c99", "-shared", "-fPIC",
                        str(ROOT / "benchmarks/solver/showdown_static_cache.c"),
                        "-o", str(library)], check=True)
        cls.lib = bind_static(library)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_pairwise_ties_dead_and_signed_changes(self):
        rng = random.Random(354)
        for width in (4, 5, 6):
            def hands(n):
                return [sum(1 << c for c in rng.sample(range(40), width)) for _ in range(n)]
            hero, opp = hands(32), hands(41)
            hr, strength = [rng.randrange(4) for _ in hero], [rng.randrange(4) for _ in opp]
            dead, pot = 1 << 39, 3.17
            hm, om = (U64 * len(hero))(*hero), (U64 * len(opp))(*opp)
            hval, oval = (I64 * len(hr))(*hr), (I64 * len(strength))(*strength)
            op = self.lib.static_cache_create(hm, hval, len(hero), om, oval, len(opp), dead, width)
            self.assertTrue(op)
            try:
                share, mass = (F64 * len(hero))(), (F64 * len(hero))()
                for step in range(12):
                    weights = [0. if step == 0 else rng.random() / (1 + i % 7)
                               for i in range(len(opp))]
                    reach = (F64 * len(opp))(*weights)
                    self.assertEqual(self.lib.static_cache_update(op, reach, pot, share, mass), 0)
                    for i, mask in enumerate(hero):
                        legal = [j for j, other in enumerate(opp)
                                 if not (mask & dead or other & dead or mask & other)]
                        expected_mass = math.fsum(weights[j] for j in legal)
                        expected_share = pot * math.fsum(weights[j] *
                            (1 if hr[i] > strength[j] else .5 if hr[i] == strength[j] else 0)
                            for j in legal)
                        self.assertAlmostEqual(mass[i], expected_mass, places=11)
                        self.assertAlmostEqual(share[i], expected_share, places=11)
                reach[0] = float("nan")
                self.assertNotEqual(self.lib.static_cache_update(op, reach, pot, share, mass), 0)
            finally:
                self.lib.static_cache_destroy(op)

    def test_scale_extremes_zero_pot_and_blocked_width(self):
        hero = (U64 * 3)(0b1111, 0b11110000, 1 << 20)
        opp = (U64 * 3)(0b111100000000, 0b1111000000000000, 1 << 20)
        dead = 1 << 20
        hr, strength = (I64 * 3)(100, -100, 0), (I64 * 3)(0, 0, 0)
        op = self.lib.static_cache_create(hero, hr, 3, opp, strength, 3, dead, 4)
        self.assertTrue(op)
        try:
            share, mass = (F64 * 3)(), (F64 * 3)()
            for scale in (1e-14, 1., 1e6):
                reach = (F64 * 3)(scale, scale * 1e-12, 9 * scale)
                for pot in (0., 3.17):
                    self.assertEqual(self.lib.static_cache_update(op, reach, pot, share, mass), 0)
                    expected = scale * (1 + 1e-12)
                    tolerance = 1e-12 * expected
                    self.assertLessEqual(abs(mass[0] - expected), tolerance)
                    self.assertLessEqual(abs(mass[1] - expected), tolerance)
                    self.assertLessEqual(abs(share[0] - pot * expected), tolerance * (1 + pot))
                    self.assertEqual(share[1], 0)
                    self.assertEqual((share[2], mass[2]), (0, 0))
        finally:
            self.lib.static_cache_destroy(op)

    def test_thin_mass_cancellation_within_absolute_estimate(self):
        hero = (U64 * 1)(0b1111)
        opp = (U64 * 3)(0b11110000, 0b111100000000, 0b11100001)
        hr, ranks = (I64 * 1)(1), (I64 * 3)(0, 0, 2)
        op = self.lib.static_cache_create(hero, hr, 1, opp, ranks, 3, 0, 4)
        self.assertTrue(op)
        try:
            for weights in ((1., 1e-18, 1e6), (1e-14, 1e-30, 1.), (1e6, 1e-8, 1.)):
                reach = (F64 * 3)(*weights)
                share, mass = (F64 * 1)(), (F64 * 1)()
                self.assertEqual(self.lib.static_cache_update(op, reach, 3.17, share, mass), 0)
                exact = Fraction.from_float(weights[0]) + Fraction.from_float(weights[1])
                sb, mb = prefix_error_bound(weights, 4, 3.17)
                self.assertLessEqual(abs(float(Fraction.from_float(mass[0]) - exact)), mb)
                self.assertLessEqual(abs(float(Fraction.from_float(share[0]) -
                                               exact * Fraction.from_float(3.17))), sb)
        finally:
            self.lib.static_cache_destroy(op)


if __name__ == "__main__":
    unittest.main()
