"""Independent exact Kuhn oracle for the certificate scheduling contract."""

import argparse
import ctypes as C
import itertools
import math
import unittest
from fractions import Fraction as F


class Snapshot(C.Structure):
    _fields_ = [(name, C.c_uint64) for name in ("game_hash", "strategy_hash", "policy_version")]


class Certificate(C.Structure):
    _fields_ = [("snapshot", Snapshot), ("kind", C.c_int), ("scope", C.c_int),
                ("gain_lower", C.c_double), ("gain_upper", C.c_double),
                ("confidence", C.c_double), ("simultaneous_valid", C.c_int)]


class Best(C.Structure):
    _fields_ = [("initialized", C.c_int), ("snapshot", Snapshot), ("certificate", Certificate)]


class Candidate(C.Structure):
    _fields_ = [("key", C.c_uint64), ("local_certificate", Certificate),
                ("predicted_gap_reduction", C.c_double), ("predicted_cost", C.c_double),
                ("visits", C.c_uint64), ("last_served_epoch", C.c_uint64)]


class Work(C.Structure):
    _fields_ = [("candidate_index", C.c_size_t), ("action", C.c_int),
                ("heuristic_priority", C.c_double), ("waited_epochs", C.c_uint64)]


def kuhn_value(policy):
    def walk(cards, history):
        if history in ("pp", "bb", "pbb"):
            stake = 1 if history == "pp" else 2
            return F(stake if cards[0] > cards[1] else -stake)
        if history == "bp":
            return F(1)
        if history == "pbp":
            return F(-1)
        player = len(history) % 2
        bet = policy[(player, cards[player], history)]
        return (1 - bet) * walk(cards, history + "p") + bet * walk(cards, history + "b")
    return sum((walk(cards, "") for cards in itertools.permutations(range(3), 2)), F(0)) / 6


def kuhn_gap(policy):
    best = []
    for player in range(2):
        keys = [key for key in policy if key[0] == player]
        values = []
        for choices in itertools.product((F(0), F(1)), repeat=len(keys)):
            candidate = dict(policy)
            candidate.update(zip(keys, choices))
            values.append(kuhn_value(candidate) * (1 if player == 0 else -1))
        best.append(max(values))
    return sum(best)


def policies():
    keys = [(p, card, history) for p, histories in ((0, ("", "pb")), (1, ("p", "b")))
            for card in range(3) for history in histories]
    uniform = dict.fromkeys(keys, F(1, 2))
    equilibrium = dict(uniform)
    for player, history, probabilities in (
        (0, "", (F(1, 3), 0, 1)), (0, "pb", (0, F(2, 3), 1)),
        (1, "p", (F(1, 3), 0, 1)), (1, "b", (0, F(1, 3), 1)),
    ):
        for card, probability in enumerate(probabilities):
            equilibrium[(player, card, history)] = F(probability)
    return uniform, equilibrium


def certificate(snapshot, gap, scope=1):
    value = float(gap)
    lower = math.nextafter(value, -math.inf) if F.from_float(value) > gap else value
    upper = math.nextafter(value, math.inf) if F.from_float(value) < gap else value
    return Certificate(snapshot, 1, scope, lower, upper, 0, 0)


class CertificateOracleTests(unittest.TestCase):
    def test_exact_oracle_and_native_snapshot_selection(self):
        uniform, equilibrium = policies()
        bad_gap, good_gap = kuhn_gap(uniform), kuhn_gap(equilibrium)
        self.assertEqual(bad_gap, F(11, 12))
        self.assertEqual(good_gap, 0)
        bad, good = Snapshot(1, 10, 1), Snapshot(1, 20, 2)
        bad_cert, good_cert = certificate(bad, bad_gap), certificate(good, good_gap)
        best = Best()
        observe = LIB.pe_cd_cfr_best_snapshot_observe
        self.assertEqual(observe(C.byref(best), C.byref(bad), C.byref(bad_cert)), 1)
        self.assertEqual(observe(C.byref(best), C.byref(good), C.byref(good_cert)), 1)
        self.assertEqual(observe(C.byref(best), C.byref(bad), C.byref(bad_cert)), 0)
        self.assertEqual(best.snapshot.strategy_hash, 20)
        other = Snapshot(2, 30, 3)
        other_cert = certificate(other, F(0))
        self.assertEqual(observe(C.byref(best), C.byref(other), C.byref(other_cert)), -1)
        self.assertEqual(best.snapshot.game_hash, 1)

    def test_stale_and_local_evidence_cannot_pass_global_target(self):
        snapshot, stale = Snapshot(1, 10, 1), Snapshot(1, 11, 2)
        local = certificate(snapshot, F(0), scope=0)
        current = certificate(snapshot, F(11, 12))
        self.assertEqual(LIB.pe_cd_cfr_certificate_meets_target(C.byref(local), C.byref(snapshot), 0), 0)
        self.assertEqual(LIB.pe_cd_cfr_certificate_meets_target(C.byref(current), C.byref(stale), 1), 0)
        self.assertEqual(LIB.pe_cd_cfr_certificate_meets_target(C.byref(current), C.byref(snapshot), 0), 0)
        candidates = (Candidate * 2)(Candidate(1, local, 1, 1, 1, 0), Candidate(2, local, 1, 1, 1, 0))
        work = (Work * 2)()
        self.assertEqual(LIB.pe_cd_cfr_schedule(candidates, 2, C.byref(stale), 1, None, work, 2, None), 2)
        self.assertEqual([item.action for item in work], [1, 1])


if __name__ == "__main__":
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from research.cd_cfr.native_library import load_library
    parser = argparse.ArgumentParser()
    parser.add_argument("library")
    args = parser.parse_args()
    LIB = load_library(args.library)
    LIB.pe_cd_cfr_best_snapshot_observe.argtypes = [C.POINTER(Best), C.POINTER(Snapshot), C.POINTER(Certificate)]
    LIB.pe_cd_cfr_certificate_meets_target.argtypes = [C.POINTER(Certificate), C.POINTER(Snapshot), C.c_double]
    LIB.pe_cd_cfr_schedule.argtypes = [C.POINTER(Candidate), C.c_size_t, C.POINTER(Snapshot), C.c_uint64,
                                      C.c_void_p, C.POINTER(Work), C.c_size_t, C.c_void_p]
    unittest.main(argv=[__file__])
