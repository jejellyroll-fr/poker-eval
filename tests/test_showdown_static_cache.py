"""Pairwise checks for the benchmark-only static layout."""
import ctypes as C
import math
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/solver"))
from plo4_static_cache_probe import bind_static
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


if __name__ == "__main__":
    unittest.main()
