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
    def test_rebuild_budget_scales_with_accumulation_length(self):
        lib = bind_library(LIBRARY)
        bounds = []
        for count in (1, 2048):
            state, config = ctypes.c_void_p(), DeltaConfig(1.0)
            reach = [1.0 / count] * count
            check_status(lib.pe_showdown_delta_create(
                ctypes.byref(state), (U64 * 1)(0b1111), (I64 * 1)(2), 1,
                (U64 * count)(*([0b11110000] * count)), (I64 * count)(*([1] * count)),
                count, (F64 * count)(*reach), 0, 3.17, 4, ctypes.byref(config)), "create")
            try:
                shares, masses, metrics = (F64 * 1)(), (F64 * 1)(), DeltaMetrics()
                check_status(lib.pe_showdown_delta_snapshot(
                    state, shares, 1, masses, 1, ctypes.byref(metrics)), "snapshot")
                self.assertLessEqual(abs(Fraction.from_float(masses[0]) - 1),
                                     Fraction.from_float(metrics.max_mass_error_bound))
                self.assertLessEqual(abs(Fraction.from_float(shares[0]) - Fraction.from_float(3.17)),
                                     Fraction.from_float(metrics.max_share_error_bound))
                bounds.append(metrics.max_mass_error_bound)
            finally:
                lib.pe_showdown_delta_destroy(state)
        self.assertGreater(bounds[1], bounds[0])

    def test_canonical_restart_continues_identically(self):
        lib = bind_library(LIBRARY)
        lib.pe_showdown_delta_rebuild.argtypes = [ctypes.c_void_p]
        lib.pe_showdown_delta_rebuild.restype = ctypes.c_int
        for width in (4, 5, 6):
            rng = random.Random(13540 + width)
            hero, opponents = hands(rng, width, 9), hands(rng, width, 20)
            hr = [rng.randrange(4) for _ in hero]
            op = [rng.randrange(4) for _ in opponents]
            reach = [rng.random() for _ in opponents]
            arrays = ((U64 * len(hero))(*hero), (I64 * len(hr))(*hr),
                      (U64 * len(opponents))(*opponents), (I64 * len(op))(*op))
            config = DeltaConfig(1.0)
            dead, pot = 1 << 39, 3.17

            def create():
                state = ctypes.c_void_p()
                check_status(lib.pe_showdown_delta_create(
                    ctypes.byref(state), arrays[0], arrays[1], len(hero), arrays[2], arrays[3],
                    len(opponents), (F64 * len(reach))(*reach), dead, pot, width,
                    ctypes.byref(config)), 'create')
                return state

            def snapshot(state):
                shares, masses = (F64 * len(hero))(), (F64 * len(hero))()
                metrics = DeltaMetrics()
                check_status(lib.pe_showdown_delta_snapshot(
                    state, shares, len(hero), masses, len(hero), ctypes.byref(metrics)), 'snapshot')
                # Counters differ across a restart. Values and error bounds do not.
                return (bytes(shares), bytes(masses), metrics.max_share_error_bound,
                        metrics.max_mass_error_bound)

            running, restored = create(), None
            try:
                for step in range(60):
                    if step == 20:
                        check_status(lib.pe_showdown_delta_rebuild(running), 'canonical rebuild')
                        restored = create()
                        self.assertEqual(snapshot(running), snapshot(restored))
                    reach = reach.copy()
                    indices = range(len(reach)) if step % 9 == 0 else [step % len(reach)]
                    for index in indices:
                        reach[index] = (0.0 if step % 4 == 0 else
                                        rng.random() * (1e8 if step % 7 == 0 else 1e-12))
                    for state in (running, restored):
                        if state is not None:
                            check_status(lib.pe_showdown_delta_update(
                                state, (F64 * len(reach))(*reach)), 'update')
                    if restored is not None:
                        self.assertEqual(snapshot(running), snapshot(restored), (width, step))
                        shares, masses = (F64 * len(hero))(), (F64 * len(hero))()
                        metrics = DeltaMetrics()
                        check_status(lib.pe_showdown_delta_snapshot(
                            restored, shares, len(hero), masses, len(hero), ctypes.byref(metrics)), 'snapshot')
                        expected = exact_values(hero, hr, opponents, op, reach, dead, pot)
                        for actual, exact, bound in ((shares, expected[0], metrics.max_share_error_bound),
                                                     (masses, expected[1], metrics.max_mass_error_bound)):
                            for value, reference in zip(actual, exact):
                                self.assertLessEqual(abs(Fraction.from_float(value) - reference),
                                                     Fraction.from_float(bound))
            finally:
                lib.pe_showdown_delta_destroy(running)
                if restored is not None:
                    lib.pe_showdown_delta_destroy(restored)

    def test_adversarial_cancellation_and_restart(self):
        lib = bind_library(LIBRARY)
        lib.pe_showdown_delta_rebuild.argtypes = [ctypes.c_void_p]
        lib.pe_showdown_delta_rebuild.restype = ctypes.c_int
        for width in (4, 5, 6):
            rng = random.Random(9354 + width)
            hero, opponents = hands(rng, width, 8), hands(rng, width, 16)
            # Include ties, blockers and very different magnitudes in the same row.
            opponents[:4] = hero[:4]
            hr = [index % 3 for index in range(len(hero))]
            op = [index % 3 for index in range(len(opponents))]
            dead, pot = 1 << 39, 7.13
            reach = [1e-18] * len(opponents)
            arrays = ((U64 * len(hero))(*hero), (I64 * len(hr))(*hr),
                      (U64 * len(opponents))(*opponents), (I64 * len(op))(*op))

            def create():
                result = ctypes.c_void_p()
                config = DeltaConfig(1.0)
                check_status(lib.pe_showdown_delta_create(
                    ctypes.byref(result), arrays[0], arrays[1], len(hero), arrays[2], arrays[3],
                    len(opponents), (F64 * len(reach))(*reach), dead, pot, width,
                    ctypes.byref(config)), "create")
                return result

            def snapshot(state):
                shares, masses = (F64 * len(hero))(), (F64 * len(hero))()
                metrics = DeltaMetrics()
                check_status(lib.pe_showdown_delta_snapshot(
                    state, shares, len(hero), masses, len(hero), ctypes.byref(metrics)), "snapshot")
                return list(shares), list(masses), metrics

            state = create()
            try:
                for step in range(160):
                    index = (step // 2) % len(reach)
                    # Repeatedly add and remove large values around tiny residuals.
                    reach[index] = (1e-18 if step % 2 else
                                    (1e16, 1e-18, 3.17, 1e8)[(step // 32) % 4])
                    check_status(lib.pe_showdown_delta_update(
                        state, (F64 * len(reach))(*reach)), "update")
                    shares, masses, metrics = snapshot(state)
                    expected_share, expected_mass = exact_values(
                        hero, hr, opponents, op, reach, dead, pot)
                    for actuals, expecteds, bound in (
                            (shares, expected_share, metrics.max_share_error_bound),
                            (masses, expected_mass, metrics.max_mass_error_bound)):
                        self.assertTrue(math.isfinite(bound) and bound >= 0)
                        for actual, expected in zip(actuals, expecteds):
                            self.assertLessEqual(abs(Fraction.from_float(actual) - expected),
                                                 Fraction.from_float(bound), (width, step))
                    if step % 31 == 0:
                        check_status(lib.pe_showdown_delta_rebuild(state), "rebuild")
                        rebuilt = snapshot(state)
                        fresh = create()
                        try:
                            restarted = snapshot(fresh)
                            self.assertEqual(rebuilt[:2], restarted[:2])
                            self.assertEqual(rebuilt[2].max_share_error_bound,
                                             restarted[2].max_share_error_bound)
                            self.assertEqual(rebuilt[2].max_mass_error_bound,
                                             restarted[2].max_mass_error_bound)
                        finally:
                            lib.pe_showdown_delta_destroy(fresh)
            finally:
                lib.pe_showdown_delta_destroy(state)

    def test_conditional_intervals_enclose_exact_ratios(self):
        lib = bind_library(LIBRARY)
        lib.pe_showdown_delta_conditional_bounds.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(F64), ctypes.c_size_t,
            ctypes.POINTER(F64), ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_size_t]
        lib.pe_showdown_delta_conditional_bounds.restype = ctypes.c_int
        for width in (4, 5, 6):
            rng = random.Random(1354 + width)
            hero, opponents = hands(rng, width, 8), hands(rng, width, 16)
            hr, op = [rng.randrange(4) for _ in hero], [rng.randrange(4) for _ in opponents]
            reach = [rng.random() for _ in opponents]
            pot = 3.17
            state, config = ctypes.c_void_p(), DeltaConfig(1.)
            check_status(lib.pe_showdown_delta_create(
                ctypes.byref(state), (U64 * len(hero))(*hero), (I64 * len(hr))(*hr), len(hero),
                (U64 * len(opponents))(*opponents), (I64 * len(op))(*op), len(opponents),
                (F64 * len(reach))(*reach), 0, pot, width, ctypes.byref(config)), "create")
            try:
                for step in range(20):
                    reach[step % len(reach)] *= .37
                    check_status(lib.pe_showdown_delta_update(
                        state, (F64 * len(reach))(*reach)), "update")
                    lo, hi = (F64 * len(hero))(), (F64 * len(hero))()
                    defined = (ctypes.c_uint8 * len(hero))()
                    check_status(lib.pe_showdown_delta_conditional_bounds(
                        state, lo, len(hero), hi, len(hero), defined, len(hero)), "bounds")
                    shares, masses = exact_values(hero, hr, opponents, op, reach, 0, pot)
                    if step == 0:
                        self.assertTrue(any(defined), f"no certified rows for PLO{width}")
                    for i, (share, mass) in enumerate(zip(shares, masses)):
                        if defined[i]:
                            self.assertGreater(mass, 0)
                            self.assertLessEqual(Fraction.from_float(lo[i]), share / mass)
                            self.assertGreaterEqual(Fraction.from_float(hi[i]), share / mass)
                        else:
                            self.assertEqual((lo[i], hi[i]), (0., pot))
            finally:
                lib.pe_showdown_delta_destroy(state)

    def test_subnormal_tie_factor_with_large_sparse_reach(self):
        lib = bind_library(LIBRARY)
        hero, opponent = 0b1111, 0b11110000
        pot = math.nextafter(sys.float_info.min, math.inf)
        state = ctypes.c_void_p()
        config = DeltaConfig(1.0)
        check_status(lib.pe_showdown_delta_create(
            ctypes.byref(state), (U64 * 1)(hero), (I64 * 1)(1), 1,
            (U64 * 1)(opponent), (I64 * 1)(1), 1, (F64 * 1)(0.0),
            0, pot, 4, ctypes.byref(config)), "create")
        try:
            reach = 1e300
            check_status(lib.pe_showdown_delta_update(state, (F64 * 1)(reach)), "update")
            shares, masses, metrics = (F64 * 1)(), (F64 * 1)(), DeltaMetrics()
            check_status(lib.pe_showdown_delta_snapshot(
                state, shares, 1, masses, 1, ctypes.byref(metrics)), "snapshot")
            expected = Fraction.from_float(pot) * Fraction.from_float(reach) / 2
            self.assertLessEqual(abs(Fraction.from_float(shares[0]) - expected),
                                 Fraction.from_float(metrics.max_share_error_bound))
        finally:
            lib.pe_showdown_delta_destroy(state)

    def test_unrepresentable_bound_rejects_update_atomically(self):
        lib = bind_library(LIBRARY)
        state = ctypes.c_void_p()
        config = DeltaConfig(1.0)
        check_status(lib.pe_showdown_delta_create(
            ctypes.byref(state), (U64 * 1)(0b1111), (I64 * 1)(1), 1,
            (U64 * 1)(0b11110000), (I64 * 1)(1), 1, (F64 * 1)(1e307),
            0, 1.0, 4, ctypes.byref(config)), "create")
        try:
            def snapshot():
                shares, masses, metrics = (F64 * 1)(), (F64 * 1)(), DeltaMetrics()
                check_status(lib.pe_showdown_delta_snapshot(
                    state, shares, 1, masses, 1, ctypes.byref(metrics)), "snapshot")
                return shares[0], masses[0], bytes(metrics)

            before = snapshot()
            # The output remains finite, but the conservative rounding budget overflows.
            self.assertNotEqual(lib.pe_showdown_delta_update(state, (F64 * 1)(1.7e308)), 0)
            self.assertEqual(snapshot(), before)
            check_status(lib.pe_showdown_delta_update(state, (F64 * 1)(2e307)), "update")
        finally:
            lib.pe_showdown_delta_destroy(state)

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
