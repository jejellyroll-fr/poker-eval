#!/usr/bin/env python3
"""Validation coverage for the PLO4 time-to-target probe (issue #284)."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import plo4_time_to_target as probe

SPOT = "k9_certified"
ROLES = {
    entry["method"]: (entry["schedule"], entry["role"])
    for entry in probe.METHODS
}
VALUES = {
    "cfr": 900.0,
    "cfr_vector": 890.0,
    "cfr_plus": 800.0,
    "cfr_plus_chance": 700.0,
    "dcfr": 850.0,
    "dcfr_hs15": 780.0,
    "dcfr_hs30": 720.0,
    "ecfr": 760.0,
    "lcfr": 750.0,
    "pcfr_plus": 680.0,
    "hs_pcfr_plus_15": 660.0,
    "hs_pcfr_plus_30": 640.0,
    "pdcfr_plus": 620.0,
    "wop_cfr": 600.0,
    "vad_cfr": 580.0,
    "wop_cfr_no_warmup": 590.0,
    "wop_cfr_no_prediction": 610.0,
    "wop_cfr_no_discount": 630.0,
    "vad_cfr_no_warmup": 570.0,
    "vad_cfr_no_prediction": 590.0,
    "vad_cfr_no_discount": 610.0,
}


def run(method: str, seed: int, target: float | None, seconds: float,
        exploitability: float, iteration: int = 50,
        range_mode: str = "sampled",
        report_seconds: float | None = None) -> dict:
    outcome = {
        "spot": SPOT,
        "method": method,
        "algorithm": method,
        "schedule": ROLES.get(method, (None, "reference"))[0],
        "role": ROLES.get(method, (None, "reference"))[1],
        "seed": seed,
        "target_mbb": target,
        "seconds": seconds,
        "reached": (exploitability <= target) if target is not None else None,
        "exploitability_mbb_per_game": exploitability,
        "measurement_iteration": iteration,
        "range_mode": range_mode,
    }
    if report_seconds is not None:
        outcome["timing"] = {"elapsed_seconds": report_seconds}
    return outcome


def fixed_run(method: str, seed: int, seconds: float, solve: float,
              br_seconds: float, exploitability: float,
              iteration: int = 160) -> dict:
    outcome = run(method, seed, None, seconds, exploitability, iteration)
    outcome.update({
        "complete": True,
        "br_mode": "exact",
        "guarantee": "nash",
        "stopping_reason": "iteration_budget",
        "game_identity": {"game": "plo4", "board": "Ks9d4c", "pot": 63,
                          "stack": 68.5, "bet_size": 63, "big_blind": 2,
                          "first_to_act": 1, "combos": 64, "range_hashes": ["a", "b"]},
        "chance": {"mode": "enumerated"},
        "dcfr_params": {"alpha": 1.5, "beta": 0.0, "gamma": 2.0},
        "checkpoints": [
            {
                "iteration": iteration,
                "elapsed_seconds": solve + br_seconds,
                "solve_seconds": solve,
                "br_seconds": br_seconds,
                "exploitability_mbb_per_game": exploitability,
            }
        ],
        "timing": {
            "elapsed_seconds": solve + br_seconds,
            "solve_seconds": solve,
            "br_seconds": br_seconds,
            "checkpoints": 1,
        },
    })
    return outcome


class SummaryTests(unittest.TestCase):
    def test_median_and_spread_over_reached_seeds(self) -> None:
        runs = [
            run("dcfr_hs30", 1, 5000.0, 0.30, 4200.0),
            run("dcfr_hs30", 2, 5000.0, 0.10, 4500.0),
            run("dcfr_hs30", 3, 5000.0, 0.20, 4800.0),
        ]
        entry = probe.summarize(runs, [SPOT], [5000.0])[SPOT]["dcfr_hs30"]["5000"]
        self.assertEqual(entry["runs"], 3)
        self.assertEqual(entry["reached"], 3)
        self.assertTrue(entry["all_reached"])
        self.assertAlmostEqual(entry["median_seconds"], 0.20)
        self.assertAlmostEqual(entry["min_seconds"], 0.10)
        self.assertAlmostEqual(entry["max_seconds"], 0.30)

    def test_partial_reach_is_not_reported_as_complete(self) -> None:
        runs = [
            run("dcfr", 1, 1000.0, 0.40, 900.0),
            run("dcfr", 2, 1000.0, 0.50, 1200.0),
        ]
        entry = probe.summarize(runs, [SPOT], [1000.0])[SPOT]["dcfr"]["1000"]
        self.assertEqual(entry["reached"], 1)
        self.assertFalse(entry["all_reached"])
        self.assertAlmostEqual(entry["median_seconds"], 0.40)
        self.assertEqual(entry["exploitability_mbb_per_game"], [900.0, 1200.0])

    def test_unreached_target_has_no_time(self) -> None:
        runs = [run("cfr", 1, 100.0, 1.0, 300.0)]
        entry = probe.summarize(runs, [SPOT], [100.0])[SPOT]["cfr"]["100"]
        self.assertEqual(entry["reached"], 0)
        self.assertIsNone(entry["median_seconds"])

    def test_markdown_marks_unreached(self) -> None:
        runs = [run("cfr", 1, 100.0, 1.0, 300.0)]
        summary = probe.summarize(runs, [SPOT], [100.0])
        table = probe.render_markdown(summary, [SPOT], [100.0])
        self.assertIn("### k9_certified", table)
        self.assertIn("| 100 | cfr | 0/1 | unreached |", table)

    def test_spots_are_rendered_separately(self) -> None:
        runs = [run("cfr", 1, 100.0, 1.0, 50.0)]
        summary = probe.summarize(runs, [SPOT], [100.0])
        table = probe.render_markdown(summary, [SPOT, "a7_dry"], [100.0])
        self.assertNotIn("### a7_dry", table)


class CostReportingTests(unittest.TestCase):
    """Issue #284: memory and certification overhead belong in the table."""

    @staticmethod
    def _measured(
        seed: int, seconds: float, solve: float, br_seconds: float,
        peak_rss: int, exploitability: float,
    ) -> dict:
        outcome = run("dcfr_hs30", seed, 5000.0, seconds, exploitability)
        outcome.update({
            "peak_rss_bytes": peak_rss,
            "storage_bytes": 4096,
            "infosets": 4,
            "stopping_reason": "target_reached",
            "target_bracket": {
                "target_mbb": 5000.0,
                "last_above": None,
                "first_below": {
                    "iteration": 40,
                    "elapsed_seconds": seconds,
                    "solve_seconds": solve,
                    "br_seconds": br_seconds,
                    "exploitability_mbb_per_game": exploitability,
                },
                "bracketed": True,
            },
        })
        return outcome

    def test_summary_reports_memory_and_certification_cost(self) -> None:
        runs = [
            self._measured(1, 0.30, 0.22, 0.08, 100 * 1024 * 1024, 4200.0),
            self._measured(2, 0.20, 0.12, 0.08, 200 * 1024 * 1024, 4300.0),
        ]
        entry = probe.summarize(runs, [SPOT], [5000.0])[SPOT]["dcfr_hs30"]["5000"]
        self.assertAlmostEqual(
            entry["median_solve_seconds_to_first_below"], 0.17
        )
        self.assertAlmostEqual(entry["median_br_seconds_to_first_below"], 0.08)
        self.assertEqual(entry["peak_rss_bytes"]["max"], 200 * 1024 * 1024)
        self.assertAlmostEqual(entry["solver_storage_bytes"]["median"], 4096.0)
        self.assertEqual(entry["stopping_reasons"], ["target_reached"])

    def test_markdown_includes_certification_and_memory(self) -> None:
        runs = [
            self._measured(1, 0.30, 0.22, 0.08, 200 * 1024 * 1024, 4200.0)
        ]
        table = probe.render_markdown(
            probe.summarize(runs, [SPOT], [5000.0]), [SPOT], [5000.0]
        )
        self.assertIn("| solve s | BR s | peak MiB |", table)
        self.assertIn("| 0.220 | 0.080 | 200.0 |", table)

    def test_unknown_memory_is_not_invented(self) -> None:
        entry = probe.summarize(
            [run("cfr", 1, 5000.0, 0.1, 4200.0)], [SPOT], [5000.0]
        )[SPOT]["cfr"]["5000"]
        self.assertIsNone(entry["peak_rss_bytes"]["median"])
        self.assertIsNone(entry["solver_storage_bytes"]["median"])


