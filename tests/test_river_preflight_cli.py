"""Exercise the synthetic river dry-run CLI without starting a solver."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = str(Path(sys.argv.pop(1)).resolve())


class RiverPreflightCliTests(unittest.TestCase):
    def run_cli(self, *args, cwd=None):
        result = subprocess.run([CLI, *map(str, args)], cwd=cwd, text=True,
                                capture_output=True, check=False)
        return result, json.loads(result.stdout) if result.stdout else None

    def test_report_distinguishes_counts_estimates_and_unknowns(self):
        result, report = self.run_cli("--seat0-combos", 2, "--seat1-combos", 3)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(report["supported_streets"], ["river"])
        self.assertEqual(report["count_basis"]["public_tree"], "exact bounded tree")
        self.assertEqual(report["count_basis"]["infosets_and_slots"],
                         "upper bounds from declared range widths")
        self.assertIn("not an RSS bound", report["estimate_kind"])
        self.assertEqual(report["estimated_memory_bytes"]["host"], report["host_bytes"])
        self.assertEqual(report["estimated_memory_bytes"]["budgeted_host"],
                         report["budgeted_host_bytes"])
        self.assertEqual(report["checkpoint_disk_bytes"], 0)

        result, unknown = self.run_cli("--traversal", "sampled",
                                       "--checkpoint-bytes", 2**64 - 1)
        self.assertEqual(result.returncode, 3)
        self.assertIsNone(unknown["estimated_memory_bytes"])
        self.assertIsNone(unknown["checkpoint_disk_bytes"])
        self.assertEqual(unknown["estimate_kind"], "unknown")

        result, refused = self.run_cli("--host-bytes", 1, "--checkpoint-bytes", 4096)
        self.assertEqual(result.returncode, 2)
        self.assertGreater(refused["estimated_memory_bytes"]["budgeted_host"], 1)
        self.assertEqual(refused["checkpoint_disk_bytes"], 4096)

    def test_asymmetric_ranges_and_budget_boundary(self):
        result, report = self.run_cli("--model", "nlhe", "--seat0-combos", 2,
                                      "--seat1-combos", 3, "--precision", "f32")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["combos"], [2, 3])
        self.assertEqual(report["slots"], 20)
        self.assertEqual(report["seat_decisions"], [2, 2])
        self.assertEqual(report["seat_infosets"], [4, 6])
        self.assertEqual(report["seat_slots"], [8, 12])
        self.assertEqual(report["precision"], "f32")
        peak = report["budgeted_host_bytes"]
        self.assertEqual(self.run_cli("--seat0-combos", 2, "--seat1-combos", 3,
                                      "--precision", "f32", "--host-bytes", peak)[0].returncode, 0)
        result, report = self.run_cli("--seat0-combos", 2, "--seat1-combos", 3,
                                      "--precision", "f32", "--host-bytes", peak - 1)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(report["verdict"], "exceeds")

    def test_lane_a_matches_studio_allocation_model_and_budget(self):
        args = ("--model", "plo4", "--lane-a", 1, "--combos", 100,
                "--cached-blockers", 1, "--frozen-profile", 0)
        result, cached = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(cached["allocation_model"], "plo4-lane-a")
        self.assertEqual(cached["cached_blockers"], 1)
        self.assertGreater(cached["thread_bytes"], 0)
        result, plain = self.run_cli(*args, "--cached-blockers", 0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(cached["tree_hash"], plain["tree_hash"])
        self.assertGreater(cached["terminal_bytes"], plain["terminal_bytes"])
        result, frozen = self.run_cli(*args, "--frozen-profile", 1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(frozen["locked_bytes"], 0)
        self.assertNotEqual(cached["estimate_hash"], frozen["estimate_hash"])
        peak = cached["budgeted_host_bytes"]
        self.assertEqual(self.run_cli(*args, "--host-bytes", peak)[0].returncode, 0)
        result, refused = self.run_cli(*args, "--host-bytes", peak - 1)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(refused["verdict"], "exceeds")

    def test_explicitly_disabled_lane_a_uses_rectangular_model(self):
        default_result, default = self.run_cli("--model", "plo4")
        disabled_result, disabled = self.run_cli("--model", "plo4", "--lane-a", 0)
        self.assertEqual(default_result.returncode, 0, default_result.stderr)
        self.assertEqual(disabled_result.returncode, 0, disabled_result.stderr)
        self.assertEqual(default, disabled)
        result, report = self.run_cli("--model", "plo4", "--lane-a", 0,
                                      "--cached-blockers", 1)
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(report)

    def test_lane_a_rejects_unrepresentable_options(self):
        for args in (("--lane-a", 1), ("--cached-blockers", 1),
                     ("--model", "plo4", "--lane-a", 1, "--max-nodes", 1),
                     ("--model", "plo4", "--lane-a", 1, "--locked-bytes", 0),
                     ("--model", "plo4", "--lane-a", 2)):
            with self.subTest(args=args):
                result, report = self.run_cli(*args)
                self.assertEqual(result.returncode, 1)
                self.assertIsNone(report)
        result, report = self.run_cli("--model", "plo4", "--lane-a", 1,
                                      "--traversal", "sampled")
        self.assertEqual(result.returncode, 3)
        self.assertEqual(report["verdict"], "indeterminate")

    def test_estimate_identity_tracks_inputs(self):
        _, base = self.run_cli("--combos", 8)
        _, repeat = self.run_cli("--combos", 8)
        _, width = self.run_cli("--combos", 9)
        _, precision = self.run_cli("--combos", 8, "--precision", "f32")
        _, budget = self.run_cli("--combos", 8, "--host-bytes", 1234567)
        self.assertEqual(len(base["estimate_hash"]), 71)
        self.assertEqual(base["estimate_hash"], repeat["estimate_hash"])
        for changed in (width, precision, budget):
            self.assertEqual(base["tree_hash"], changed["tree_hash"])
            self.assertNotEqual(base["estimate_hash"], changed["estimate_hash"])

    def test_streamed_tree_hashes_match_existing_canonical_format(self):
        hashes = {
            "plo4": "sha256:2c4b891048a76b755c98620a80f1776eb5103b97b3eefe43bce6171a26186b02",
            "nlhe": "sha256:38b48740434af4c12525a46f17fdf8557b8d8276779fd90845ac925bc78dc4bc",
        }
        for model, expected in hashes.items():
            with self.subTest(model=model):
                result, report = self.run_cli("--model", model, "--combos", 32,
                                              "--bet", 0.5, "--raise", 0.5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(report["tree_hash"], expected)

    def test_report_separates_exact_counts_and_peak_estimates(self):
        result, report = self.run_cli("--seat0-combos", 2, "--seat1-combos", 3,
                                      "--precision", "f32", "--bet", 0.5, "--raise", 0.5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["units"], "bytes")
        self.assertEqual(len(report["stacks"]), 2)
        self.assertGreater(report["pot"], 0)
        self.assertEqual(report["bet_fractions"], [0.5])
        self.assertEqual(report["raise_fractions"], [0.5])
        self.assertGreaterEqual(report["rectangular_slots"], report["slots"])
        self.assertGreater(report["span_peak_bytes"], 0)
        self.assertLessEqual(report["span_retained_bytes"], report["span_peak_bytes"])
        self.assertEqual(report["solve_host_bytes"], sum(report[k] for k in (
            "tree_bytes", "storage_bytes", "scratch_bytes", "span_peak_bytes", "thread_bytes",
            "locked_bytes", "terminal_bytes")))
        self.assertEqual(report["host_bytes"], max(report["solve_host_bytes"],
                                                    report["tree_build_peak_bytes"]))
        self.assertGreater(report["tree_bytes"], 0)
        self.assertEqual(report["tree_bytes"] % report["nodes"], 0)
        self.assertIn("process RSS", report["excluded"])

    def test_declared_device_allocation_requires_available_device(self):
        result, report = self.run_cli("--device-extra-bytes", 4096)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(report["verdict"], "indeterminate")
        result, report = self.run_cli("--device-extra-bytes", 4096, "--device-available", 1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["device_bytes"], 4096)

    def test_unknown_and_unavailable_are_indeterminate(self):
        for args in (("--traversal", "sampled"), ("--precision", "mixed"),
                     ("--device", "metal"), ("--locked-bytes", 2**64 - 1),
                     ("--locked-bytes", 2**64 - 2)):
            with self.subTest(args=args):
                result, report = self.run_cli(*args)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(report["verdict"], "indeterminate")
                self.assertEqual(report["estimate_hash"], "")

    def test_unified_memory_counts_shared_allocation_once(self):
        args = ("--device", "metal", "--device-available", 1, "--unified", 1,
                "--host-bytes", 16 << 30, "--thread-bytes", 8 << 30,
                "--device-extra-bytes", 8 << 30)
        result, report = self.run_cli(*args, "--shared-bytes", 8 << 30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["shared_bytes"], 8 << 30)
        result, report = self.run_cli(*args, "--shared-bytes", 0)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(report["verdict"], "exceeds")

    def test_lazy_buffers_default_to_zero(self):
        result, implicit = self.run_cli("--combos", 8)
        explicit_result, explicit = self.run_cli("--combos", 8, "--thread-bytes", 0,
            "--locked-bytes", 0, "--terminal-bytes", 0, "--checkpoint-bytes", 0)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(explicit_result.returncode, 0)
        for key in ("storage_bytes", "scratch_bytes", "thread_bytes", "locked_bytes",
                    "terminal_bytes", "checkpoint_bytes", "budgeted_host_bytes"):
            self.assertEqual(implicit[key], explicit[key])
        self.assertEqual(implicit["thread_bytes"], 0)

    def test_tree_construction_and_solve_peaks_are_separate(self):
        args = ("--combos", 1, "--bet", .5, "--raise", .5)
        result, report = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report["tree_build_peak_bytes"],
                         2 * report["tree_bytes"] - report["tree_bytes"] // report["nodes"])
        self.assertGreater(report["tree_build_peak_bytes"], report["solve_host_bytes"])
        self.assertEqual(report["host_bytes"], report["tree_build_peak_bytes"])
        # A device allocation belongs to the solve phase and is absent while
        # the tree is being built. Count the maximum of the two phases.
        device = ("--device", "metal", "--device-available", 1,
                  "--device-extra-bytes", 1024, "--unified", 1)
        result, unified = self.run_cli(*args, *device)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(unified["budgeted_host_bytes"], max(
            unified["tree_build_peak_bytes"], unified["solve_host_bytes"] + unified["device_bytes"]))
        self.assertEqual(unified["budgeted_host_bytes"], unified["tree_build_peak_bytes"])
        limit = unified["budgeted_host_bytes"]
        self.assertEqual(self.run_cli(*args, *device, "--host-bytes", limit)[0].returncode, 0)
        self.assertEqual(self.run_cli(*args, *device, "--host-bytes", limit - 1)[0].returncode, 2)
        result, shared = self.run_cli(*args, *device, "--shared-bytes", 1024)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(shared["budgeted_host_bytes"], max(shared["tree_build_peak_bytes"],
            shared["solve_host_bytes"] + shared["device_bytes"] - shared["shared_bytes"]))

    def test_checkpoint_disk_budget_is_separate(self):
        _, baseline = self.run_cli("--combos", 8)
        args = ("--combos", 8, "--checkpoint-bytes", 4096)
        result, fits = self.run_cli(*args, "--checkpoint-budget-bytes", 4096)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(fits["budgeted_host_bytes"], baseline["budgeted_host_bytes"])
        self.assertEqual(fits["checkpoint_budget_bytes"], 4096)
        result, refused = self.run_cli(*args, "--checkpoint-budget-bytes", 4095)
        self.assertEqual(result.returncode, 2)
        self.assertNotEqual(fits["estimate_hash"], refused["estimate_hash"])
        self.assertEqual(refused["verdict"], "exceeds")
        result, unknown = self.run_cli("--checkpoint-bytes", 2**64 - 1,
                                       "--checkpoint-budget-bytes", 4096)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(unknown["verdict"], "indeterminate")

    def test_extra_bet_and_raise_sizes_follow_budget(self):
        _, basic = self.run_cli("--model", "plo4", "--combos", 8)
        args = ("--model", "plo4", "--combos", 8, "--bet", .5, "--bet", 1,
                "--raise", .5)
        result, expanded = self.run_cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertGreater(expanded["nodes"], basic["nodes"])
        self.assertGreater(expanded["decisions"], basic["decisions"])
        peak = expanded["budgeted_host_bytes"]
        result, limited = self.run_cli(*args, "--host-bytes", peak - 1)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(limited["verdict"], "exceeds")
        # Multiple requested raises may collapse at a stack boundary.
        result, collapsed = self.run_cli(*args, "--raise", 1)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(collapsed["verdict"], "indeterminate")
        self.assertEqual(collapsed["estimate_hash"], "")
        self.assertEqual(collapsed["count_basis"]["public_tree"], "exact bounded tree")
        self.assertEqual(collapsed["count_basis"]["infosets_and_slots"], "unavailable")
        for field in ("actions", "slots", "seat_decisions", "seat_infosets", "seat_slots"):
            self.assertIsNone(collapsed[field], field)

    def test_adaptive_gpu_rejected_by_plan_validation(self):
        result, report = self.run_cli("--precision", "adaptive", "--device", "metal",
                                      "--device-available", 1)
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(report)
        self.assertIn("unsupported execution configuration", result.stderr)

    def test_invalid_inputs_and_no_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            for args in (("--seat0-combos", 0), ("--seat1-combos", 1327),
                         ("--host-bytes", "-1"), ("--host-bytes", "18446744073709551616"),
                         ("--unified", 2), ("--device", "unknown")):
                with self.subTest(args=args):
                    result, report = self.run_cli(*args, cwd=directory)
                    self.assertEqual(result.returncode, 1)
                    self.assertIsNone(report)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_refused_valid_dry_runs_create_no_solver_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            cases = (("exceeds", 2, ("--host-bytes", 1)),
                     ("exceeds", 2, ("--checkpoint-bytes", 4096, "--checkpoint-budget-bytes", 4095)),
                     ("indeterminate", 3, ("--traversal", "sampled")),
                     ("indeterminate", 3, ("--device", "metal")))
            for verdict, code, args in cases:
                with self.subTest(args=args):
                    result, report = self.run_cli(*args, cwd=directory)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertEqual(report["verdict"], verdict)
                    self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
