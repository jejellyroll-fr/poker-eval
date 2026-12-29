"""Exact rational audit of fixed-board delta sweep bounds on small traces."""

import argparse
import ctypes
import math
import random
import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks/solver"))
from plo4_delta_cfr_trace_probe import (DeltaConfig, DeltaMetrics, F64, I64, U64,
                                       bind_library, check_status)


LIBRARY = None


def hands(rng, width, count):
    result = set()
    while len(result) < count:
        result.add(sum(1 << card for card in rng.sample(range(40), width)))
    return sorted(result)


def exact_values(hero, strength, opponents, opponent_strength, reach, dead, pot):
    """Use exact values of the input binary64 numbers, without C sweep helpers."""
    shares, masses = [], []
    for mask, rank in zip(hero, strength):
        share = mass = Fraction(0)
        for other, other_rank, weight in zip(opponents, opponent_strength, reach):
            if mask & dead or other & dead or mask & other:
                continue
            weight = Fraction.from_float(weight)
            mass += weight
            if rank > other_rank:
                share += Fraction.from_float(pot) * weight
            elif rank == other_rank:
                share += Fraction.from_float(pot) * weight / 2
        shares.append(share)
        masses.append(mass)
    return shares, masses


class RationalDeltaTests(unittest.TestCase):
    def test_signed_updates_and_rebuilds_respect_reported_bounds(self):
        lib = bind_library(LIBRARY)
        for width in (4, 5, 6):
            for threshold in (0.01, 1.0):
                rng = random.Random(354 + width)
                hero, opponents = hands(rng, width, 12), hands(rng, width, 24)
                hr = [rng.randrange(7) for _ in hero]
                op = [rng.randrange(7) for _ in opponents]
                dead, pot = 1 << 39, 3.17
                reach = [rng.random() * 1e-8 for _ in opponents]
                arrays = ((U64 * len(hero))(*hero), (I64 * len(hr))(*hr),
                          (U64 * len(opponents))(*opponents), (I64 * len(op))(*op))
                state = ctypes.c_void_p()
                config = DeltaConfig(threshold)
                check_status(lib.pe_showdown_delta_create(
                    ctypes.byref(state), arrays[0], arrays[1], len(hero), arrays[2], arrays[3],
                    len(opponents), (F64 * len(reach))(*reach), dead, pot, width,
                    ctypes.byref(config)), "create")
                try:
                    for step in range(40):
                        if step:
                            reach = reach.copy()
                            changed = range(len(reach)) if step % 11 == 0 else [step % len(reach)]
                            for index in changed:
                                reach[index] = (0.0 if step % 3 == 0 else
                                                rng.random() * (1e3 if step % 5 == 0 else 1e-8))
                            check_status(lib.pe_showdown_delta_update(
                                state, (F64 * len(reach))(*reach)), "update")
                        shares, masses = (F64 * len(hero))(), (F64 * len(hero))()
                        metrics = DeltaMetrics()
                        check_status(lib.pe_showdown_delta_snapshot(
                            state, shares, len(hero), masses, len(hero), ctypes.byref(metrics)), "snapshot")
                        exact_share, exact_mass = exact_values(hero, hr, opponents, op, reach, dead, pot)
                        for observed, exact, bound in ((shares, exact_share, metrics.max_share_error_bound),
                                                       (masses, exact_mass, metrics.max_mass_error_bound)):
                            self.assertTrue(math.isfinite(bound) and bound >= 0)
                            for actual, expected in zip(observed, exact):
                                self.assertLessEqual(abs(Fraction.from_float(actual) - expected),
                                                     Fraction.from_float(bound),
                                                     (width, threshold, step, actual, expected, bound))
                finally:
                    lib.pe_showdown_delta_destroy(state)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("library", type=Path)
    args = parser.parse_args()
    LIBRARY = args.library.resolve()
    unittest.main(argv=[sys.argv[0]])
