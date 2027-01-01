#!/usr/bin/env python3
"""CPU-only contract tests for the issue #627 cross-backend matrix."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import plo4_cross_backend_matrix as matrix
import plo4_time_to_target as probe

SPOT = probe.spot_by_id("k9_certified")
TURN_SPOT = probe.spot_by_id("k9_certified_turn")
METHOD = probe.METHODS_BY_LABEL["cfr_plus"]
CAPABILITIES = {
    "selected": "neon",
    "precision": "f32-strategy+f64-updates",
    "kernels": {
        "scalar": {"available": True, "reason": ""},
        "neon": {"available": True, "reason": ""},
        "avx2": {"available": False, "reason": "AVX2 is not compiled in this build"},
        "avx512": {
            "available": False,
            "reason": "AVX-512 is not compiled in this build",
        },
    },
    "backends": matrix.BACKEND_STATUS,
}


def make_capabilities() -> dict:
    return {
        "simd": {
            "selected": CAPABILITIES["selected"],
            "precision": CAPABILITIES["precision"],
            "kernels": CAPABILITIES["kernels"],
        },
        "backends": {
            name: dict(status)
            for name, status in CAPABILITIES["backends"].items()
        },
    }


def make_cell(**overrides) -> dict:
    cell = matrix.make_cell(
        spot=SPOT,
        width=8,
        method=METHOD,
        target_mbb=3000.0,
        seed=11,
        backend="cpu_ref",
        simd_kernel="scalar",
        threads=1,
        precision="f64",
        traversal="full-vector",
        iterations=128,
        interval=16,
    )
    cell["cell_id"] = "cell-test"
    cell["group_id"] = "group-test"
    cell.update(overrides)
    return cell


def make_report(**overrides) -> dict:
    report = {
        "schema": "pe-plo4-lane-a/v6",
        "precision": "f64",
        "solver_precision": "f32-strategy+f64-updates",
        "solver_kernel": "scalar",
        "cpu_threads": 1,
        "metrics": {
            "exploitability_mbb_per_game": 100.0,
            "nash_conv": 1.0,
            "storage_bytes": 4096,
            "infosets": 32,
            "full_vector_update_passes": 8,
            "full_vector_update_passes_available": True,
        },
        "progress": {"iteration": 128, "complete": True, "target_reached": True},
        "timing": {
            "solve_seconds": 0.1,
            "br_seconds": 0.01,
            "elapsed_seconds": 0.11,
        },
    }
    report.update(overrides)
    return report


def synthetic_measured_cell(
    *,
    cell_id: str,
    backend: str = "cpu_ref",
    kernel: str = "scalar",
    precision: str = "f64",
    end_seconds: float = 0.5,
    target_reached: bool = True,
    valid: bool = True,
    invalid_reasons: list[str] | None = None,
    certificate_exploitability: float = 100.0,
) -> dict:
    cell = make_cell(
        cell_id=cell_id,
        backend=backend,
        simd_kernel=kernel,
        precision=precision,
    )
    cell.update({
        "status": "measured",
        "valid": valid,
        "invalid_reasons": list(invalid_reasons or []),
        "target_reached": target_reached,
        "actual": {
            **cell["actual"],
            "backend": backend,
            "simd_kernel": kernel if kernel != "auto" else "neon",
        },
        "metrics": {
            "certified_end_to_end_seconds": {
                "count": 1, "min": end_seconds, "median": end_seconds,
                "max": end_seconds, "range": 0.0, "sample_stddev": None,
            },
            "solve_wall_seconds": {
                "count": 1, "min": end_seconds / 2,
                "median": end_seconds / 2, "max": end_seconds / 2,
                "range": 0.0, "sample_stddev": None,
            },
            "time_to_target_seconds": {
                "count": 1, "min": end_seconds / 2,
                "median": end_seconds / 2, "max": end_seconds / 2,
                "range": 0.0, "sample_stddev": None,
            },
            "certification_seconds": {
                "count": 1, "min": end_seconds / 2,
                "median": end_seconds / 2, "max": end_seconds / 2,
                "range": 0.0, "sample_stddev": None,
            },
            "exploitability_mbb_per_game": {
                "count": 1, "min": certificate_exploitability,
                "median": certificate_exploitability,
                "max": certificate_exploitability, "range": 0.0,
                "sample_stddev": None,
            },
            "certificate_exploitability_mbb_per_game": {
                "count": 1, "min": certificate_exploitability,
                "median": certificate_exploitability,
                "max": certificate_exploitability, "range": 0.0,
                "sample_stddev": None,
            },
            "certificate_nash_conv_chips": {
                "count": 1, "min": certificate_exploitability / 100.0,
                "median": certificate_exploitability / 100.0,
                "max": certificate_exploitability / 100.0, "range": 0.0,
                "sample_stddev": None,
            },
            "peak_rss_bytes": {
                "count": 1, "min": 1024.0, "median": 1024.0,
                "max": 1024.0, "range": 0.0, "sample_stddev": None,
            },
            "certificate_all_certified": True,
            "memory_within_budget": True,
            "parity_ok": True,
            "memory_budget_bytes": 256.0 * 1024.0 * 1024.0,
        },
        "runs": [{
            "certificate_metrics": {
                "exploitability_mbb_per_game": certificate_exploitability,
                "nash_conv_chips": certificate_exploitability / 100.0,
            },
            "certificate": {"verdict": "certified", "converged": True},
            "reached": target_reached,
        }],
    })
    return cell


class RangeGenerationTests(unittest.TestCase):
    def test_deterministic_ranges_are_unique_and_repeatable(self) -> None:
        first = matrix.deterministic_ranges("Ks9d4c2hTs", 8)
        second = matrix.deterministic_ranges("Ks9d4c2hTs", 8)
        self.assertEqual(first, second)
        text0, text1, spec = first
        items0 = [item.split(":")[0] for item in text0.split(",")]
        items1 = [item.split(":")[0] for item in text1.split(",")]
        self.assertEqual(len(items0), 8)
        self.assertEqual(len(items1), 8)
        self.assertEqual(len(set(items0)), 8)
        self.assertEqual(len(set(items1)), 8)
        self.assertEqual(spec["width"], 8)
        self.assertEqual(spec["total_legal_hands"], 178365)
        self.assertTrue(all(item.endswith(":1") or item.endswith(":2") or
                            item.endswith(":3") for item in text0.split(",")))

    def test_width_above_deck_size_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            matrix.deterministic_ranges("Ks9d4c2hTs", 178366)


class UnsupportedDeviceTests(unittest.TestCase):
    """Unsupported devices/kernels are recorded, never silently replaced."""

    def test_metal_cuda_hip_opencl_cpu_par_are_unsupported_with_reason(self) -> None:
        for backend in ("cpu_par", "metal", "cuda", "hip", "opencl"):
            cell = make_cell(backend=backend)
            status, reason = matrix.classify_cell_request(
                cell, SPOT, make_capabilities()
            )
            self.assertEqual(status, "unsupported", backend)
            self.assertIn(backend.lower(), reason.lower())
            self.assertNotEqual(reason, "")

    def test_unavailable_kernel_is_unsupported_with_probe_reason(self) -> None:
        cell = make_cell(simd_kernel="avx2")
        status, reason = matrix.classify_cell_request(
            cell, SPOT, make_capabilities()
        )
        self.assertEqual(status, "unsupported")
        self.assertIn("not compiled", reason)

    def test_parallel_cpu_ref_thread_count_is_recorded_unsupported(self) -> None:
        cell = make_cell(threads=4)
        status, reason = matrix.classify_cell_request(
            cell, SPOT, make_capabilities()
        )
        self.assertEqual(status, "unsupported")
        self.assertIn("single-threaded", reason)

    def test_turn_spot_and_sampled_traversal_are_unsupported(self) -> None:
        status, reason = matrix.classify_cell_request(
            make_cell(), TURN_SPOT, make_capabilities()
        )
        self.assertEqual(status, "unsupported")
        self.assertIn("river only", reason)
        cell = make_cell(traversal="external-sampling")
        status, reason = matrix.classify_cell_request(
            cell, SPOT, make_capabilities()
        )
        self.assertEqual(status, "unsupported")
        self.assertIn("full-vector", reason)

    def test_scalar_neon_and_auto_are_supported(self) -> None:
        for kernel in ("scalar", "neon", "auto"):
            status, reason = matrix.classify_cell_request(
                make_cell(simd_kernel=kernel), SPOT, make_capabilities()
            )
            self.assertEqual((status, reason), ("pending", ""))


class ForcedFallbackTests(unittest.TestCase):
    def test_matching_requested_kernel_is_accepted(self) -> None:
        cell = make_cell(simd_kernel="neon")
        report = make_report(solver_kernel="neon")
        self.assertEqual(
            matrix.validate_lane_contract(cell, report, make_capabilities()),
            [],
        )

    def test_forced_neon_that_reports_scalar_is_rejected(self) -> None:
        cell = make_cell(simd_kernel="neon")
        report = make_report(solver_kernel="scalar")
        reasons = matrix.validate_lane_contract(
            cell, report, make_capabilities()
        )
        self.assertTrue(
            any(reason.startswith("silent_kernel_fallback") for reason in reasons),
            reasons,
        )

    def test_auto_is_allowed_only_to_resolve_the_probed_kernel(self) -> None:
        cell = make_cell(simd_kernel="auto")
        self.assertEqual(
            matrix.validate_lane_contract(
                cell, make_report(solver_kernel="neon"), make_capabilities()
            ),
            [],
        )
        reasons = matrix.validate_lane_contract(
            cell, make_report(solver_kernel="scalar"), make_capabilities()
        )
        self.assertTrue(
            any(reason.startswith("auto_kernel_mismatch") for reason in reasons),
            reasons,
        )

    def test_precision_and_thread_mismatches_are_rejected(self) -> None:
        reasons = matrix.validate_lane_contract(
            make_cell(), make_report(precision="f32", cpu_threads=4),
            make_capabilities(),
        )
        self.assertTrue(any("precision_mismatch" in reason for reason in reasons))
        self.assertTrue(any("thread_mismatch" in reason for reason in reasons))


class ParityFailureTests(unittest.TestCase):
    def test_predeclared_tolerance_accepts_tiny_difference(self) -> None:
        self.assertEqual(
            matrix.parity_reasons("exploitability", 100.0 + 1.0e-8, 100.0),
            [],
        )

    def test_difference_above_tolerance_is_rejected(self) -> None:
        reasons = matrix.parity_reasons("exploitability", 100.25, 100.0)
        self.assertEqual(len(reasons), 1)
        self.assertIn("parity_mismatch", reasons[0])

    def test_parity_failure_marks_cell_invalid_against_reference(self) -> None:
        reference = synthetic_measured_cell(
            cell_id="reference", certificate_exploitability=100.0
        )
        reference["runs"][0]["certificate_metrics"] = {
            "exploitability_mbb_per_game": 100.0,
            "nash_conv_chips": 1.0,
        }
        candidate = synthetic_measured_cell(
            cell_id="fixed16", precision="fixed16",
            certificate_exploitability=100.25,
        )
        candidate["runs"][0]["certificate_metrics"] = {
            "exploitability_mbb_per_game": 100.25,
            "nash_conv_chips": 1.0025,
        }
        matrix._apply_parity([reference, candidate])
        self.assertTrue(reference["valid"])
        self.assertFalse(candidate["valid"])
        self.assertFalse(candidate["metrics"]["parity_ok"])
        self.assertTrue(any(
            reason.startswith("parity_mismatch")
            for reason in candidate["invalid_reasons"]
        ))


class MissedTargetTests(unittest.TestCase):
    def test_missed_target_cell_is_not_eligible_for_ranking(self) -> None:
        reference = synthetic_measured_cell(cell_id="reference")
        missed = synthetic_measured_cell(
            cell_id="missed", kernel="neon", target_reached=False,
        )
        reasons = matrix.ranking_eligibility(missed, reference)
        self.assertIn("target_not_reached", reasons)

    def test_fixed_horizon_has_no_target_and_is_not_ranked(self) -> None:
        reference = synthetic_measured_cell(cell_id="reference")
        fixed = synthetic_measured_cell(cell_id="fixed", kernel="neon")
        fixed["target_mbb"] = None
        fixed["target_reached"] = None
        self.assertIn(
            "no_target", matrix.ranking_eligibility(fixed, reference)
        )


class RankingTests(unittest.TestCase):
    def test_invalid_fast_cells_never_win_ranking(self) -> None:
        reference = synthetic_measured_cell(
            cell_id="reference", end_seconds=0.50,
        )
        valid_accelerated = synthetic_measured_cell(
            cell_id="valid-neon", kernel="neon", end_seconds=0.40,
        )
        parity_failure = synthetic_measured_cell(
            cell_id="invalid-parity", precision="fixed16",
            end_seconds=0.001, valid=False,
            invalid_reasons=["parity_mismatch"],
        )
        missed = synthetic_measured_cell(
            cell_id="invalid-missed", kernel="neon",
            end_seconds=0.002, target_reached=False, valid=False,
            invalid_reasons=["target_not_reached"],
        )
        multi_axis = synthetic_measured_cell(
            cell_id="invalid-multi", kernel="neon", precision="f32",
            end_seconds=0.003,
        )
        multi_axis["simd_kernel"] = "neon"
        group = matrix.rank_group(
            reference,
            [reference, valid_accelerated, parity_failure, missed, multi_axis],
        )
        ranked_ids = [row["cell_id"] for row in group["ranking"]]
        excluded_ids = [row["cell_id"] for row in group["excluded"]]
        self.assertIn("valid-neon", ranked_ids)
        self.assertNotIn("invalid-parity", ranked_ids)
        self.assertNotIn("invalid-missed", ranked_ids)
        self.assertNotIn("invalid-multi", ranked_ids)
        self.assertIn("invalid-parity", excluded_ids)
        self.assertIn("invalid-missed", excluded_ids)
        self.assertIn("invalid-multi", excluded_ids)
        subset = {
            row["cell_id"]: row["reasons"] for row in group["excluded"]
        }
        self.assertTrue(any(
            reason == "target_not_reached"
            for reason in subset["invalid-missed"]
        ))
        self.assertTrue(any(
            reason == "parity_mismatch"
            for reason in subset["invalid-parity"]
        ))
        self.assertTrue(any(
            reason.startswith("multi_axis_change")
            for reason in subset["invalid-multi"]
        ))
        self.assertEqual(group["winner"]["cell_id"], "valid-neon")
        self.assertGreater(
            group["winner"]["speedup_end_to_end_vs_reference"], 1.0
        )

    def test_excluded_invalid_cell_does_not_become_winner(self) -> None:
        reference = synthetic_measured_cell(cell_id="reference")
        missed = synthetic_measured_cell(
            cell_id="fast-missed", kernel="neon",
            end_seconds=0.0001, target_reached=False, valid=False,
            invalid_reasons=["target_not_reached"],
        )
        group = matrix.rank_group(reference, [reference, missed])
        self.assertEqual(group["winner"]["cell_id"], "reference")
        self.assertEqual(
            [row["cell_id"] for row in group["ranking"]], ["reference"]
        )


class GameHashTests(unittest.TestCase):
    def test_tree_hash_change_marks_cell_invalid(self) -> None:
        reference = synthetic_measured_cell(cell_id="reference")
        reference["group_id"] = "g"
        reference["game"] = {
            "tree_hash": "sha256:aaa",
            "range_hashes": ["sha256:r0", "sha256:r1"],
        }
        candidate = synthetic_measured_cell(cell_id="neon", kernel="neon")
        candidate["group_id"] = "g"
        candidate["game"] = {
            "tree_hash": "sha256:bbb",
            "range_hashes": ["sha256:r0", "sha256:r1"],
        }
        matrix._normalize_game_hashes([reference, candidate])
        self.assertTrue(reference["valid"])
        self.assertFalse(candidate["valid"])
        self.assertIn("game_hash_mismatch:tree_hash",
                      candidate["invalid_reasons"])


class SampledStorageContractTest(unittest.TestCase):
    def test_requires_complete_scoped_peak(self):
        valid = {"storage_bytes": 100, "sampled_peak_storage_bytes": 120,
                 "storage_peak_scope": "exact_br_checkpoints_and_final"}
        self.assertTrue(matrix.valid_sampled_storage(valid))
        for key in valid:
            missing = dict(valid)
            del missing[key]
            self.assertFalse(matrix.valid_sampled_storage(missing))
        for peak in (99, float("nan"), None, True):
            self.assertFalse(matrix.valid_sampled_storage(
                {**valid, "sampled_peak_storage_bytes": peak}))


if __name__ == "__main__":
    unittest.main()