class MethodEffectTests(unittest.TestCase):
    def test_identical_methods_are_flagged(self) -> None:
        runs = [
            run(method, seed, 5000.0, 0.1, 700.0)
            for method in probe.METHOD_LABELS for seed in (1, 2)
        ]
        self.assertTrue(probe.methods_are_inert(runs))

    def test_different_methods_are_a_comparison(self) -> None:
        runs = [
            run(method, seed, 5000.0, 0.1, VALUES[method])
            for method in probe.METHOD_LABELS for seed in (1, 2)
        ]
        self.assertFalse(probe.methods_are_inert(runs))

    def test_missing_method_is_not_called_inert(self) -> None:
        runs = [
            run("cfr", seed, 5000.0, 0.1, 700.0)
            for seed in (1, 2)
        ]
        self.assertFalse(probe.methods_are_inert(runs))

    def test_identical_groups_are_listed_per_spot(self) -> None:
        runs = []
        for seed in (1, 2):
            runs.append(run("cfr_plus", seed, None, 0.1, 700.0))
            runs.append(run("cfr_plus_chance", seed, None, 0.1, 700.0))
            runs.append(run("cfr", seed, None, 0.1, 800.0))
        groups = probe.identical_method_groups(runs)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["methods"], ["cfr_plus", "cfr_plus_chance"])
        self.assertEqual(groups[0]["spot"], SPOT)

    def test_different_methods_are_not_grouped(self) -> None:
        runs = [
            run("cfr_plus", 1, None, 0.1, 700.0),
            run("cfr_plus_chance", 1, None, 0.1, 690.0),
        ]
        self.assertEqual(probe.identical_method_groups(runs), [])


