#!/usr/bin/env python3
"""Unit tests for the board-matched Hydra PLO4 river comparison (#284)."""

from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hydra_plo4_comparison as comparison  # noqa: E402
import plo4_time_to_target as probe  # noqa: E402

REFERENCE = json.loads(
    comparison.DEFAULT_REFERENCE.read_text(encoding="utf-8")
)


def _checkpoints(values: dict[int, float]) -> list[dict[str, float]]:
    return [
        {
            "iteration": iteration,
            "elapsed_seconds": iteration * 0.011,
            "solve_seconds": iteration * 0.01,
            "br_seconds": iteration * 0.001,
            "exploitability_mbb_per_game": value,
        }
        for iteration, value in sorted(values.items())
    ]


def _run(spot: str, method: str, seed: int,
         values: dict[int, float]) -> dict[str, object]:
    last = max(values)
    return {
        "spot": spot,
        "method": method,
        "seed": seed,
        "iterations_run": last,
        "br_mode": "exact",
        "guarantee": "nash",
        "range_mode": "sampled",
        "peak_rss_bytes": 4 * 1024 * 1024,
        "timing": {"solve_seconds": last * 0.01, "br_seconds": 0.5},
        "checkpoints": _checkpoints(values),
    }


def _campaign() -> dict[str, object]:
    spot = probe.spot_by_id("hydra_a_k9632")
    fast = {100: 30.0, 250: 10.0, 500: 1.5, 1000: 0.5}
    slow = {100: 40.0, 250: 15.0, 500: 3.0, 1000: 1.5}
    return {
        "campaign_mode": "fixed-horizon",
        "checkpoints_omitted": False,
        "schema": probe.SCHEMA,
        "game": {
            "big_blind": probe.BIG_BLIND, "combos": 1024,
            "iterations_cap": 1000, "exploitability_interval": 50,
            "seeds": [11, 23],
        },
        "spots": [{key: spot[key] for key in (
            "id", "street", "board", "pot", "stack", "bet_size")}],
        "runs": [
            _run("hydra_a_k9632", "dcfr", 11, fast),
            _run("hydra_a_k9632", "dcfr", 23, fast),
            _run("hydra_a_k9632", "cfr_plus", 11, fast),
            _run("hydra_a_k9632", "cfr_plus", 23, slow),
        ],
    }


class ConversionTests(unittest.TestCase):
    def test_percent_and_mbb_round_trip_at_a_20bb_pot(self) -> None:
        self.assertAlmostEqual(comparison.mbb_from_percent(0.1, 20), 20.0)
        self.assertAlmostEqual(comparison.mbb_from_percent(0.005, 20), 1.0)
        self.assertAlmostEqual(comparison.percent_of_pot(0.34, 20), 0.0017)

    def test_reference_conversions_match_the_published_percents(self) -> None:
        pot_bb = REFERENCE["game"]["pot_bb"]
        for spot in REFERENCE["spots"]:
            for key, percent in spot["exploitability_percent_of_pot"].items():
                self.assertAlmostEqual(
                    spot["exploitability_mbb_per_hand_assumed"][key],
                    comparison.mbb_from_percent(percent, pot_bb),
                    places=9, msg=f"{spot['id']} @ {key}",
                )

    def test_reference_spots_exist_in_the_probe_with_the_same_board(self) -> None:
        for spot in REFERENCE["spots"]:
            probe_spot = probe.spot_by_id(spot["poker_eval_spot"])
            self.assertEqual(probe_spot["board"], spot["board"])


class ComparisonTests(unittest.TestCase):
    def test_summary_reports_medians_and_unreached_targets(self) -> None:
        document = comparison.build_comparison(
            _campaign(), REFERENCE, [0.1, 0.01, 0.005]
        )
        self.assertFalse(document["comparable"])
        board = document["boards"][0]
        self.assertEqual(board["hydra_spot"], "A")
        self.assertEqual(board["pot_bb"], 20.0)
        dcfr = board["poker_eval"]["dcfr"]
        self.assertEqual(
            dcfr["exploitability_at_iteration"]["1000"]["median_mbb_per_hand"],
            0.5,
        )
        self.assertAlmostEqual(
            dcfr["exploitability_at_iteration"]["1000"][
                "median_percent_of_pot"],
            0.0025,
        )
        # 0.005 % of a 20 bb pot is 1 mbb: dcfr reaches it at 1000 on both
        # seeds, cfr_plus misses it on one seed and is never interpolated.
        self.assertEqual(dcfr["time_to_target"]["0.005"]["status"], "reached")
        self.assertEqual(dcfr["time_to_target"]["0.005"]["median_iteration"],
                         1000.0)
        cfr_plus = board["poker_eval"]["cfr_plus"]["time_to_target"]["0.005"]
        self.assertEqual(cfr_plus["status"], "unreached")
        self.assertEqual(cfr_plus["seeds_reached"], 1)
        self.assertIsNone(cfr_plus["median_solve_seconds"])
        self.assertEqual(
            board["hydra_self_reported"]["solve_seconds"], "not_published"
        )

    def test_rejects_campaigns_it_cannot_read(self) -> None:
        targeted = copy.deepcopy(_campaign())
        targeted["campaign_mode"] = "time-to-target"
        with self.assertRaises(ValueError):
            comparison.build_comparison(targeted, REFERENCE, [0.1])
        omitted = copy.deepcopy(_campaign())
        omitted["checkpoints_omitted"] = True
        with self.assertRaises(ValueError):
            comparison.build_comparison(omitted, REFERENCE, [0.1])
        moved = copy.deepcopy(_campaign())
        moved["spots"][0]["board"] = "Ks9d4c2hTs"
        with self.assertRaises(ValueError):
            comparison.build_comparison(moved, REFERENCE, [0.1])

    def test_cli_writes_json_and_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            campaign_path = Path(directory) / "campaign.json"
            output = Path(directory) / "out.json"
            campaign_path.write_text(json.dumps(_campaign()), encoding="utf-8")
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                status = comparison.main([
                    "compare", str(campaign_path), "--output", str(output),
                    "--markdown",
                ])
            self.assertEqual(status, 0)
            written = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(written["schema"], comparison.SCHEMA)
            self.assertIn("| Ks9h6d3c2h | dcfr |", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
