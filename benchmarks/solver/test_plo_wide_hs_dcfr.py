import ctypes
import gzip
import json
import os
from pathlib import Path
import unittest

from benchmarks.solver import plo_wide_hs_dcfr as hs


class Parameters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in ("alpha", "beta", "gamma")]


class WideScheduledTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("PE_SOLVER_LIBRARY"), "native solver library not provided")
    def test_schedule_matches_native(self):
        lib = ctypes.CDLL(os.environ["PE_SOLVER_LIBRARY"])
        resolve = lib.pe_dcfr_params_resolve
        resolve.argtypes = [ctypes.POINTER(Parameters), ctypes.c_int, ctypes.c_uint64,
                            ctypes.c_uint64, ctypes.POINTER(Parameters)]
        resolve.restype = ctypes.c_int
        discount = lib.pe_dcfr_discount_regrets
        discount.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.c_size_t, ctypes.c_uint64,
                             ctypes.POINTER(Parameters)]
        discount.restype = ctypes.c_int
        weight = lib.pe_dcfr_average_weight
        weight.argtypes = [ctypes.c_uint64, ctypes.c_double, ctypes.POINTER(ctypes.c_double)]
        weight.restype = ctypes.c_int
        fixed = Parameters(1.5, 0., 2.)
        for schedule, method in enumerate(hs.METHODS):
            for horizon in (1, 1000):
                for iteration in (1, 15, 999, 1000, 1001, 2000):
                    out = Parameters()
                    self.assertEqual(resolve(ctypes.byref(fixed), schedule, horizon,
                                             iteration, ctypes.byref(out)), 0)
                    for actual, expected in zip(hs.parameters(method, iteration, horizon),
                                                (out.alpha, out.beta, out.gamma)):
                        self.assertAlmostEqual(actual, expected)
                    regrets = (ctypes.c_double * 2)(2., -3.)
                    self.assertEqual(discount(regrets, 2, iteration, ctypes.byref(out)), 0)
                    self.assertAlmostEqual(regrets[0], 2*hs.discount(iteration, out.alpha))
                    self.assertAlmostEqual(regrets[1], -3*hs.discount(iteration, out.beta))
                    average_weight = ctypes.c_double()
                    self.assertEqual(weight(iteration, out.gamma, ctypes.byref(average_weight)), 0)
                    self.assertAlmostEqual(average_weight.value,
                                           (iteration/(iteration+1.))**out.gamma)

    def test_small_solve_and_refusals(self):
        j = hs.np.array([[.2, .3], [.1, .4]])
        m = 5*j*hs.np.array([[1., 0.], [-1., 1.]])
        for method in hs.METHODS:
            result = hs.solve(j, m, method, (1, 4, 16))
            self.assertEqual(result["iterations"], 16)
            self.assertEqual(len(result["checkpoints"]), 3)
            for row in result["checkpoints"]:
                self.assertGreaterEqual(row["exploitability_bb"], 0)
                self.assertAlmostEqual(sum(row["unilateral_gains_bb"]),
                                       2*row["exploitability_bb"])
                self.assertEqual(tuple(row["parameters"]), hs.parameters(method, row["iteration"]))
        for checkpoints in ((), (0,), (2, 1), (2, 2)):
            with self.assertRaises(ValueError):
                hs.solve(j, m, "dcfr", checkpoints)
        with self.assertRaises(ValueError):
            hs.parameters("unknown", 1)

    def test_recorded_report(self):
        root = Path(__file__).resolve().parents[2]
        with gzip.open(root / "benchmarks/baseline/plo_wide_hs_dcfr.json.gz", "rt") as source:
            report = json.load(source)
        self.assertEqual(report["hardware"]["workers_per_case"], 1)
        self.assertEqual(report["game"]["rake"], 0)
        self.assertEqual(len(report["cases"]), 30)
        for case in report["cases"]:
            gate = hs.feasibility(case["combos"])
            self.assertEqual(case["status"], gate["status"])
            self.assertEqual(case["estimated_peak_matrix_bytes"], gate["estimated_peak_matrix_bytes"])
            if case["status"] != "measured":
                self.assertNotIn("methods", case)
                continue
            self.assertEqual(set(case["methods"]), set(hs.METHODS))
            for method, result in case["methods"].items():
                self.assertGreater(result["peak_rss_bytes"], 0)
                self.assertEqual(result["showdown_pairs_precomputed"], result["meta"]["legal_pairs"])
                self.assertEqual(len(result["runs"]), report["repeats"])
                for run in result["runs"]:
                    self.assertEqual(run["terminal_evaluations_during_solve"], 0)
                    self.assertEqual(run["dense_matvecs_during_solve"], 12*run["iterations"])
                    for row in run["checkpoints"]:
                        self.assertEqual(tuple(row["parameters"]), hs.parameters(method, row["iteration"]))
                self.assertEqual(hs.wide.summarize(result["runs"]), case["summaries"][method])


if __name__ == "__main__":
    unittest.main()