class ParsingTests(unittest.TestCase):
    def test_methods_are_selectable_and_duplicates_are_rejected(self) -> None:
        self.assertEqual(
            probe.parse_methods("vad_cfr, wop_cfr"),
            ["vad_cfr", "wop_cfr"],
        )
        self.assertEqual(probe.parse_methods("all"), list(probe.METHOD_LABELS))
        with self.assertRaises(Exception):
            probe.parse_methods("vad_cfr,unknown")
        with self.assertRaises(Exception):
            probe.parse_methods("vad_cfr,vad_cfr")

    def test_targets_are_sorted_and_positive(self) -> None:
        self.assertEqual(probe.parse_targets("1000,15000,5000"),
                         [15000.0, 5000.0, 1000.0])
        with self.assertRaises(Exception):
            probe.parse_targets("0")
        with self.assertRaises(Exception):
            probe.parse_targets("-5")

    def test_seeds_reject_negatives(self) -> None:
        self.assertEqual(probe.parse_seeds("1,2,3"), [1, 2, 3])
        with self.assertRaises(Exception):
            probe.parse_seeds("-1")

    def test_spots_can_be_selected_or_all(self) -> None:
        self.assertEqual(probe.parse_spots("all"), list(probe.spot_ids()))
        self.assertEqual(
            probe.parse_spots("k9_certified,a7_dry"),
            ["k9_certified", "a7_dry"],
        )
        with self.assertRaises(Exception):
            probe.parse_spots("nope")

    def test_fixed_horizon_requires_divisible_interval(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            probe.main([
                "probe", "--fixed-horizon", "--iterations", "160",
                "--interval", "3",
            ])

    def test_hydra_spots_are_opt_in(self) -> None:
        hydra = ["hydra_a_k9632", "hydra_b_qj843", "hydra_c_t9872"]
        for identifier in hydra:
            self.assertNotIn(identifier, probe.spot_ids())
            self.assertIn(identifier, probe.known_spot_ids())
        self.assertEqual(probe.parse_spots("hydra"), hydra)
        self.assertEqual(
            probe.parse_spots("k9_certified,hydra_b_qj843"),
            ["k9_certified", "hydra_b_qj843"],
        )

    def test_hydra_spots_match_the_published_pot_and_stack(self) -> None:
        # 20 bb pot and 80 bb behind at the probe's 2-chip big blind, the
        # only game parameters the board-matched proxies share with Hydra.
        boards = {
            "hydra_a_k9632": "Ks9h6d3c2h",
            "hydra_b_qj843": "QhJh8h4s3d",
            "hydra_c_t9872": "Ts9s8d7c2h",
        }
        for identifier, board in boards.items():
            spot = probe.spot_by_id(identifier)
            self.assertEqual(spot["board"], board)
            self.assertEqual(spot["street"], "river")
            self.assertEqual(spot["pot"], 20 * probe.BIG_BLIND)
            self.assertEqual(spot["stack"], 80 * probe.BIG_BLIND)
            self.assertEqual(spot["group"], "hydra")

    def test_spots_declare_street_specific_distinct_cards(self) -> None:
        turn_spots = [spot for spot in probe.SPOTS
                      if spot["street"] == "turn"]
        self.assertEqual(len(turn_spots), 5)
        for spot in probe.SPOTS:
            cards = [
                spot["board"][index:index + 2]
                for index in range(0, len(spot["board"]), 2)
            ]
            expected = 4 if spot["street"] == "turn" else 5
            self.assertEqual(len(cards), expected, spot["id"])
            self.assertEqual(len(set(cards)), expected, spot["id"])
            self.assertLessEqual(spot["bet_size"], spot["stack"], spot["id"])


class TurnChanceTests(unittest.TestCase):
    def test_run_records_turn_chance_contract_and_river_work(self) -> None:
        def write_report(command, **kwargs):
            output = Path(command[command.index("--output") + 1])
            output.write_text(json.dumps({
                "game": "plo4", "board": "Ks9d4c2h", "pot": 63, "stack": 68.5,
                "bet_size": 63, "big_blind": 2, "first_to_act": 1, "seed": 7,
                "target_mbb": 0, "range_hashes": ["sha256:" + "a" * 64] * 2,
                "metrics": {
                    "exploitability_mbb_per_game": 900.0,
                    "nash_conv": 3.6, "br_gap": [1.8, 1.8], "measurement_iteration": 10,
                    "terminal_value_batches": 2,
                    "terminal_value_slots": 8,
                    "terminal_showdown_batches": 3,
                    "br_mode": "exact",
                    "guarantee": "nash",
                    "infosets": 4,
                    "storage_bytes": 4096,
                    "bytes_per_infoset": 1024.0,
                    "full_vector_update_passes": 10,
                    "full_vector_update_passes_available": True,
                },
                "combos": 2,
                "range_mode": "sampled",
                "chance": {
                    "mode": "enumerated",
                    "candidate_outcomes": 48,
                    "weight_per_candidate": 1.0 / 48.0,
                    "legal_outcomes_per_combo_pair": 40,
                    "weighting": "uniform candidate rivers; exact compatible mass",
                },
                "progress": {"iteration": 10, "complete": True, "target_reached": False},
                "checkpoints": [{
                    "iteration": 10,
                    "terminal_value_batches": 2,
                    "terminal_value_slots": 8,
                    "terminal_showdown_batches": 3,
                    "elapsed_seconds": 1.0,
                    "solve_seconds": 0.8,
                    "br_seconds": 0.2,
                    "exploitability_mbb_per_game": 900.0,
                }],
                "timing": {
                    "solve_seconds": 0.8, "br_seconds": 0.2,
                    "checkpoints": 1,
                },
                "peak_rss_bytes": 4096,
            }), encoding="utf-8")
            return mock.Mock(returncode=0, stderr="")

        with tempfile.TemporaryDirectory() as directory, mock.patch.object(
            probe.subprocess, "run", side_effect=write_report
        ):
            outcome = probe.run_once(
                Path("solver"), probe.spot_by_id("k9_certified_turn"),
                CommandTests._method("cfr"), 7, None, 10, 10, 2,
                Path(directory),
            )

        self.assertEqual(outcome["chance"]["candidate_outcomes"], 48)
        self.assertEqual(outcome["range_mode"], "sampled")
        self.assertEqual(outcome["guarantee"], "nash")
        self.assertEqual(outcome["terminal_showdown_batches"], 3)
        self.assertEqual(outcome["terminal_river_evaluations"], 144)

    def test_turn_chance_contract_matches_phase_a_fixture(self) -> None:
        contract = probe.build_document(
            mock.Mock(
                methods=["cfr", "cfr_plus", "cfr_plus_chance"],
                baseline_method="cfr",
                targets=[1000.0],
                seeds=[1, 2],
                combos=4,
                iterations=160,
                interval=10,
                omit_checkpoints=True,
            ),
            ["k9_certified_turn"],
            [],
            {"k9_certified_turn": {
                "cfr_plus_chance": "PE_CAP_DIRECT_CHANCE_SAMPLING unavailable"
            }},
            fixed_horizon=False,
        )["chance_contract"]
        self.assertEqual(contract["turn_mode"], "enumerated_terminal_exact")
        self.assertEqual(contract["candidate_outcomes"], 48)
        self.assertAlmostEqual(contract["weight_per_candidate"], 1.0 / 48.0)
        self.assertEqual(contract["legal_outcomes_per_combo_pair"], 40)

    def test_turn_chance_preset_reports_the_missing_capability(self) -> None:
        reason = probe.preflight(
            Path("solver"), probe.spot_by_id("k9_certified_turn"),
            CommandTests._method("cfr_plus_chance"), Path("scratch"),
        )
        self.assertIn("PE_CAP_DIRECT_CHANCE_SAMPLING", reason)
        self.assertIn("48-card turn runout", reason)
        self.assertIn("no explicit chance", reason)

    def test_turn_to_river_cost_report_includes_all_three_ratios(self) -> None:
        outcome = fixed_run("cfr", 1, 3.0, 2.0, 1.0, 800.0)
        outcome.update({
            "spot": "k9_certified_turn",
            "iterations_run": 160,
            "peak_rss_bytes": 1024,
        })
        report = probe.turn_river_cost_comparison(
            [outcome], ["k9_certified_turn"]
        )["ratios"]["k9_certified_turn"]["cfr"]
        self.assertEqual(report["status"], "reported")
        self.assertEqual(report["river_spot"], "k9_certified")
        self.assertIsNotNone(
            report["turn_to_river_ratio"]["solve_ms_per_iteration"]
        )
        self.assertIsNotNone(
            report["turn_to_river_ratio"]["br_seconds_per_certification"]
        )
        self.assertEqual(report["br_certification_measurements"]["turn_runs"], [1])
        self.assertTrue(
            all(count == 16 for count in
                report["br_certification_measurements"]["river_runs"])
        )
        self.assertIsNotNone(report["turn_to_river_ratio"]["peak_rss_bytes"])


class CommandTests(unittest.TestCase):
    @staticmethod
    def _method(label: str) -> dict:
        return next(
            entry for entry in probe.METHODS if entry["method"] == label
        )

    def test_command_pins_spot_and_method(self) -> None:
        spot = probe.spot_by_id("a7_dry")
        command = probe.build_command(
            Path("solver"), spot, self._method("dcfr_hs30"), 7, 5000.0,
            100, 8, 512, Path("out.json"),
        )
        self.assertEqual(command[command.index("--board") + 1], "As7c5d3h2s")
        self.assertEqual(command[command.index("--algorithm") + 1], "dcfr")
        self.assertEqual(
            command[command.index("--dcfr-schedule") + 1], "hs30"
        )
        self.assertEqual(
            command[command.index("--target-mbb") + 1], f"{5000.0:.17g}"
        )

    def test_non_dcfr_method_has_no_schedule_flag(self) -> None:
        spot = probe.spot_by_id("k9_certified")
        command = probe.build_command(
            Path("solver"), spot, self._method("cfr_plus"), 7, None,
            160, 2, 512, Path("out.json"),
        )
        self.assertEqual(command[command.index("--algorithm") + 1], "cfr+")
        self.assertNotIn("--dcfr-schedule", command)
        self.assertNotIn("--target-mbb", command)

    def test_ablation_method_is_explicit_in_solver_command(self) -> None:
        command = probe.build_command(
            Path("solver"), probe.spot_by_id("k9_certified"),
            self._method("wop_cfr_no_prediction"), 7, None,
            1000, 100, 512, Path("out.json"),
        )
        self.assertEqual(command[command.index("--algorithm") + 1], "wop-cfr")
        self.assertEqual(command[command.index("--ablation") + 1], "no-prediction")

    def test_only_no_warmup_ablation_bypasses_warmup_preflight(self) -> None:
        no_warmup = self._method("wop_cfr_no_warmup")
        no_prediction = self._method("wop_cfr_no_prediction")
        self.assertEqual(no_warmup["minimum_iterations"], 1)
        self.assertEqual(no_warmup["preflight_iterations"], 2)
        self.assertEqual(no_prediction["minimum_iterations"], 501)
        self.assertEqual(no_prediction["preflight_iterations"], 501)

    def test_experimental_methods_preflight_through_average_warmup(self) -> None:
        for label in ("vad_cfr", "wop_cfr"):
            with self.subTest(method=label), mock.patch.object(
                probe, "build_command", wraps=probe.build_command
            ) as build, mock.patch.object(
                probe.subprocess, "run", return_value=mock.Mock(returncode=0)
            ):
                error = probe.preflight(
                    Path("solver"), probe.spot_by_id(SPOT),
                    self._method(label), Path("scratch"),
                )

            self.assertIsNone(error)
            self.assertEqual(build.call_args.kwargs["iterations"], 501)
            self.assertEqual(build.call_args.kwargs["interval"], 501)

    def test_experimental_methods_skip_invalid_average_horizons(self) -> None:
        def fake_run_once(solver, spot, method, seed, target,
                          iterations, interval, combos, workdir):
            return fixed_run(method["method"], seed, 0.1, 0.08, 0.02,
                             VALUES[method["method"]], iterations)

        for label in ("vad_cfr", "wop_cfr"):
            with (
                self.subTest(method=label),
                tempfile.TemporaryDirectory() as directory,
            ):
                solver = Path(directory) / "solver"
                solver.write_text("", encoding="utf-8")
                output = Path(directory) / "report.json"
                with (
                    mock.patch.object(probe, "preflight", return_value=None),
                    mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                    redirect_stdout(io.StringIO()),
                    redirect_stderr(io.StringIO()),
                ):
                    status = probe.main([
                        "probe", "--solver", str(solver), "--fixed-horizon",
                        "--iterations", "100", "--interval", "10",
                        "--seeds", "1", "--spot", SPOT,
                        "--methods", f"{label},cfr",
                        "--output", str(output),
                    ])
                self.assertEqual(status, 0)
                document = json.loads(output.read_text(encoding="utf-8"))
                self.assertEqual(
                    {
                        entry["method"]
                        for entry in document["methods"]["compared"]
                    },
                    {label, "cfr"},
                )

            self.assertIn(label, document["methods"]["unavailable"][SPOT])
            self.assertIn(
                "below the minimum 501",
                document["methods"]["unavailable"][SPOT][label],
            )
            self.assertNotIn(label, document["summary"][SPOT])


class FixedHorizonTests(unittest.TestCase):
    def _runs(self) -> list[dict]:
        return [
            fixed_run("cfr", 1, 3.0, 2.0, 1.0, 800.0),
            fixed_run("dcfr", 1, 3.2, 2.2, 1.0, 750.0),
        ]

    def test_summary_separates_solve_from_br(self) -> None:
        summary = probe.summarize_fixed(self._runs(), [SPOT])
        entry = summary[SPOT]["dcfr"]
        self.assertEqual(entry["completed"], 1)
        self.assertAlmostEqual(entry["median_solve_seconds"], 2.2)
        self.assertAlmostEqual(
            entry["median_solve_ms_per_iteration"], 2.2 / 160.0 * 1000.0
        )
        self.assertAlmostEqual(entry["median_br_seconds"], 1.0)
        self.assertEqual(entry["median_final_iteration"], 160.0)

    def test_paired_seed_uncertainty_uses_same_seed_differences(self) -> None:
        runs = []
        for seed, baseline, candidate in (
            (1, 100.0, 90.0),
            (2, 120.0, 100.0),
            (3, 140.0, 110.0),
        ):
            runs.extend((
                fixed_run("cfr", seed, 1.0, 0.8, 0.2, baseline),
                fixed_run("dcfr", seed, 1.0, 0.8, 0.2, candidate),
            ))

        entry = probe.paired_seed_uncertainty(runs, [SPOT])["spots"][SPOT][
            "dcfr"
        ]
        self.assertEqual(entry["status"], "reported")
        self.assertEqual(entry["paired_seeds"], [1, 2, 3])
        self.assertEqual(
            [pair["difference_mbb_per_game"] for pair in entry["paired_differences"]],
            [-10.0, -20.0, -30.0],
        )
        self.assertAlmostEqual(entry["mean_difference_mbb_per_game"], -20.0)
        self.assertAlmostEqual(entry["sample_sd_mbb_per_game"], 10.0)
        half_width = 4.303 * 10.0 / (3.0 ** 0.5)
        self.assertAlmostEqual(
            entry["ci95_lower_mbb_per_game"], -20.0 - half_width
        )
        self.assertAlmostEqual(
            entry["ci95_upper_mbb_per_game"], -20.0 + half_width
        )

    def test_paired_seed_uncertainty_accepts_selected_baseline(self) -> None:
        runs = []
        for seed, reference, candidate in ((1, 100.0, 80.0), (2, 120.0, 90.0)):
            runs.extend((
                fixed_run("cfr", seed, 1.0, 0.8, 0.2, 150.0),
                fixed_run("cfr_plus", seed, 1.0, 0.8, 0.2, reference),
                fixed_run("pcfr_plus", seed, 1.0, 0.8, 0.2, candidate),
            ))

        report = probe.paired_seed_uncertainty(
            runs, [SPOT], baseline="cfr_plus"
        )
        self.assertEqual(report["baseline_method"], "cfr_plus")
        self.assertEqual(
            [pair["difference_mbb_per_game"] for pair in
             report["spots"][SPOT]["pcfr_plus"]["paired_differences"]],
            [-20.0, -30.0],
        )

    def test_equal_time_quality_uses_latest_checkpoint_before_shared_budget(self) -> None:
        cfr = fixed_run("cfr", 1, 10.0, 8.0, 2.0, 80.0)
        cfr["checkpoints"] = [
            {"iteration": 80, "elapsed_seconds": 4.0,
             "exploitability_mbb_per_game": 100.0},
            {"iteration": 160, "elapsed_seconds": 9.0,
             "exploitability_mbb_per_game": 80.0},
        ]
        dcfr = fixed_run("dcfr", 1, 8.0, 7.0, 1.0, 70.0)
        dcfr["checkpoints"] = [
            {"iteration": 80, "elapsed_seconds": 3.0,
             "exploitability_mbb_per_game": 90.0},
            {"iteration": 160, "elapsed_seconds": 7.0,
             "exploitability_mbb_per_game": 70.0},
        ]

        report = probe.equal_time_quality(
            [cfr, dcfr], [SPOT], ["cfr", "dcfr"], baseline="cfr"
        )
        spot = report["spots"][SPOT]
        self.assertEqual(spot["status"], "reported")
        self.assertEqual(spot["common_time_budget_seconds"]["median"], 8.0)
        cfr_row = spot["methods"]["cfr"]["per_seed"][0]
        dcfr_row = spot["methods"]["dcfr"]["per_seed"][0]
        self.assertEqual(cfr_row["iteration"], 80)
        self.assertEqual(cfr_row["exploitability_mbb_per_game"], 100.0)
        self.assertEqual(dcfr_row["iteration"], 160)
        self.assertEqual(
            spot["methods"]["dcfr"][
                "paired_difference_vs_baseline_mbb_per_game"
            ]["per_seed"], [-30.0]
        )

    def test_equal_time_quality_excludes_seed_without_matched_checkpoints(self) -> None:
        cfr = fixed_run("cfr", 1, 2.0, 1.8, 0.2, 100.0)
        cfr["checkpoints"][0]["elapsed_seconds"] = 2.5
        dcfr = fixed_run("dcfr", 1, 4.0, 3.8, 0.2, 90.0)

        spot = probe.equal_time_quality(
            [cfr, dcfr], [SPOT], ["cfr", "dcfr"], baseline="cfr"
        )["spots"][SPOT]
        self.assertEqual(spot["status"], "no_common_completed_checkpoints")
        self.assertEqual(spot["matched_seed_count"], 0)
        self.assertEqual(spot["methods"]["dcfr"]["per_seed"], [])

    def test_paired_seed_uncertainty_reports_unpaired_and_single_seed(self) -> None:
        runs = [
            fixed_run("cfr", 1, 1.0, 0.8, 0.2, 100.0),
            fixed_run("cfr", 2, 1.0, 0.8, 0.2, 120.0),
            fixed_run("dcfr", 1, 1.0, 0.8, 0.2, 90.0),
            fixed_run("dcfr", 3, 1.0, 0.8, 0.2, 80.0),
        ]
        entry = probe.paired_seed_uncertainty(runs, [SPOT])["spots"][SPOT][
            "dcfr"
        ]
        self.assertEqual(entry["status"], "insufficient_pairs")
        self.assertEqual(entry["paired_seeds"], [1])
        self.assertEqual(entry["unpaired_baseline_seeds"], [2])
        self.assertEqual(entry["unpaired_candidate_seeds"], [3])
        self.assertIsNone(entry["ci95_lower_mbb_per_game"])
        self.assertIsNone(entry["ci95_upper_mbb_per_game"])

    def test_paired_seed_uncertainty_rejects_duplicate_seed_rows(self) -> None:
        runs = [
            fixed_run("cfr", 1, 1.0, 0.8, 0.2, 100.0),
            fixed_run("cfr", 1, 1.0, 0.8, 0.2, 101.0),
        ]
        with self.assertRaisesRegex(ValueError, "duplicate fixed-horizon run"):
            probe.paired_seed_uncertainty(runs, [SPOT])

    def test_paired_seed_uncertainty_rejects_different_horizons(self) -> None:
        candidate = fixed_run("dcfr", 1, 1.0, 0.8, 0.2, 90.0)
        candidate["checkpoints"][0]["iteration"] = 159
        runs = [
            fixed_run("cfr", 1, 1.0, 0.8, 0.2, 100.0),
            candidate,
        ]
        entry = probe.paired_seed_uncertainty(runs, [SPOT])["spots"][SPOT][
            "dcfr"
        ]
        self.assertEqual(entry["status"], "incompatible_pair_inputs")
        self.assertEqual(entry["incompatible_seeds"], [1])
        self.assertEqual(entry["paired_seed_count"], 0)

    def test_comparisons_reject_unmatched_game_or_missing_evidence(self) -> None:
        import copy

        reference = fixed_run("cfr", 1, 1.0, 0.8, 0.2, 100.0)
        for field in ("board", "pot", "stack", "bet_size", "first_to_act", "range_hashes",
                      "chance", "missing_identity", "conflicting_range_hashes"):
            candidate = copy.deepcopy(fixed_run("dcfr", 1, 1.0, 0.8, 0.2, 90.0))
            if field == "chance":
                candidate["chance"]["mode"] = "sampled"
            elif field == "missing_identity":
                candidate.pop("game_identity")
            elif field == "conflicting_range_hashes":
                candidate["range_hashes"] = ["other", "range"]
            else:
                candidate["game_identity"][field] = "different"
            with self.subTest(field=field):
                paired = probe.paired_seed_uncertainty([reference, candidate], [SPOT])
                entry = paired["spots"][SPOT]["dcfr"]
                self.assertEqual(entry["incompatible_seeds"], [1])
                self.assertEqual(entry["paired_seed_count"], 0)
                timed = probe.equal_time_quality([reference, candidate], [SPOT], ["cfr", "dcfr"], "cfr")
                self.assertEqual(timed["spots"][SPOT]["incompatible_seeds"], [1])
                self.assertEqual(timed["spots"][SPOT]["matched_seed_count"], 0)

    def test_fixed_markdown_discloses_paired_uncertainty(self) -> None:
        runs = [
            fixed_run("cfr_plus", 1, 1.0, 0.8, 0.2, 100.0),
            fixed_run("cfr_plus", 2, 1.0, 0.8, 0.2, 120.0),
            fixed_run("dcfr", 1, 1.0, 0.8, 0.2, 90.0),
            fixed_run("dcfr", 2, 1.0, 0.8, 0.2, 110.0),
        ]
        paired = probe.paired_seed_uncertainty(
            runs, [SPOT], baseline="cfr_plus"
        )
        table = probe.render_fixed_markdown(
            probe.summarize_fixed(runs, [SPOT]), [SPOT], paired
        )
        self.assertIn("## Paired seed uncertainty", table)
        self.assertIn("candidate minus cfr_plus exploitability", table)
        self.assertIn("| dcfr | 2 | -10.000 |", table)

    def test_markdown_reports_completion_and_horizon(self) -> None:
        table = probe.render_fixed_markdown(
            probe.summarize_fixed(self._runs(), [SPOT]), [SPOT]
        )
        self.assertIn("### k9_certified", table)
        self.assertIn("| dcfr | control | 1/1 | 160 |", table)

    def test_intermediate_reports_go_to_a_scratch_directory(self) -> None:
        seen: list[Path] = []

        def fake_run_once(solver, spot, method, seed, target,
                          iterations, interval, combos, workdir):
            seen.append(Path(workdir))
            return fixed_run(method["method"], seed, 0.1, 0.08, 0.02,
                             VALUES[method["method"]], iterations)

        with tempfile.TemporaryDirectory() as directory:
            solver = Path(directory) / "solver"
            solver.write_text("", encoding="utf-8")
            output = Path(directory) / "baseline.json"
            with (
                mock.patch.object(probe, "preflight", return_value=None),
                mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                probe.main([
                    "probe", "--solver", str(solver), "--fixed-horizon",
                    "--iterations", "160", "--seeds", "1",
                    "--spot", SPOT, "--output", str(output),
                ])
            self.assertEqual(
                [path.name for path in output.parent.glob("report-*.json")], []
            )

        self.assertTrue(seen)
        self.assertEqual(len(set(seen)), 1)
        self.assertFalse(seen[0].exists())

    def test_cli_records_selected_paired_baseline(self) -> None:
        values = {"cfr_plus": 100.0, "pcfr_plus": 80.0}

        def fake_run_once(solver, spot, method, seed, target,
                          iterations, interval, combos, workdir):
            value = values[method["method"]] - 10.0 * (seed - 1)
            return fixed_run(method["method"], seed, 0.1, 0.08, 0.02,
                             value, iterations)

        with tempfile.TemporaryDirectory() as directory:
            solver = Path(directory) / "solver"
            solver.write_text("", encoding="utf-8")
            output = Path(directory) / "report.json"
            with (
                mock.patch.object(probe, "preflight", return_value=None),
                mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                status = probe.main([
                    "probe", "--solver", str(solver), "--fixed-horizon",
                    "--iterations", "100", "--interval", "10",
                    "--seeds", "1,2", "--spot", SPOT,
                    "--methods", "cfr_plus,pcfr_plus",
                    "--baseline-method", "cfr_plus", "--output", str(output),
                ])
            document = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(status, 0)
        self.assertEqual(document["methods"]["comparison_baseline"], "cfr_plus")
        self.assertEqual(
            document["paired_seed_uncertainty"]["baseline_method"], "cfr_plus"
        )
        self.assertEqual(
            document["paired_seed_uncertainty"]["spots"][SPOT]["pcfr_plus"][
                "paired_seed_count"
            ],
            2,
        )

    def test_omit_checkpoints_keeps_summary_and_metrics(self) -> None:
        def fake_run_once(solver, spot, method, seed, target,
                          iterations, interval, combos, workdir):
            return fixed_run(method["method"], seed, 0.1, 0.08, 0.02,
                             VALUES[method["method"]], iterations)

        with tempfile.TemporaryDirectory() as directory:
            solver = Path(directory) / "solver"
            solver.write_text("", encoding="utf-8")
            output = Path(directory) / "trimmed.json"
            with (
                mock.patch.object(probe, "preflight", return_value=None),
                mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                status = probe.main([
                    "probe", "--solver", str(solver), "--fixed-horizon",
                    "--iterations", "160", "--seeds", "1", "--spot", SPOT,
                    "--omit-checkpoints", "--output", str(output),
                ])
            self.assertEqual(status, 0)
            document = json.loads(output.read_text(encoding="utf-8"))

        self.assertTrue(document["checkpoints_omitted"])
        for outcome in document["runs"]:
            self.assertNotIn("checkpoints", outcome)
        self.assertEqual(
            document["summary"][SPOT]["dcfr_hs30"][
                "median_exploitability_mbb_per_game"
            ],
            720.0,
        )

    def test_unavailable_method_is_recorded_per_spot(self) -> None:
        def fake_preflight(solver, spot, method, workdir):
            if method["method"] == "cfr_plus_chance":
                return "pe-plo4-lane-a exited with 1: solve failed"
            return None

        def fake_run_once(solver, spot, method, seed, target,
                          iterations, interval, combos, workdir):
            return fixed_run(method["method"], seed, 0.1, 0.08, 0.02,
                             VALUES[method["method"]], iterations)

        with tempfile.TemporaryDirectory() as directory:
            solver = Path(directory) / "solver"
            solver.write_text("", encoding="utf-8")
            output = Path(directory) / "report.json"
            with (
                mock.patch.object(probe, "preflight", side_effect=fake_preflight),
                mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                status = probe.main([
                    "probe", "--solver", str(solver), "--fixed-horizon",
                    "--iterations", "160", "--seeds", "1", "--spot", SPOT,
                    "--output", str(output),
                ])
            self.assertEqual(status, 0)
            document = json.loads(output.read_text(encoding="utf-8"))

        unavailable = document["methods"]["unavailable"][SPOT]
        self.assertIn("cfr_plus_chance", unavailable)
        self.assertIn("solve failed", unavailable["cfr_plus_chance"])
        self.assertNotIn(
            "cfr_plus_chance", document["summary"][SPOT]
        )
        self.assertIn("cfr_plus", document["summary"][SPOT])


class TargetBracketTests(unittest.TestCase):
    def test_bracket_reports_last_above_and_first_below(self) -> None:
        checkpoints = [
            {"iteration": 5, "elapsed_seconds": 0.1,
             "exploitability_mbb_per_game": 2500.0},
            {"iteration": 10, "elapsed_seconds": 0.3,
             "exploitability_mbb_per_game": 1271.0},
            {"iteration": 15, "elapsed_seconds": 0.5,
             "exploitability_mbb_per_game": 800.0},
        ]
        bracket = probe.target_bracket(checkpoints, 1000.0)
        self.assertTrue(bracket["bracketed"])
        self.assertEqual(bracket["last_above"]["iteration"], 10)
        self.assertEqual(bracket["first_below"]["iteration"], 15)

    def test_unreached_target_has_no_first_below(self) -> None:
        bracket = probe.target_bracket(
            [{"iteration": 5, "elapsed_seconds": 0.1,
              "exploitability_mbb_per_game": 2500.0}], 1000.0
        )
        self.assertFalse(bracket["bracketed"])
        self.assertIsNone(bracket["first_below"])

    def test_target_already_met_has_no_last_above(self) -> None:
        bracket = probe.target_bracket(
            [{"iteration": 5, "elapsed_seconds": 0.1,
              "exploitability_mbb_per_game": 800.0}], 1000.0
        )
        self.assertTrue(bracket["bracketed"])
        self.assertIsNone(bracket["last_above"])


class SeedEffectTests(unittest.TestCase):
    """Issue #284: repeated seeds must actually change a sampled range."""

    def test_identical_seeds_on_a_sampled_range_are_flagged(self) -> None:
        runs = [
            run("cfr", 1, 5000.0, 0.1, 800.0),
            run("cfr", 2, 5000.0, 0.1, 800.0),
        ]
        self.assertTrue(probe.seeds_are_inert(runs))

    def test_enumerated_range_is_not_flagged(self) -> None:
        runs = [
            run("cfr", 1, 5000.0, 0.1, 800.0, range_mode="enumerated"),
            run("cfr", 2, 5000.0, 0.1, 800.0, range_mode="enumerated"),
        ]
        self.assertFalse(probe.seeds_are_inert(runs))

    def test_single_seed_is_not_a_distribution(self) -> None:
        self.assertFalse(
            probe.seeds_are_inert([run("cfr", 1, 5000.0, 0.1, 800.0)])
        )

    def test_different_measurements_are_a_distribution(self) -> None:
        runs = [
            run("cfr", 1, 5000.0, 0.1, 800.0),
            run("cfr", 2, 5000.0, 0.1, 790.0),
        ]
        self.assertFalse(probe.seeds_are_inert(runs))

    def test_mixed_range_modes_are_not_flagged(self) -> None:
        runs = [
            run("cfr", 1, 5000.0, 0.1, 800.0, range_mode="sampled"),
            run("cfr", 2, 5000.0, 0.1, 800.0, range_mode="enumerated"),
        ]
        self.assertFalse(probe.seeds_are_inert(runs))


class StallGuardTests(unittest.TestCase):
    """Issue #284: a stalled machine must not be published as a method time."""

    def test_overhead_is_the_wall_clock_less_the_report(self) -> None:
        outcome = run("cfr", 1, 5000.0, 2.40, 800.0, report_seconds=2.38)
        self.assertAlmostEqual(
            probe.process_overhead_seconds(outcome), 0.02, places=6
        )

    def test_missing_report_has_no_overhead(self) -> None:
        outcome = run("cfr", 1, 5000.0, 2.40, 800.0)
        self.assertIsNone(probe.process_overhead_seconds(outcome))
        self.assertEqual(probe.stalled_runs([outcome]), [])

    def test_small_overhead_is_not_a_stall(self) -> None:
        runs = [run("cfr", 1, 5000.0, 2.40, 800.0, report_seconds=2.385)]
        self.assertEqual(probe.stalled_runs(runs), [])

    def test_large_overhead_names_the_run(self) -> None:
        runs = [run("dcfr_hs30", 37, 250.0, 4.46, 210.0, report_seconds=2.44)]
        stalled = probe.stalled_runs(runs)
        self.assertEqual(len(stalled), 1)
        self.assertEqual(stalled[0]["spot"], SPOT)
        self.assertEqual(stalled[0]["method"], "dcfr_hs30")
        self.assertEqual(stalled[0]["seed"], 37)
        self.assertEqual(stalled[0]["target_mbb"], 250.0)
        self.assertAlmostEqual(
            stalled[0]["overhead_seconds"], 2.02, places=6
        )

    def test_stalled_campaign_fails_the_run(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            solver = Path(directory) / "solver"
            solver.write_text("", encoding="utf-8")
            output = Path(directory) / "report.json"

            def fake_run_once(solver, spot, method, seed, target,
                              iterations, interval, combos, workdir):
                outcome = run(method["method"], seed, target, 4.46,
                              VALUES[method["method"]], report_seconds=2.44)
                outcome.update({"br_mode": "exact", "guarantee": "nash"})
                return outcome

            with (
                mock.patch.object(probe, "preflight", return_value=None),
                mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                status = probe.main([
                    "probe", "--solver", str(solver), "--targets", "1000",
                    "--seeds", "1", "--iterations", "600", "--spot", SPOT,
                    "--output", str(output),
                ])
            document = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(status, 1)
        stalled = document["diagnostics"]["stalled_runs"]
        self.assertEqual(len(stalled), len(probe.METHODS))
        self.assertEqual(
            {entry["method"] for entry in stalled},
            {method["method"] for method in probe.METHODS},
        )
        self.assertAlmostEqual(
            document["diagnostics"]["max_process_overhead_seconds"],
            2.02,
            places=6,
        )


class MainTests(unittest.TestCase):
    def test_registered_presets_are_compared_or_explicitly_unavailable(self) -> None:
        registered = {
            "cfr", "cfr-vector", "cfr+", "cfr+-chance", "dcfr", "ecfr",
            "external-dcfr", "external-ecfr", "external-mccfr",
            "hs-pcfr+-15", "hs-pcfr+-30", "lcfr", "outcome-mccfr",
            "pcfr+", "pdcfr+", "vad-cfr", "wop-cfr", "custom",
        }
        represented = {entry["algorithm"] for entry in probe.METHODS}
        represented.update(
            entry["method"].replace("_", "-")
            for entry in probe.UNSUPPORTED_METHODS
            if entry["method"].replace("_", "-") in registered
        )
        self.assertEqual(represented, registered)

    def test_new_vector_presets_are_compared_without_aliases(self) -> None:
        expected = {
            "cfr_vector": "cfr-vector",
            "ecfr": "ecfr",
            "lcfr": "lcfr",
            "pcfr_plus": "pcfr+",
            "hs_pcfr_plus_15": "hs-pcfr+-15",
            "hs_pcfr_plus_30": "hs-pcfr+-30",
            "pdcfr_plus": "pdcfr+",
            "wop_cfr": "wop-cfr",
            "vad_cfr": "vad-cfr",
        }
        actual = {
            entry["method"]: entry["algorithm"]
            for entry in probe.METHODS
            if entry["method"] in expected
        }
        self.assertEqual(actual, expected)
        unsupported = {entry["method"] for entry in probe.UNSUPPORTED_METHODS}
        self.assertNotIn("hs_pcfr_plus", unsupported)

    def _main(self, exploitability: dict[str, float],
              extra: list[str] | None = None) -> int:
        def fake_run_once(solver, spot, method, seed, target,
                          iterations, interval, combos, workdir):
            outcome = run(method["method"], seed, target, 0.1,
                          exploitability[method["method"]])
            outcome.update({"br_mode": "exact", "guarantee": "nash"})
            return outcome

        with tempfile.TemporaryDirectory() as directory:
            solver = Path(directory) / "solver"
            solver.write_text("", encoding="utf-8")
            output = Path(directory) / "report.json"
            with (
                mock.patch.object(probe, "preflight", return_value=None),
                mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                return probe.main([
                    "probe", "--solver", str(solver), "--targets", "1000",
                    "--seeds", "1", "--iterations", "10", "--spot", SPOT,
                    "--output", str(output),
                ] + (extra or []))

    def test_inert_methods_fail_the_run(self) -> None:
        self.assertEqual(
            self._main({method: 800.0 for method in probe.METHOD_LABELS}), 1
        )

    def test_active_methods_succeed(self) -> None:
        self.assertEqual(self._main(VALUES), 0)

    def test_identical_methods_are_reported(self) -> None:
        values = dict(VALUES)
        values["cfr_plus_chance"] = values["cfr_plus"]
        with tempfile.TemporaryDirectory() as directory:
            solver = Path(directory) / "solver"
            solver.write_text("", encoding="utf-8")
            output = Path(directory) / "report.json"

            def fake_run_once(solver, spot, method, seed, target,
                              iterations, interval, combos, workdir):
                outcome = run(method["method"], seed, target, 0.1,
                              values[method["method"]])
                outcome.update({"br_mode": "exact", "guarantee": "nash"})
                return outcome

            with (
                mock.patch.object(probe, "preflight", return_value=None),
                mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                status = probe.main([
                    "probe", "--solver", str(solver), "--targets", "1000",
                    "--seeds", "1", "--iterations", "10", "--spot", SPOT,
                    "--output", str(output),
                ])
            document = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(status, 0)
        self.assertFalse(document["diagnostics"]["methods_are_inert"])
        groups = document["diagnostics"]["identical_method_groups"]
        self.assertEqual(groups[0]["methods"], ["cfr_plus", "cfr_plus_chance"])

    def test_document_records_spots_and_methods(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            solver = Path(directory) / "solver"
            solver.write_text("", encoding="utf-8")
            output = Path(directory) / "report.json"

            def fake_run_once(solver, spot, method, seed, target,
                              iterations, interval, combos, workdir):
                outcome = run(method["method"], seed, target, 0.1,
                              VALUES[method["method"]])
                outcome.update({"br_mode": "exact", "guarantee": "nash"})
                return outcome

            with (
                mock.patch.object(probe, "preflight", return_value=None),
                mock.patch.object(probe, "run_once", side_effect=fake_run_once),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                probe.main([
                    "probe", "--solver", str(solver), "--targets", "1000",
                    "--seeds", "1", "--iterations", "10",
                    "--spot", "k9_certified,a7_dry",
                    "--output", str(output),
                ])
            document = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(document["schema"], probe.SCHEMA)
        self.assertIn(345, document["related_issues"])
        self.assertEqual(
            [spot["id"] for spot in document["spots"]],
            ["k9_certified", "a7_dry"],
        )
        self.assertEqual(
            document["methods"]["compared"][0]["method"], "cfr"
        )
        self.assertEqual(
            {entry["method"] for entry in document["methods"]["unsupported"]},
            {
                "external_mccfr", "outcome_mccfr", "external_dcfr",
                "external_ecfr", "custom", "ddcfr", "dpcfr_plus",
                "deep_predictive_cfr", "monker_import",
            },
        )
        self.assertIn("cpu_model", document["environment"])
        self.assertFalse(document["diagnostics"]["seeds_are_inert"])
        self.assertEqual(
            document["paired_seed_uncertainty"]["status"],
            "not_applicable_time_to_target_runs_have_different_horizons",
        )
        self.assertEqual(
            document["equal_time_quality"]["status"],
            "not_applicable_time_to_target_runs_have_different_horizons",
        )


class ExactTargetContractTests(unittest.TestCase):
    def report(self):
        return {
            "big_blind": 2,
            "metrics": {"br_mode": "exact", "guarantee": "nash", "nash_conv": 4,
                        "br_gap": [1, 3], "exploitability_mbb_per_game": 1000,
                        "measurement_iteration": 10},
            "checkpoints": [{"iteration": 10, "exploitability_mbb_per_game": 1000}],
            "progress": {"target_reached": False},
        }

    def test_quality_rejects_unverified_and_inconsistent_measurements(self):
        probe.validate_quality(self.report(), None)
        for field, value in [("br_mode", "sampled"), ("guarantee", "estimated"),
                             ("nash_conv", float("nan")), ("br_gap", [1, 2]),
                             ("measurement_iteration", 9),
                             ("exploitability_mbb_per_game", 500)]:
            report = self.report()
            report["metrics"][field] = value
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                probe.validate_quality(report, None)
        with self.assertRaisesRegex(RuntimeError, "target status"):
            probe.validate_quality(self.report(), 2000)
        report = self.report()
        report["checkpoints"].append(dict(report["checkpoints"][0]))
        with self.assertRaisesRegex(RuntimeError, "checkpoint"):
            probe.validate_quality(report, None)

    def test_pot_targets_keep_censoring_and_timing_separate(self):
        reached = fixed_run("cfr", 11, 4, 2, 1, 20)
        reached["checkpoints"] = [
            {"iteration": 5, "elapsed_seconds": 1, "solve_seconds": 0.6,
             "br_seconds": 0.4, "exploitability_mbb_per_game": 100},
            {"iteration": 10, "elapsed_seconds": 2, "solve_seconds": 1.2,
             "br_seconds": 0.8, "exploitability_mbb_per_game": 20}]
        censored = fixed_run("cfr", 23, 4, 2, 1, 100)
        unverified = fixed_run("cfr", 37, 4, 2, 1, 1)
        unverified["br_mode"] = "sampled"
        result = probe.pot_target_analysis([reached, censored, unverified], [SPOT])
        target = result["spots"][SPOT]["cfr"]["0.1"]
        self.assertAlmostEqual(target["target_mbb_per_game"], 31.5)
        self.assertEqual([r["status"] for r in target["runs"]],
                         ["reached", "censored", "unverified"])
        self.assertFalse(target["all_reached"])
        self.assertEqual(target["runs"][0]["bracket"]["last_above"]["iteration"], 5)
        self.assertAlmostEqual(target["reached_br_seconds"]["median"], 1.2)
        self.assertEqual(result["spots"][SPOT]["cfr"]["0.01"]["reached"], 0)


if __name__ == "__main__":
    unittest.main()
