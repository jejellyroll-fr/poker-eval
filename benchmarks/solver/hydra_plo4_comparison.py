#!/usr/bin/env python3
"""Summarize a board-matched PLO4 river campaign next to HydraSolver's figures.

Issue #284. HydraSolver publishes three heads-up PLO4 river spots with their
exploitability after 100, 250, 500 and 1,000 iterations, as a share of a 20 bb
pot (docs/cfr/research/hydra_plo4_river_reference.json). It does not publish
the exact ranges, the tree export, solve times, hardware or memory.

This script reads a `plo4_time_to_target.py --fixed-horizon` campaign over the
opt-in `hydra` spots and writes, per board and method:

* the median exploitability at the same iteration counts, in mbb per hand and
  as a share of the 20 bb pot;
* the time to the pot-share targets (0.1 %, 0.01 %, 0.005 % by default), read
  from the exact-BR checkpoints, so it is an upper bound at the checkpoint
  interval; a target any seed missed is reported as unreached, never
  interpolated;
* solve seconds per iteration, best-response seconds and peak RSS.

The poker-eval and Hydra numbers are kept in separate blocks and the document
records `comparable: false` with the reasons: only the board, the pot and the
stack match. Hydra's tree has half-pot/pot bets with raises to all-in and
top-% ranges; the lane A tree has one bet size and no raise, over a seeded
uniform sample of the legal hands. Equal iteration counts across different
games and algorithms are not a quality comparison.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

SCHEMA = "pe-plo4-hydra-board-comparison/v1"
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REFERENCE = ROOT / "docs/cfr/research/hydra_plo4_river_reference.json"
DEFAULT_TARGETS_PERCENT = (0.1, 0.01, 0.005)

UNMATCHED = (
    "betting tree: lane A offers one pot-sized bet and no raise; Hydra "
    "declares 24 decisions with half-pot/pot bets and raises to all-in",
    "ranges: lane A samples the legal hands uniformly per seed; Hydra uses "
    "top-10% (button) and top-5-15% (big blind) ranges it does not publish",
    "range width: the campaign's --combos versus Hydra's ~17k-21k hands",
    "normalization: Hydra's 'share of the pot' formula is not published; "
    "the conversion assumes half the NashConv per hand",
    "algorithm, averaging, hardware and threads: not published by Hydra",
)


def percent_of_pot(mbb: float, pot_bb: float) -> float:
    """mbb per hand -> percent of a pot of `pot_bb` big blinds."""
    return mbb / (pot_bb * 1000.0) * 100.0


def mbb_from_percent(percent: float, pot_bb: float) -> float:
    return percent / 100.0 * pot_bb * 1000.0


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def checkpoint_at(run: dict[str, Any], iteration: int) -> dict[str, Any] | None:
    for checkpoint in run.get("checkpoints") or []:
        if int(checkpoint.get("iteration", -1)) == iteration:
            return checkpoint
    return None


def first_reaching(run: dict[str, Any], target_mbb: float) -> dict[str, Any] | None:
    for checkpoint in run.get("checkpoints") or []:
        value = checkpoint.get("exploitability_mbb_per_game")
        if value is not None and value <= target_mbb:
            return checkpoint
    return None


def summarize_method(
    runs: list[dict[str, Any]],
    pot_bb: float,
    iterations: list[int],
    targets_percent: list[float],
) -> dict[str, Any]:
    seeds = sorted(int(run["seed"]) for run in runs)
    at_iteration: dict[str, Any] = {}
    for iteration in iterations:
        values = [
            checkpoint["exploitability_mbb_per_game"]
            for checkpoint in (checkpoint_at(run, iteration) for run in runs)
            if checkpoint is not None
        ]
        median = _median(values) if len(values) == len(runs) else None
        at_iteration[str(iteration)] = {
            "seeds_measured": len(values),
            "median_mbb_per_hand": median,
            "median_percent_of_pot": (
                percent_of_pot(median, pot_bb) if median is not None else None
            ),
            "min_mbb_per_hand": min(values) if values else None,
            "max_mbb_per_hand": max(values) if values else None,
        }
    to_target: dict[str, Any] = {}
    for percent in targets_percent:
        target_mbb = mbb_from_percent(percent, pot_bb)
        hits = [first_reaching(run, target_mbb) for run in runs]
        reached = [hit for hit in hits if hit is not None]
        all_reached = len(reached) == len(runs)
        to_target[f"{percent:g}"] = {
            "target_mbb_per_hand": target_mbb,
            "seeds_reached": len(reached),
            "seeds": len(runs),
            "status": "reached" if all_reached else "unreached",
            "median_iteration": (
                _median([float(hit["iteration"]) for hit in reached])
                if all_reached else None
            ),
            "median_solve_seconds": (
                _median([float(hit["solve_seconds"]) for hit in reached])
                if all_reached else None
            ),
            "median_elapsed_seconds": (
                _median([float(hit["elapsed_seconds"]) for hit in reached])
                if all_reached else None
            ),
        }
    solve_per_iteration = [
        float(run["timing"]["solve_seconds"]) / float(run["iterations_run"])
        for run in runs
        if run.get("timing") and run.get("iterations_run")
    ]
    rss = [
        float(run["peak_rss_bytes"]) for run in runs
        if run.get("peak_rss_bytes") is not None
    ]
    return {
        "seeds": seeds,
        "exploitability_at_iteration": at_iteration,
        "time_to_target": to_target,
        "median_solve_ms_per_iteration": (
            _median(solve_per_iteration) * 1000.0
            if solve_per_iteration else None
        ),
        "median_br_seconds_total": _median([
            float(run["timing"]["br_seconds"]) for run in runs
            if run.get("timing")
        ]),
        "median_peak_rss_mib": (
            _median(rss) / (1024.0 * 1024.0) if rss else None
        ),
        "br_mode": sorted({str(run.get("br_mode")) for run in runs}),
        "guarantee": sorted({str(run.get("guarantee")) for run in runs}),
        "range_mode": sorted({str(run.get("range_mode")) for run in runs}),
    }


def build_comparison(
    campaign: dict[str, Any],
    reference: dict[str, Any],
    targets_percent: list[float],
) -> dict[str, Any]:
    if campaign.get("campaign_mode") != "fixed-horizon":
        raise ValueError("the campaign must be a --fixed-horizon run")
    if campaign.get("checkpoints_omitted"):
        raise ValueError("the campaign omitted its checkpoints")
    big_blind = float(campaign["game"]["big_blind"])
    spots = {spot["id"]: spot for spot in campaign["spots"]}
    iterations = sorted(
        {int(key) for spot in reference["spots"]
         for key in spot["exploitability_percent_of_pot"]}
    )
    boards: list[dict[str, Any]] = []
    for ref_spot in reference["spots"]:
        spot_id = ref_spot["poker_eval_spot"]
        spot = spots.get(spot_id)
        if spot is None:
            continue
        if spot["board"] != ref_spot["board"]:
            raise ValueError(
                f"{spot_id}: campaign board {spot['board']} differs from "
                f"reference board {ref_spot['board']}"
            )
        pot_bb = float(spot["pot"]) / big_blind
        if pot_bb != float(reference["game"]["pot_bb"]):
            raise ValueError(f"{spot_id}: pot {pot_bb} bb differs from reference")
        runs = [run for run in campaign["runs"] if run["spot"] == spot_id]
        methods: dict[str, Any] = {}
        for method in sorted({run["method"] for run in runs}):
            methods[method] = summarize_method(
                [run for run in runs if run["method"] == method],
                pot_bb, iterations, targets_percent,
            )
        boards.append({
            "hydra_spot": ref_spot["id"],
            "poker_eval_spot": spot_id,
            "board": spot["board"],
            "pot_bb": pot_bb,
            "stack_bb": float(spot["stack"]) / big_blind,
            "bet_size_bb": float(spot["bet_size"]) / big_blind,
            "poker_eval": methods,
            "hydra_self_reported": {
                "hands": ref_spot["hands"],
                "exploitability_percent_of_pot":
                    ref_spot["exploitability_percent_of_pot"],
                "exploitability_mbb_per_hand_assumed":
                    ref_spot["exploitability_mbb_per_hand_assumed"],
                "solve_seconds": "not_published",
                "peak_memory": "not_published",
            },
        })
    if not boards:
        raise ValueError("the campaign holds none of the reference spots")
    return {
        "schema": SCHEMA,
        "issue": 284,
        "comparable": False,
        "comparability": "board_pot_stack_matched_only",
        "unmatched": list(UNMATCHED),
        "reference_source": reference["source"],
        "campaign": {
            "schema": campaign.get("schema"),
            "combos": campaign["game"].get("combos"),
            "iterations": campaign["game"].get("iterations_cap"),
            "exploitability_interval": campaign["game"].get(
                "exploitability_interval"),
            "seeds": campaign["game"].get("seeds"),
            "environment": campaign.get("environment"),
        },
        "targets_percent_of_pot": list(targets_percent),
        "time_to_target_note": (
            "read from exact-BR checkpoints: an upper bound at the checkpoint "
            "interval; solve seconds exclude best-response time"
        ),
        "boards": boards,
    }


def _fmt(value: float | None, digits: int = 3) -> str:
    return "—" if value is None else f"{value:.{digits}g}"


def render_markdown(document: dict[str, Any]) -> str:
    lines = [
        "| Board | Method | " + " | ".join(
            f"{key} it (% pot)" for key in
            document["boards"][0]["poker_eval"][
                next(iter(document["boards"][0]["poker_eval"]))
            ]["exploitability_at_iteration"]
        ) + " | " + " | ".join(
            f"t→{percent:g}% (s)" for percent in
            document["targets_percent_of_pot"]
        ) + " | ms/it | RSS MiB |",
    ]
    width = lines[0].count("|") - 1
    lines.append("|" + "---|" * width)
    for board in document["boards"]:
        for method, summary in board["poker_eval"].items():
            cells = [board["board"], method]
            cells += [
                _fmt(entry["median_percent_of_pot"])
                for entry in summary["exploitability_at_iteration"].values()
            ]
            cells += [
                (_fmt(entry["median_solve_seconds"])
                 if entry["status"] == "reached"
                 else f"unreached ({entry['seeds_reached']}/{entry['seeds']})")
                for entry in summary["time_to_target"].values()
            ]
            cells += [
                _fmt(summary["median_solve_ms_per_iteration"]),
                _fmt(summary["median_peak_rss_mib"]),
            ]
            lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def parse_targets(text: str) -> list[float]:
    values = [float(part) for part in text.split(",") if part.strip()]
    if not values or any(value <= 0 for value in values):
        raise argparse.ArgumentTypeError("targets must be positive percents")
    return values


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", help="fixed-horizon campaign JSON")
    parser.add_argument(
        "--reference", default=str(DEFAULT_REFERENCE),
        help="Hydra reference JSON",
    )
    parser.add_argument(
        "--targets", type=parse_targets,
        default=list(DEFAULT_TARGETS_PERCENT),
        help="comma-separated targets in percent of the pot",
    )
    parser.add_argument("--output", help="comparison JSON destination")
    parser.add_argument(
        "--markdown", action="store_true",
        help="print a markdown table of the poker-eval measurements",
    )
    options = parser.parse_args(argv[1:])
    campaign = json.loads(Path(options.campaign).read_text(encoding="utf-8"))
    reference = json.loads(Path(options.reference).read_text(encoding="utf-8"))
    try:
        document = build_comparison(campaign, reference, options.targets)
    except (KeyError, ValueError) as error:
        print(f"cannot compare: {error}", file=sys.stderr)
        return 1
    text = json.dumps(document, indent=2, sort_keys=True) + "\n"
    if options.output:
        Path(options.output).write_text(text, encoding="utf-8")
    elif not options.markdown:
        sys.stdout.write(text)
    if options.markdown:
        sys.stdout.write(render_markdown(document))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
