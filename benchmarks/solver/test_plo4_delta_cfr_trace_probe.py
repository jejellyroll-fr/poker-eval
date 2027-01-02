import ctypes
import unittest

from benchmarks.solver.plo4_delta_cfr_trace_probe import DeltaMetrics, one_replay


class FakeLibrary:
    def __init__(self, corrupt=False):
        self.created = 0
        self.destroyed = 0
        self.corrupt = corrupt

    def pe_showdown_wide_mass(self, *args):
        return 0

    def pe_showdown_delta_create(self, output, *args):
        self.created += 1
        ctypes.cast(output, ctypes.POINTER(ctypes.c_void_p))[0] = self.created
        return 0

    def pe_showdown_delta_update(self, *args):
        return 0

    def pe_showdown_delta_snapshot(self, operator, shares, count, masses, n, output):
        metrics = ctypes.cast(output, ctypes.POINTER(DeltaMetrics)).contents
        metrics.resident_bytes = operator.value
        if self.corrupt:
            shares[0] = 1
        return 0

    def pe_showdown_delta_destroy(self, operator):
        self.destroyed += 1


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.metadata = {"combos": 2, "board": "Ks9d4c2hTs", "players": [
            {"masks": [1, 2], "strength": [1, 2]},
            {"masks": [3, 4], "strength": [3, 4]},
        ]}
        self.events = [{"terminal_ordinal": i, "pot": 1, "reach": [[1, 1], [1, 1]]}
                       for i in range(2)]

    def test_operator_metrics_are_independent_in_both_orders(self):
        for delta_first in (False, True):
            lib = FakeLibrary()
            report = one_replay(lib, self.metadata, self.events, delta_first=delta_first)
            self.assertEqual(report["operator_resident_bytes"], 10)
            self.assertEqual(report["operator_count"], 4)
            self.assertEqual(lib.destroyed, 4)

    def test_bound_violation_fails_after_cleanup(self):
        lib = FakeLibrary(corrupt=True)
        with self.assertRaises(AssertionError):
            one_replay(lib, self.metadata, self.events)
        self.assertEqual(lib.destroyed, 4)


if __name__ == "__main__":
    unittest.main()
