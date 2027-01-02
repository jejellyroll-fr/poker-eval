import copy
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import unittest

from .cpu_ranking_gate import assess, measurements_from_report, rank as strict_rank
from .cpu_numeric_budget import (CASES, PRECISION_PATH, TIMING_WORKLOAD, audit_report, build_and_run,
                                 input_digest, validate_report_identity)
from .numerical_budget import Interval, within_tolerance


def rank(reports, measurements):
    # Historical fixtures below deliberately exercise the explicit legacy path.
    return strict_rank(reports, measurements, require_replay=False)


class CpuRankingGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(Path(__file__).with_name("cpu_numeric_updates_macos_arm64.json").read_text())

    def test_recorded_cases_and_precision_paths(self):
        self.assertEqual(assess(self.report, "positive", "scalar"), [])
        self.assertEqual(assess(self.report, "zero_positive", "scalar"), [])
        self.assertIn("dot_budget", assess(self.report, "cancellation", "scalar"))
        self.assertIn("normalization_budget", assess(self.report, "thin_mass", "scalar"))
        report = copy.deepcopy(self.report)
        report["precision_path"] = PRECISION_PATH
        report["timing_workload"] = TIMING_WORKLOAD
        for case, evidence in report["cases"].items():
            evidence["input_sha256"] = input_digest(*CASES[case])
            for row in evidence["kernels"]:
                row["timing"] = {"iterations": 10, "elapsed_ns": 20}
        base = next(r for r in measurements_from_report(report)
                    if r["case"] == "positive" and r["kernel"] == "scalar")
        measurements = [base, dict(base, elapsed_ns=10), dict(base, case="cancellation"),
                        dict(base, precision_path="f32->f64"), dict(base, binary_sha256="other")]
        result = rank({PRECISION_PATH: report}, measurements)
        self.assertEqual([r["elapsed_ns"] for r in result["rankings"]["positive"]], [20])
        self.assertEqual(len(result["rejected"]), 4)
        escalated = dict(base, precision_path="f32->f64")
        result = rank({PRECISION_PATH: report, "f32->f64": report}, [base, escalated])
        self.assertEqual(len(result["rankings"]["positive"]), 1)
        self.assertEqual(result["rejected"][0]["reasons"], ["precision_path_mismatch"])
        escalated_report = dict(report, precision_path="f32->f64", binary_sha256="test-build")
        result = rank({PRECISION_PATH: report, "f32->f64": escalated_report},
                      [base, dict(escalated, binary_sha256="test-build")])
        self.assertEqual(len(result["rankings"]["positive"]), 2)

    def test_timing_contract_rejects_mismatches_and_legacy_evidence(self):
        report = copy.deepcopy(self.report)
        self.assertEqual(measurements_from_report(report), [])
        report["precision_path"] = PRECISION_PATH
        report["timing_workload"] = TIMING_WORKLOAD
        evidence = report["cases"]["positive"]
        evidence["input_sha256"] = input_digest(*CASES["positive"])
        scalar = next(k for k in evidence["kernels"] if k["kernel"] == "scalar")
        scalar["timing"] = {"iterations": 100, "elapsed_ns": 1000}
        base = measurements_from_report(report)[0]
        bad = [dict(base, input_sha256="other"), dict(base, workload="other"),
               dict(base, iterations=99), dict(base, elapsed_ns=1)]
        result = rank({PRECISION_PATH: report}, [base, *bad])
        self.assertEqual(len(result["rankings"]["positive"]), 1)
        self.assertEqual([r["reasons"][0] for r in result["rejected"]],
                         ["input_mismatch", "workload_mismatch", "timing_mismatch", "timing_mismatch"])
        other = copy.deepcopy(report)
        other["precision_path"] = "other-path"
        other["cases"]["positive"]["kernels"][0]["timing"]["iterations"] = 200
        second = measurements_from_report(other)[0]
        result = rank({PRECISION_PATH: report, "other-path": other}, [base, second])
        self.assertFalse(result["rankings"])
        self.assertTrue(all(r["reasons"] == ["iteration_count_mismatch"] for r in result["rejected"]))

    def test_incomplete_nonfinite_and_failed_evidence(self):
        for change in ("nan", "missing", "update", "shape", "arithmetic"):
            report = copy.deepcopy(self.report)
            case = report["cases"]["positive"]
            row = case["kernels"][0]
            if change == "nan":
                row["dot_observed"] = float("nan")
            elif change == "missing":
                del row["dot_budget_pass"]
            elif change == "update":
                row["updates"][0]["bound_budget_pass"] = False
            elif change == "shape":
                row["normalization"].pop()
            else:
                case["arithmetic"]["gradual_f32"] = False
            with self.subTest(change=change):
                self.assertTrue(assess(report, "positive", row["kernel"]))

    def test_duplicate_native_timing_is_not_an_independent_measurement(self):
        report = copy.deepcopy(self.report)
        report["precision_path"] = PRECISION_PATH
        report["timing_workload"] = TIMING_WORKLOAD
        evidence = report["cases"]["positive"]
        evidence["input_sha256"] = input_digest(*CASES["positive"])
        for row in evidence["kernels"]:
            row["timing"] = {"iterations": 10, "elapsed_ns": 20}
        measurements = [r for r in measurements_from_report(report) if r["case"] == "positive"]
        scalar = next(r for r in measurements if r["kernel"] == "scalar")
        result = rank({PRECISION_PATH: report}, [*measurements, scalar])
        self.assertTrue(all(r["kernel"] != "scalar" for r in result["rankings"].get("positive", [])))
        self.assertEqual([r["reasons"] for r in result["rejected"]],
                         [["duplicate_measurement"], ["duplicate_measurement"]])
        result = rank({PRECISION_PATH: report}, [scalar, scalar])
        self.assertFalse(result["rankings"])

    def test_legacy_report_requires_explicit_opt_in(self):
        report = copy.deepcopy(self.report)
        report["precision_path"] = PRECISION_PATH
        report["timing_workload"] = TIMING_WORKLOAD
        case = report["cases"]["positive"]
        case["input_sha256"] = input_digest(*CASES["positive"])
        case["kernels"][0]["timing"] = {"iterations": 10, "elapsed_ns": 20}
        result = strict_rank({PRECISION_PATH: report}, measurements_from_report(report))
        self.assertFalse(result["rankings"])
        self.assertTrue(all(r["reasons"] == ["raw_observation_required"] for r in result["rejected"]))

    def test_strict_ranking_requires_a_binary_digest(self):
        report = copy.deepcopy(self.report)
        report.update(schema="pac-cpu-numeric-probe/v3", precision_path=PRECISION_PATH,
                      timing_workload=TIMING_WORKLOAD)
        measurement = {"case": "positive", "kernel": "scalar", "precision_path": PRECISION_PATH,
                       "elapsed_ns": 20, "binary_sha256": "unbound"}
        for digest in (None, "unbound", "A" * 64, 123):
            report["binary_sha256"] = digest
            result = strict_rank({PRECISION_PATH: report}, [measurement])
            self.assertEqual(result["rejected"][0]["reasons"], ["invalid_binary_identity"])

    def test_declared_budgets_at_both_sides_of_boundary(self):
        for absolute, relative in (("1e-12", "1e-12"), ("1e-6", "1e-5")):
            reference = Fraction(3, 2)
            limit = Fraction(absolute) + Fraction(relative) * reference
            epsilon = limit / 1000
            for sign in (-1, 1):
                for error, expected in ((limit - epsilon, True), (limit, True), (limit + epsilon, False)):
                    with self.subTest(absolute=absolute, sign=sign, error=error):
                        point = Interval.point(reference + sign * error)
                        self.assertEqual(within_tolerance(point, reference, absolute=absolute,
                                                          relative=relative), expected)

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc"), "POSIX C compiler required")
    def test_native_report_identifies_path(self):
        report = build_and_run(iterations=100)
        self.assertEqual(report["schema"], "pac-cpu-numeric-probe/v3")
        self.assertEqual(set(audit_report(json.loads(json.dumps(report))).values()), {"evaluated"})
        incomplete = copy.deepcopy(report)
        incomplete["cases"].pop("positive")
        with self.assertRaises(ValueError):
            audit_report(incomplete)
        self.assertEqual(report["precision_path"], PRECISION_PATH)
        for field, value in (("precision_path", "cpu-f16"), ("budgets", {}),
                             ("flags", ["-ffast-math"]), ("timing_workload", "other"),
                             ("probe_sha256", "unbound"), ("kernel_sha256", "0" * 63),
                             ("evaluator_sha256", None)):
            broken = copy.deepcopy(report)
            broken[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_report_identity(broken)
            self.assertTrue(assess(broken, "positive", "scalar"))
        self.assertEqual(assess(report, "positive", "scalar"), [])
        result = rank({PRECISION_PATH: report}, measurements_from_report(report))
        self.assertTrue(result["rankings"]["positive"])
        self.assertTrue(any(r["measurement"]["case"] == "cancellation" for r in result["rejected"]))
        for mutation in ("derived", "raw", "timing", "input"):
            broken = copy.deepcopy(report)
            case = broken["cases"]["positive"]
            if mutation == "derived":
                case["kernels"][0]["dot_observed_budget_pass"] = False
            elif mutation == "raw":
                case["raw_observation"]["kernels"][0]["dot"] = "0x1p+100"
            elif mutation == "timing":
                case["kernels"][0]["timing"]["elapsed_ns"] += 1
            else:
                case["input_sha256"] = "0" * 64
            with self.subTest(mutation=mutation):
                self.assertIn("incomplete_evidence", assess(broken, "positive", "scalar"))


if __name__ == "__main__":
    unittest.main()
