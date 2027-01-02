#!/usr/bin/env python3
"""Time-to-target exploitability probe for the PLO4 heads-up river spots.

Issue #284: iterations per second is not a quality metric. This probe holds the
game, the ranges, the betting tree and the best-response evaluator constant and
measures the wall-clock time each method needs to reach a fixed exploitability
target, or its final exploitability at a fixed horizon.

Runs use the lane A driver `pe-plo4-lane-a`: the v3 vector solver updates the
regrets, and every convergence measurement is the exact best response of the
vector lane (`br_mode=exact`, `guarantee=nash`). Each reported best response is
exact on the declared range. When `--combos` samples the range, paired seed
intervals measure between-range variation rather than best-response sampling
error.

Two axes are compared, on every selected spot:

* **algorithm** — `cfr`, `cfr+`, `cfr+-chance` and `dcfr` (the v3 presets the
  lane accepts);
* **DCFR schedule** — fixed exponents (the control) and the training-free
  HS-DCFR(15)/HS-DCFR(30) schedules of Zhang et al. (AAAI 2026).
* **storage precision** — selected with `--precision`; adaptive runs also
  record the configured `--precision-error-budget`.

A preset the lane rejects for a spot is recorded as unavailable for that spot,
with the driver's own error, instead of aborting the campaign. The chance
sampling traversal needs a game with direct chance sampling, which a river spot
does not have, so `cfr+-chance` is expected to be unavailable there.

What it records, per (spot, method, target, seed), or per (spot, method, seed)
in fixed-horizon mode:

* wall-clock seconds for the whole process, separately from the solve quality
  fields the report carries (`measurement_iteration`, `br_mode`, `guarantee`);
* the solver checkpoint history with its timing decomposition, and the
  checkpoint bracket around the target;
* the exploitability in mbb/game and whether the target was reached;
* the solver-managed memory (`storage_bytes` and `infosets`), the peak RSS
  of the process where the platform exposes it, the resolved precision and the
  range mode (`sampled` or `enumerated`);
* for DCFR, the exponents the schedule resolved at every checkpoint, so the
  parameter trajectory is recorded rather than only the schedule name;
* the stopping reason, derived from the solver's own progress booleans;
* the seed, so repeated runs are reproducible.

Targets that no seed reached are marked, never interpolated. A campaign whose
seeds changed nothing while the range was sampled is flagged
(`diagnostics.seeds_are_inert`): repeated seeds are then a repetition check, not
a distribution. An enumerated range is seed-independent by construction and is
never flagged. A campaign whose every method measured the same thing is flagged
as `diagnostics.methods_are_inert`, because that means the algorithm axis is
not applied; methods that are identical by construction are listed separately in
`diagnostics.identical_method_groups`.

A run whose wall clock exceeds the time the solver reports for itself by more
than `STALL_SECONDS` is listed in `diagnostics.stalled_runs` and fails the
campaign: the wall clock then measured the machine, not the method.

With --fixed-horizon, the same seeded runs stop at --iterations even when a
target would have stopped them earlier. The report then summarizes final
exploitability and the separate solve/BR timing per method, which makes a
common-iteration comparison possible without target-detection latency.
Paired and equal-time comparisons require matching declared game identities,
range hashes and chance contracts. Missing or conflicting evidence excludes
the seed from the comparison.

With --omit-checkpoints the per-run checkpoint histories are left out of the
written document; the summary and every per-run metric stay. The summary and the
diagnostics are still computed from the full history, so a checked-in baseline
can be review-sized without losing the evidence it is quoted for.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SCHEMA = "pe-plo4-time-to-target/v14"
GAME = "plo4"
BIG_BLIND = 2.0
FIRST_TO_ACT = 1
COMBOS = 512
DEFAULT_SEEDS = (11, 23, 37)
DEFAULT_TARGETS = (1000.0, 500.0, 250.0)
POT_TARGETS_PCT = (0.1, 0.05, 0.01)
DEFAULT_ITERATIONS = 300
DEFAULT_INTERVAL = 10
PREFLIGHT_ITERATIONS = 2
RIVER_BASELINE = (
    Path(__file__).resolve().parents[2]
    / "benchmarks/baseline/pe_plo4_time_to_target_spots.json"
)

# Wall-clock seconds a run may spend outside what the solver reports for itself
# before it is treated as a stall. The published campaigns stayed below 0.02 s;
# a discarded pass of the target campaign carried a 2-second stall on a 2.4 s
# run, which is the artefact this rejects.
STALL_SECONDS = 0.5

# The checkpoint fields a target bracket keeps: the timing split, the resolved
# exponents and the measurement itself.
BRACKET_KEYS = (
    "iteration",
    "elapsed_seconds",
    "solve_seconds",
    "br_seconds",
    "alpha",
    "beta",
    "gamma",
    "exploitability_mbb_per_game",
)

# Fixed heads-up river and turn spots. Each one declares the whole game:
# board, pot, stacks, the single bet size and how it was chosen.
SPOTS: tuple[dict[str, Any], ...] = (
    {
        "id": "k9_certified",
        "street": "river",
        "board": "Ks9d4c2hTs",
        "pot": 63.0,
        "stack": 68.5,
        "bet_size": 63.0,
        "note": "the spot certified by the #283 river oracle and BR work",
    },
    {
        "id": "a7_dry",
        "street": "river",
        "board": "As7c5d3h2s",
        "pot": 60.0,
        "stack": 75.0,
        "bet_size": 45.0,
        "note": "rainbow, no straight or flush possible",
    },
    {
        "id": "qj_wet",
        "street": "river",
        "board": "QhJhTh9c8d",
        "pot": 72.0,
        "stack": 90.0,
        "bet_size": 72.0,
        "note": "four to a straight, three hearts on board",
    },
    {
        "id": "77_paired",
        "street": "river",
        "board": "7d7h2c2sKd",
        "pot": 55.0,
        "stack": 60.0,
        "bet_size": 55.0,
        "note": "double-paired board, few nut combinations",
    },
    {
        "id": "t9_coordinated",
        "street": "river",
        "board": "Ts9s8d7d6h",
        "pot": 80.0,
        "stack": 100.0,
        "bet_size": 60.0,
        "note": "five-card straight on board and two flush suits",
    },
    {
        "id": "k9_certified_turn",
        "street": "turn",
        "board": "Ks9d4c2h",
        "pot": 63.0,
        "stack": 68.5,
        "bet_size": 63.0,
        "river_baseline_id": "k9_certified",
        "note": "four-card prefix of the certified K9 river spot",
    },
    {
        "id": "a7_dry_turn",
        "street": "turn",
        "board": "As7c5d3h",
        "pot": 60.0,
        "stack": 75.0,
        "bet_size": 45.0,
        "river_baseline_id": "a7_dry",
        "note": "rainbow turn prefix with a dry river baseline",
    },
    {
        "id": "qj_wet_turn",
        "street": "turn",
        "board": "QhJhTh9c",
        "pot": 72.0,
        "stack": 90.0,
        "bet_size": 72.0,
        "river_baseline_id": "qj_wet",
        "note": "straight and heart draws with all river cards still live",
    },
    {
        "id": "77_paired_turn",
        "street": "turn",
        "board": "7d7h2c2s",
        "pot": 55.0,
        "stack": 60.0,
        "bet_size": 55.0,
        "river_baseline_id": "77_paired",
        "note": "double-paired turn prefix for the paired river baseline",
    },
    {
        "id": "t9_coordinated_turn",
        "street": "turn",
        "board": "Ts9s8d7d",
        "pot": 80.0,
        "stack": 100.0,
        "bet_size": 60.0,
        "river_baseline_id": "t9_coordinated",
        "note": "connected turn with two flush suits and a river runout",
    },
    # Board-matched proxies of HydraSolver's three published heads-up PLO4
    # river spots: 20 bb pot (40 chips at BIG_BLIND 2), 80 bb behind, one
    # pot-sized bet. Only the board, pot and stack match; Hydra's tree has
    # half-pot/pot bets with raises to all-in and top-% ranges that this lane
    # cannot express. They are opt-in (`--spot hydra`), outside `all`, so the
    # checked-in campaigns keep their spot set. See
    # docs/cfr/research/hydra_plo4_river_comparison.md.
    {
        "id": "hydra_a_k9632",
        "street": "river",
        "board": "Ks9h6d3c2h",
        "pot": 40.0,
        "stack": 160.0,
        "bet_size": 40.0,
        "group": "hydra",
        "reference": "hydrasolver.com/proofs/pot-limit-omaha spot A",
        "note": "Hydra spot A board; tree and ranges not matched",
    },
    {
        "id": "hydra_b_qj843",
        "street": "river",
        "board": "QhJh8h4s3d",
        "pot": 40.0,
        "stack": 160.0,
        "bet_size": 40.0,
        "group": "hydra",
        "reference": "hydrasolver.com/proofs/pot-limit-omaha spot B",
        "note": "Hydra spot B board; tree and ranges not matched",
    },
    {
        "id": "hydra_c_t9872",
        "street": "river",
        "board": "Ts9s8d7c2h",
        "pot": 40.0,
        "stack": 160.0,
        "bet_size": 40.0,
        "group": "hydra",
        "reference": "hydrasolver.com/proofs/pot-limit-omaha spot C",
        "note": "Hydra spot C board; tree and ranges not matched",
    },
)

# Named spot groups `--spot` accepts besides `all`. Spots that carry a group are
# selected only through it or by id, never by `all`.
SPOT_GROUPS = ("hydra",)

# The compared methods. `schedule` is the DCFR schedule flag and only applies to
# the DCFR presets; the other presets ignore it. Keep every vector-lane update
# rule used by #339–#341 here so poker-range convergence does not lag behind the
# production preset registry.
METHODS: tuple[dict[str, Any], ...] = (
    {"method": "cfr", "algorithm": "cfr", "schedule": None, "role": "reference"},
    {"method": "cfr_vector", "algorithm": "cfr-vector", "schedule": None, "role": "reference"},
    {"method": "cfr_plus", "algorithm": "cfr+", "schedule": None, "role": "reference"},
    {
        "method": "cfr_plus_chance",
        "algorithm": "cfr+-chance",
        "schedule": None,
        "role": "reference",
    },
    {"method": "dcfr", "algorithm": "dcfr", "schedule": "fixed", "role": "control"},
    {
        "method": "dcfr_hs15",
        "algorithm": "dcfr",
        "schedule": "hs15",
        "role": "scheduled",
    },
    {
        "method": "dcfr_hs30",
        "algorithm": "dcfr",
        "schedule": "hs30",
        "role": "scheduled",
    },
    {"method": "ecfr", "algorithm": "ecfr", "schedule": None, "role": "legacy"},
    {"method": "lcfr", "algorithm": "lcfr", "schedule": None, "role": "legacy"},
    {
        "method": "pcfr_plus",
        "algorithm": "pcfr+",
        "schedule": None,
        "role": "predictive",
    },
    {
        "method": "hs_pcfr_plus_15",
        "algorithm": "hs-pcfr+-15",
        "schedule": None,
        "role": "scheduled_predictive",
    },
    {
        "method": "hs_pcfr_plus_30",
        "algorithm": "hs-pcfr+-30",
        "schedule": None,
        "role": "scheduled_predictive",
    },
    {
        "method": "pdcfr_plus",
        "algorithm": "pdcfr+",
        "schedule": None,
        "role": "predictive_discounted",
    },
    {
        "method": "wop_cfr",
        "algorithm": "wop-cfr",
        "schedule": None,
        "role": "experimental",
        # WOP average-policy accumulation begins after the same 500-iteration
        # warm-up as VAD; shorter runs cannot be certified by exact BR.
        "preflight_iterations": 501,
        "minimum_iterations": 501,
    },
    {
        "method": "vad_cfr",
        "algorithm": "vad-cfr",
        "schedule": None,
        "role": "experimental",
        # The average policy is invalid until after the default 500-iteration
        # warm-up, so a two-iteration capability probe reports a false failure.
        "preflight_iterations": 501,
        "minimum_iterations": 501,
    },
    *(
        {
            "method": f"{algorithm}_{ablation.replace('-', '_')}",
            "algorithm": algorithm.replace("_", "-"),
            "schedule": None,
            "role": "ablation",
            "ablation": ablation,
            "preflight_iterations": 2 if ablation == "no-warmup" else 501,
            "minimum_iterations": 1 if ablation == "no-warmup" else 501,
        }
        for algorithm in ("wop_cfr", "vad_cfr")
        for ablation in ("no-warmup", "no-prediction", "no-discount")
    ),
)

METHOD_LABELS = tuple(entry["method"] for entry in METHODS)
METHODS_BY_LABEL = {entry["method"]: entry for entry in METHODS}

# Methods the lane cannot run under matched game semantics. They are recorded
# as unsupported so a reader cannot mistake the compared lanes for a survey.
UNSUPPORTED_METHODS = (
    {
        "method": "external_mccfr",
        "reason": (
            "Lane A is a deterministic full-vector traversal; external "
            "sampling has a separate estimator and is validated in its own "
            "sampling lane."
        ),
    },
    {
        "method": "outcome_mccfr",
        "reason": (
            "Lane A is a deterministic full-vector traversal; outcome "
            "sampling has a separate estimator and is validated in its own "
            "sampling lane."
        ),
    },
    {
        "method": "external_dcfr",
        "reason": (
            "Lane A is a deterministic full-vector traversal; external "
            "sampling has a separate estimator and is validated in its own "
            "sampling lane."
        ),
    },
    {
        "method": "external_ecfr",
        "reason": (
            "Lane A is a deterministic full-vector traversal; external "
            "sampling has a separate estimator and is validated in its own "
            "sampling lane."
        ),
    },
    {
        "method": "custom",
        "reason": (
            "A caller-configured algorithm tuple is not a named preset and "
            "must be benchmarked with its complete explicit configuration."
        ),
    },
    {
        "method": "ddcfr",
        "reason": (
            "DDCFR's learned schedule is evaluated by the isolated research "
            "harness, not by the production vector solver; no learned-policy "
            "adapter is silently substituted here."
        ),
    },
    {
        "method": "dpcfr_plus",
        "reason": (
            "Dynamic PCFR+ requires a learned schedule provider and is not "
            "the implemented fixed-schedule HS-PCFR+ or PDCFR+."
        ),
    },
    {
        "method": "deep_predictive_cfr",
        "reason": (
            "Neural predictive CFR is not implemented in this lane. Its "
            "reported match reward is not a PLO exploitability certificate, "
            "and its sampling, replay-buffer and training costs are not "
            "comparable with a tabular CFR solve."
        ),
    },
    {
        "method": "monker_import",
        "reason": (
            "Imported commercial-solver strategies are excluded: class "
            "mapping, range/board/tree equivalence and quantized action "
            "probabilities have not been validated, so they are not a "
            "reproduced benchmark."
        ),
    },
)


def spot_ids() -> tuple[str, ...]:
    """The spots `all` selects: every spot outside an opt-in group."""
    return tuple(spot["id"] for spot in SPOTS if "group" not in spot)


def known_spot_ids() -> tuple[str, ...]:
    """Every spot id `--spot` accepts, opt-in groups included."""
    return tuple(spot["id"] for spot in SPOTS)


def group_spot_ids(group: str) -> tuple[str, ...]:
    return tuple(spot["id"] for spot in SPOTS if spot.get("group") == group)


def spot_by_id(identifier: str) -> dict[str, Any]:
    for spot in SPOTS:
        if spot["id"] == identifier:
            return spot
    raise KeyError(identifier)


def parse_spots(text: str) -> list[str]:
    """Parse a comma-separated spot selection; unknown ids are rejected.

    `all` selects the default spots; a group name (`hydra`) expands to the
    spots of that opt-in group.
    """
    if text == "all":
        return list(spot_ids())
    identifiers: list[str] = []
    for part in (part.strip() for part in text.split(",")):
        if not part:
            continue
        if part in SPOT_GROUPS:
            identifiers.extend(group_spot_ids(part))
        elif part in known_spot_ids():
            identifiers.append(part)
        else:
            raise argparse.ArgumentTypeError(
                f"unknown spot {part!r}; known: "
                f"{', '.join(known_spot_ids())}; groups: "
                f"{', '.join(SPOT_GROUPS)}"
            )
    if not identifiers:
        raise argparse.ArgumentTypeError("at least one spot id is required")
    return identifiers


def parse_methods(text: str) -> list[str]:
    """Parse a comma-separated method selection, preserving caller order."""
    if text == "all":
        return list(METHOD_LABELS)
    labels = [part.strip() for part in text.split(",") if part.strip()]
    if not labels:
        raise argparse.ArgumentTypeError("at least one method is required")
    unknown = [label for label in labels if label not in METHODS_BY_LABEL]
    if unknown:
        raise argparse.ArgumentTypeError(
            f"unknown method(s) {', '.join(unknown)}; "
            f"known: {', '.join(METHOD_LABELS)}"
        )
    if len(set(labels)) != len(labels):
        raise argparse.ArgumentTypeError("method selection contains duplicates")
    return labels


def build_command(
    solver: Path,
    spot: dict[str, Any],
    method: dict[str, Any],
    seed: int,
    target_mbb: float | None,
    iterations: int,
    interval: int,
    combos: int,
    output: Path,
    precision: str = "f64",
    precision_error_budget: float = 1e-6,
) -> list[str]:
    command = [
        str(solver),
        "--board", spot["board"],
        "--pot", f"{spot['pot']:.17g}",
        "--stack", f"{spot['stack']:.17g}",
        "--bet-size", f"{spot['bet_size']:.17g}",
        "--big-blind", f"{BIG_BLIND:.17g}",
        "--combos", str(combos),
        "--first-to-act", str(FIRST_TO_ACT),
        "--iterations", str(iterations),
        "--exploitability-interval", str(interval),
    ]
    if target_mbb is not None:
        command += ["--target-mbb", f"{target_mbb:.17g}"]
    command += ["--algorithm", method["algorithm"]]
    if method.get("ablation") is not None:
        command += ["--ablation", method["ablation"]]
    if method["schedule"] is not None:
        command += ["--dcfr-schedule", method["schedule"]]
    if precision != "f64":
        command += ["--precision", precision]
    if precision_error_budget != 1e-6:
        command += ["--precision-error-budget", f"{precision_error_budget:.17g}"]
    command += ["--seed", str(seed), "--output", str(output)]
    return command


def stopping_reason(progress: dict[str, Any], target_mbb: float | None) -> str:
    """Classify how the run ended from the solver's own progress booleans."""
    if target_mbb is not None and progress.get("target_reached"):
        return "target_reached"
    if progress.get("complete"):
        return "iteration_budget"
    return "incomplete"


def validate_quality(report: dict[str, Any], target_mbb: float | None) -> None:
    """Reject measurements that cannot support the advertised exact BR target."""
    metrics = report.get("metrics", {})
    if metrics.get("br_mode") != "exact" or metrics.get("guarantee") != "nash":
        raise RuntimeError("exact NashConv best-response measurement required")

    def finite(value: Any) -> bool:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))

    value = metrics.get("exploitability_mbb_per_game")
    nash = metrics.get("nash_conv")
    blind = report.get("big_blind")
    gaps = metrics.get("br_gap")
    if (not finite(value) or value < 0 or not finite(nash) or nash < 0 or
            not finite(blind) or blind <= 0 or not isinstance(gaps, list) or
            len(gaps) != 2 or any(not finite(g) or g < -1e-9 for g in gaps)):
        raise RuntimeError("invalid exact best-response values")
    if (not math.isclose(sum(gaps), nash, rel_tol=1e-9, abs_tol=1e-8) or
            not math.isclose(value, nash * 500.0 / blind, rel_tol=1e-9, abs_tol=1e-8)):
        raise RuntimeError("inconsistent NashConv or exploitability normalization")
    checkpoints = report.get("checkpoints")
    if not isinstance(checkpoints, list) or not checkpoints:
        raise RuntimeError("exact measurement has no checkpoints")
    previous = 0
    for checkpoint in checkpoints:
        iteration = checkpoint.get("iteration")
        quality = checkpoint.get("exploitability_mbb_per_game")
        if (type(iteration) is not int or iteration <= previous or
                not finite(quality) or quality < 0):
            raise RuntimeError("invalid quality checkpoint")
        previous = iteration
    last = checkpoints[-1]
    if (metrics.get("measurement_iteration") != last["iteration"] or
            not math.isclose(value, last["exploitability_mbb_per_game"],
                             rel_tol=1e-9, abs_tol=1e-8)):
        raise RuntimeError("quality measurement differs from last checkpoint")
    progress = report.get("progress", {})
    reached = progress.get("target_reached")
    if not isinstance(reached, bool) or reached != (
            target_mbb is not None and value <= target_mbb):
        raise RuntimeError("target status differs from measured quality")


def validate_game(report: dict[str, Any], spot: dict[str, Any], seed: int,
                  target_mbb: float | None) -> None:
    """Bind the measurement to the requested game and range sample."""
    expected = {"game": GAME, "board": spot["board"], "pot": spot["pot"],
                "stack": spot["stack"], "bet_size": spot["bet_size"],
                "big_blind": BIG_BLIND, "first_to_act": FIRST_TO_ACT,
                "seed": seed, "target_mbb": target_mbb if target_mbb is not None else 0}
    for key, value in expected.items():
        if report.get(key) != value:
            raise RuntimeError(f"solver report {key} differs from requested game")
    hashes = report.get("range_hashes")
    if (not isinstance(hashes, list) or len(hashes) != 2 or
            any(not isinstance(h, str) or not h.startswith("sha256:") or
                len(h) != 71 or any(c not in "0123456789abcdef" for c in h[7:])
                for h in hashes) or
            type(report.get("combos")) is not int or report["combos"] <= 0):
        raise RuntimeError("solver report lacks valid range identity")


def _stats(values: list[Any]) -> dict[str, float | None]:
    """Median/min/max over the present values; all None when nothing is known."""
    present = [float(value) for value in values if value is not None]
    if not present:
        return {"median": None, "min": None, "max": None}
    return {
        "median": statistics.median(present),
        "min": min(present),
        "max": max(present),
    }


def target_bracket(
    checkpoints: list[dict[str, Any]], target_mbb: float
) -> dict[str, Any]:
    """Bracket one target with the last checkpoint above and first below it.

    The measurement interval means the exact crossing time is unknown; these
    two checkpoints are the honest bounds, not an interpolated time. The solve
    and certification (best-response) components are kept, so the crossing
    time can be read with its certification overhead separated out.
    """
    last_above: dict[str, Any] | None = None
    for checkpoint in checkpoints:
        entry = {key: checkpoint.get(key) for key in BRACKET_KEYS}
        if float(entry["exploitability_mbb_per_game"]) <= target_mbb:
            return {
                "target_mbb": target_mbb,
                "last_above": last_above,
                "first_below": entry,
                "bracketed": True,
            }
        last_above = entry
    return {
        "target_mbb": target_mbb,
        "last_above": last_above,
        "first_below": None,
        "bracketed": False,
    }


def pot_target_analysis(runs: list[dict[str, Any]], spots: list[str]) -> dict[str, Any]:
    """Derive predeclared pot-normalized target brackets from fixed-horizon runs."""
    result: dict[str, Any] = {}
    for spot_id in spots:
        spot = spot_by_id(spot_id)
        spot_runs = [run for run in runs if run.get("spot") == spot_id]
        methods = sorted({run["method"] for run in spot_runs})
        result[spot_id] = {}
        for method in methods:
            method_runs = sorted((r for r in spot_runs if r["method"] == method),
                                 key=lambda r: r["seed"])
            targets = {}
            for pct in POT_TARGETS_PCT:
                target = pct / 100.0 * spot["pot"] / BIG_BLIND * 1000.0
                records = []
                for run in method_runs:
                    verified = run.get("br_mode") == "exact" and run.get("guarantee") == "nash"
                    checkpoints = run.get("checkpoints") or []
                    if not verified or not checkpoints:
                        records.append({"seed": run["seed"], "status": "unverified"})
                        continue
                    bracket = target_bracket(checkpoints, target)
                    first = bracket["first_below"]
                    # Checkpoint BR durations are individual measurements, while
                    # solve and elapsed times are cumulative.
                    br_total = None
                    if first:
                        through_target = []
                        for checkpoint in checkpoints:
                            through_target.append(checkpoint.get("br_seconds"))
                            if checkpoint["iteration"] == first["iteration"]:
                                break
                        if all(isinstance(t, (int, float)) and not isinstance(t, bool)
                               and math.isfinite(t) and t >= 0 for t in through_target):
                            br_total = math.fsum(through_target)
                    records.append({
                        "seed": run["seed"],
                        "status": "reached" if first else "censored",
                        "bracket": bracket,
                        "checkpoint_elapsed_seconds": first["elapsed_seconds"] if first else None,
                        "solve_seconds": first["solve_seconds"] if first else None,
                        "br_seconds": br_total,
                        "last_observed": bracket["last_above"],
                        "process_total_seconds": run.get("seconds"),
                        "peak_rss_bytes": run.get("peak_rss_bytes"),
                        "storage_bytes": run.get("storage_bytes"),
                        "range_hashes": run.get("range_hashes"),
                    })
                reached = [r for r in records if r["status"] == "reached"]
                targets[f"{pct:g}"] = {
                    "target_mbb_per_game": target,
                    "runs": records,
                    "reached": len(reached),
                    "all_reached": bool(records) and len(reached) == len(records),
                    "reached_checkpoint_seconds": _stats(
                        [r["checkpoint_elapsed_seconds"] for r in reached]),
                    "reached_solve_seconds": _stats([r["solve_seconds"] for r in reached]),
                    "reached_br_seconds": _stats([r["br_seconds"] for r in reached]),
                }
            result[spot_id][method] = targets
    return {
        "definition": "half NashConv in chips divided by initial pot; percent",
        "timing": "first measured checkpoint, solver elapsed including BR; no interpolation",
        "censoring": "unreached runs are censored at their last measured checkpoint",
        "summary_note": "timing summaries include reached runs only; inspect coverage",
        "spots": result,
    }


def preflight(
    solver: Path, spot: dict[str, Any], method: dict[str, Any], workdir: Path,
    precision: str = "f64", precision_error_budget: float = 1e-6,
) -> str | None:
    """Return the driver's error when a method cannot run this spot at all.

    A method is a preset, and a preset can require a capability the game
    adapter does not expose. The check runs the driver for a few iterations (or
    through a preset's required warm-up) so an unsupported spot/method pair is
    recorded before the campaign starts.
    """
    if spot.get("street") == "turn" and method["method"] == "cfr_plus_chance":
        return (
            "the PLO4 certification adapter enumerates the 48-card turn runout "
            "inside its exact terminal payoff and exposes no explicit chance "
            "node to vector traversal; cfr+-chance requires "
            "PE_CAP_DIRECT_CHANCE_SAMPLING"
        )
    output = workdir / f"preflight-{spot['id']}-{method['method']}.json"
    iterations = max(
        PREFLIGHT_ITERATIONS,
        int(method.get("preflight_iterations", PREFLIGHT_ITERATIONS)),
    )
    command = build_command(
        solver, spot, method, seed=1, target_mbb=None,
        iterations=iterations, interval=iterations,
        combos=32, output=output,
        precision=precision,
        precision_error_budget=precision_error_budget,
    )
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    if completed.returncode == 0:
        return None
    return (
        f"pe-plo4-lane-a exited with {completed.returncode}: "
        f"{completed.stderr.strip() or 'no diagnostic'}"
    )


def run_once(
    solver: Path,
    spot: dict[str, Any],
    method: dict[str, Any],
    seed: int,
    target_mbb: float | None,
    iterations: int,
    interval: int,
    combos: int,
    workdir: Path,
    precision: str = "f64",
    precision_error_budget: float = 1e-6,
) -> dict[str, Any]:
    label = "fixed" if target_mbb is None else f"{int(target_mbb)}"
    label += f"-{precision}"
    output = workdir / (
        f"report-{spot['id']}-{method['method']}-{label}-{seed}.json"
    )
    command = build_command(
        solver, spot, method, seed, target_mbb, iterations, interval, combos,
        output, precision, precision_error_budget,
    )
    started = time.perf_counter()
    completed = subprocess.run(
        command, capture_output=True, text=True, check=False
    )
    elapsed = time.perf_counter() - started
    if completed.returncode != 0:
        raise RuntimeError(
            f"pe-plo4-lane-a exited with {completed.returncode} for "
            f"{spot['id']}/{method['method']} target {target_mbb}: "
            f"{completed.stderr.strip()}"
        )
    with open(output, encoding="utf-8") as report_file:
        report = json.load(report_file)
    validate_game(report, spot, seed, target_mbb)
    validate_quality(report, target_mbb)
    reported_precision = report.get("precision")
    if reported_precision is None and precision == "adaptive":
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} report omitted the requested "
            "adaptive precision"
        )
    if reported_precision is not None and reported_precision != precision:
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} report used precision "
            f"{reported_precision!r}, requested {precision!r}"
        )
    reported_budget = report.get("precision_error_budget")
    if precision == "adaptive" and (
        not isinstance(reported_budget, (int, float)) or
        abs(float(reported_budget) - precision_error_budget) >
        max(1e-15, abs(precision_error_budget) * 1e-12)
    ):
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} report did not retain the "
            "requested adaptive precision error budget"
        )

    metrics = report.get("metrics", {})
    exploitability = metrics.get("exploitability_mbb_per_game")
    if exploitability is None:
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} run reported no exploitability"
        )
    terminal_batches = metrics.get("terminal_value_batches")
    terminal_slots = metrics.get("terminal_value_slots")
    terminal_showdowns = metrics.get("terminal_showdown_batches")
    if (not isinstance(terminal_batches, int) or terminal_batches <= 0 or
            not isinstance(terminal_slots, int) or terminal_slots <= 0):
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} run reported no terminal "
            "value counts"
        )
    if (not isinstance(terminal_showdowns, int) or terminal_showdowns < 0 or
            terminal_showdowns > terminal_batches * 2):
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} run reported invalid "
            "showdown batch counts"
        )
    update_passes = metrics.get("full_vector_update_passes")
    if (metrics.get("full_vector_update_passes_available") is not True or
            not isinstance(update_passes, int) or update_passes <= 0):
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} run omitted its full-vector "
            "update pass count"
        )
    reported_infosets = metrics.get("infosets")
    storage_bytes = metrics.get("storage_bytes")
    bytes_per_infoset = metrics.get("bytes_per_infoset")
    if (not isinstance(reported_infosets, int) or reported_infosets <= 0 or
            not isinstance(storage_bytes, int) or storage_bytes <= 0 or
            not isinstance(bytes_per_infoset, (int, float)) or
            bytes_per_infoset <= 0):
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} run omitted storage bytes "
            "per infoset"
        )
    if abs(float(bytes_per_infoset) - storage_bytes / reported_infosets) > 1e-9:
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} run reported inconsistent "
            "storage bytes per infoset"
        )
    turn_spot = spot.get("street") == "turn"
    chance = report.get("chance")
    if turn_spot:
        expected_outcomes = 48
        expected_legal = 40
        try:
            weight = float(chance["weight_per_candidate"])
        except (TypeError, KeyError, ValueError):
            weight = -1.0
        if (
            not isinstance(chance, dict)
            or chance.get("mode") != "enumerated"
            or chance.get("candidate_outcomes") != expected_outcomes
            or chance.get("legal_outcomes_per_combo_pair") != expected_legal
            or abs(weight - 1.0 / expected_outcomes) > 1e-12
        ):
            raise RuntimeError(
                f"the {spot['id']}/{method['method']} run reported invalid "
                "turn chance weights or runout counts"
            )
    else:
        chance = chance or {
            "mode": "not_applicable",
            "candidate_outcomes": 0,
            "weight_per_candidate": 0.0,
            "legal_outcomes_per_combo_pair": 0,
            "weighting": "no runout on a river board",
        }
    progress = report.get("progress", {})
    checkpoints = report.get("checkpoints", [])
    previous_batches = previous_slots = previous_showdowns = 0
    combo_count = report.get("combos")
    for checkpoint in checkpoints:
        batches = checkpoint.get("terminal_value_batches")
        slots = checkpoint.get("terminal_value_slots")
        showdowns = checkpoint.get("terminal_showdown_batches")
        if (not isinstance(batches, int) or batches < previous_batches or
                not isinstance(slots, int) or slots < previous_slots or
                not isinstance(showdowns, int) or
                showdowns < previous_showdowns or showdowns > batches * 2 or
                not isinstance(combo_count, int) or
                slots != batches * 2 * combo_count):
            raise RuntimeError(
                f"the {spot['id']}/{method['method']} run reported invalid "
                "checkpoint terminal value counts"
            )
        previous_batches, previous_slots, previous_showdowns = (
            batches, slots, showdowns
        )
    if (previous_batches != terminal_batches or
            previous_slots != terminal_slots or
            previous_showdowns != terminal_showdowns):
        raise RuntimeError(
            f"the {spot['id']}/{method['method']} run reported terminal "
            "counts that do not match its last checkpoint"
        )
    dcfr = method["algorithm"] == "dcfr"
    return {
        "spot": spot["id"],
        "method": method["method"],
        "algorithm": report.get("algorithm") or method["algorithm"],
        "schedule": report.get("dcfr_schedule") if dcfr else None,
        "role": method["role"],
        "seed": seed,
        "target_mbb": target_mbb,
        "horizon": report.get("dcfr_horizon") if dcfr else None,
        "dcfr_params": report.get("dcfr_params") if dcfr else None,
        "precision": report.get("precision"),
        "precision_error_budget": report.get("precision_error_budget"),
        "range_mode": report.get("range_mode"),
        "range_hashes": report.get("range_hashes"),
        "solver_kernel": report.get("solver_kernel"),
        "solver_precision": report.get("solver_precision"),
        "cpu_threads": report.get("cpu_threads"),
        "game_identity": {
            key: report.get(key) for key in
            ("game", "board", "pot", "stack", "bet_size", "big_blind",
             "first_to_act", "combos", "range_hashes")
        },
        "chance": chance,
        "terminal_river_evaluations": (
            terminal_showdowns * chance["candidate_outcomes"]
            if turn_spot else 0
        ),
        "seconds": elapsed,
        "complete": bool(progress.get("complete")),
        "reached": (
            bool(progress.get("target_reached"))
            if target_mbb is not None else None
        ),
        "stopping_reason": stopping_reason(progress, target_mbb),
        "exploitability_mbb_per_game": float(exploitability),
        "measurement_iteration": metrics.get("measurement_iteration"),
        "iterations_run": progress.get("iteration"),
        "br_mode": metrics.get("br_mode"),
        "guarantee": metrics.get("guarantee"),
        "infosets": metrics.get("infosets"),
        "storage_bytes": metrics.get("storage_bytes"),
        "bytes_per_infoset": metrics.get("bytes_per_infoset"),
        "full_vector_update_passes": update_passes,
        "storage_memory": metrics.get("storage_memory"),
        "terminal_value_batches": metrics.get("terminal_value_batches"),
        "terminal_value_slots": metrics.get("terminal_value_slots"),
        "terminal_showdown_batches": terminal_showdowns,
        "peak_rss_bytes": report.get("peak_rss_bytes"),
        "timing": report.get("timing", {}),
        "checkpoints": checkpoints,
        "target_bracket": (
            target_bracket(checkpoints, target_mbb)
            if target_mbb is not None else None
        ),
    }


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _format_optional(value: float | None, digits: int) -> str:
    return f"{value:.{digits}f}" if value is not None else "-"


def _mib(value: float | None) -> str:
    return f"{value / (1024.0 * 1024.0):.1f}" if value is not None else "-"


def summarize(
    runs: list[dict[str, Any]], spots: list[str], targets: list[float],
    methods: list[str] | None = None,
) -> dict[str, Any]:
    """Group runs into per-spot, per-method, per-target medians and spreads.

    A target counts as reached only when every seed reached it; the individual
    reached counts and times are kept so a partial result cannot look complete.
    """
    summary: dict[str, Any] = {}
    for spot, by_method_runs in _group_runs(runs, spots, methods).items():
        by_method: dict[str, Any] = {}
        for method, method_runs in by_method_runs.items():
            by_target: dict[str, Any] = {}
            for target in targets:
                matching = [
                    run for run in method_runs
                    if run["target_mbb"] == target
                ]
                if not matching:
                    continue
                reached = [run for run in matching if run["reached"]]
                times = [run["seconds"] for run in reached]
                iterations = [
                    run["measurement_iteration"] for run in reached
                    if run["measurement_iteration"] is not None
                ]
                first_below = [
                    run["target_bracket"]["first_below"] for run in reached
                    if run.get("target_bracket", {}).get("first_below")
                ]
                by_target[f"{target:.17g}"] = {
                    "runs": len(matching),
                    "reached": len(reached),
                    "all_reached": len(reached) == len(matching),
                    "median_seconds": _median(times),
                    "min_seconds": min(times) if times else None,
                    "max_seconds": max(times) if times else None,
                    "median_measurement_iteration": _median(
                        [float(value) for value in iterations]
                    ),
                    "median_seconds_to_first_below": _median(
                        [float(entry["elapsed_seconds"]) for entry in first_below]
                    ),
                    "median_solve_seconds_to_first_below": _median(
                        [
                            float(entry["solve_seconds"]) for entry in first_below
                            if entry.get("solve_seconds") is not None
                        ]
                    ),
                    "median_br_seconds_to_first_below": _median(
                        [
                            float(entry["br_seconds"]) for entry in first_below
                            if entry.get("br_seconds") is not None
                        ]
                    ),
                    "median_iteration_to_first_below": _median(
                        [float(entry["iteration"]) for entry in first_below]
                    ),
                    "exploitability_mbb_per_game": [
                        run["exploitability_mbb_per_game"] for run in matching
                    ],
                    # Memory is measured for every run of the target, reached
                    # or not: a process peak does not depend on hitting it.
                    **_cost_fields(matching),
                }
            if by_target:
                by_method[method] = by_target
        summary[spot] = by_method
    return summary


def summarize_fixed(
    runs: list[dict[str, Any]], spots: list[str],
    methods: list[str] | None = None,
) -> dict[str, Any]:
    """Summarize a fixed-horizon campaign per spot and method.

    Every run is expected to stop at the same iteration cap rather than at a
    target. The final checkpoint supplies the solver-only timing, so the exact
    best-response cost is kept separate from the per-iteration solve cost.
    """
    summary: dict[str, Any] = {}
    for spot, by_method_runs in _group_runs(runs, spots, methods).items():
        by_method: dict[str, Any] = {}
        for method, matching in by_method_runs.items():
            if not matching:
                continue
            completed = [run for run in matching if run.get("complete")]
            measured: list[tuple[dict[str, Any], dict[str, Any]]] = []
            for run in completed:
                checkpoints = run.get("checkpoints") or []
                if not checkpoints:
                    continue
                checkpoint = checkpoints[-1]
                if int(checkpoint.get("iteration", 0)) <= 0:
                    continue
                measured.append((run, checkpoint))

            walls = [float(run["seconds"]) for run, _ in measured]
            exploitations = [
                float(checkpoint["exploitability_mbb_per_game"])
                for _, checkpoint in measured
            ]
            iterations = [
                float(checkpoint["iteration"]) for _, checkpoint in measured
            ]
            solves = [
                float(checkpoint["solve_seconds"]) for _, checkpoint in measured
            ]
            elapsed = [
                float(checkpoint["elapsed_seconds"]) for _, checkpoint in measured
            ]
            solve_per_iteration = [
                solve / iteration * 1000.0
                for solve, iteration in zip(solves, iterations)
            ]
            br_seconds = [
                max(0.0, total - solve) for total, solve in zip(elapsed, solves)
            ]

            params = measured[0][0].get("dcfr_params") if measured else None
            by_method[method] = {
                "algorithm": matching[0]["algorithm"],
                "schedule": matching[0]["schedule"],
                "role": matching[0]["role"],
                "runs": len(matching),
                "completed": len(completed),
                "all_completed": len(completed) == len(matching),
                "median_seconds": _median(walls),
                "min_seconds": min(walls) if walls else None,
                "max_seconds": max(walls) if walls else None,
                "median_exploitability_mbb_per_game": _median(exploitations),
                "min_exploitability_mbb_per_game":
                    min(exploitations) if exploitations else None,
                "max_exploitability_mbb_per_game":
                    max(exploitations) if exploitations else None,
                "median_final_iteration": _median(iterations),
                "median_solve_seconds": _median(solves),
                "median_solve_ms_per_iteration":
                    _median(solve_per_iteration),
                "median_br_seconds": _median(br_seconds),
                "final_params": (
                    {key: params.get(key) for key in ("alpha", "beta", "gamma")}
                    if params else None
                ),
                **_cost_fields(matching),
            }
        summary[spot] = by_method
    return summary


def turn_river_cost_comparison(
    runs: list[dict[str, Any]], spots: list[str]
) -> dict[str, Any]:
    """Compare turn solve, certification and memory costs with the river baseline."""
    baseline = json.loads(RIVER_BASELINE.read_text(encoding="utf-8"))
    river_summary = baseline.get("summary", {})
    report: dict[str, Any] = {
        "baseline": str(RIVER_BASELINE.relative_to(Path(__file__).resolve().parents[2])),
        "ratios": {},
    }
    for identifier in spots:
        spot = spot_by_id(identifier)
        if spot.get("street") != "turn":
            continue
        river_id = spot["river_baseline_id"]
        river_methods = river_summary.get(river_id, {})
        turn_methods: dict[str, list[dict[str, Any]]] = {}
        for run in runs:
            if run.get("spot") == identifier:
                turn_methods.setdefault(str(run["method"]), []).append(run)
        spot_report: dict[str, Any] = {}
        for method, method_runs in turn_methods.items():
            river = river_methods.get(method)
            if river is None:
                spot_report[method] = {
                    "status": "no_matching_river_baseline_method",
                    "river_spot": river_id,
                }
                continue
            solve_ms = [
                float(run["timing"]["solve_seconds"])
                / float(run["iterations_run"]) * 1000.0
                for run in method_runs
                if run.get("iterations_run")
                and run.get("timing", {}).get("solve_seconds") is not None
            ]
            br_costs = [
                float(run["timing"]["br_seconds"])
                / float(run["timing"]["checkpoints"])
                for run in method_runs
                if run.get("timing", {}).get("br_seconds") is not None
                and run.get("timing", {}).get("checkpoints")
            ]
            river_runs = [
                run for run in baseline.get("runs", [])
                if run.get("spot") == river_id
                and run.get("method") == method
            ]
            river_br_costs = [
                float(run["timing"]["br_seconds"])
                / float(run["timing"]["checkpoints"])
                for run in river_runs
                if run.get("timing", {}).get("br_seconds") is not None
                and run.get("timing", {}).get("checkpoints")
            ]
            rss = [
                float(run["peak_rss_bytes"])
                for run in method_runs
                if run.get("peak_rss_bytes") is not None
            ]
            turn_values = {
                "solve_ms_per_iteration": _median(solve_ms),
                "br_seconds_per_certification": _median(br_costs),
                "peak_rss_bytes": _median(rss),
            }
            river_values = {
                "solve_ms_per_iteration": river.get(
                    "median_solve_ms_per_iteration"
                ),
                "br_seconds_per_certification": _median(river_br_costs),
                "peak_rss_bytes": river.get("peak_rss_bytes", {}).get("median"),
            }
            ratios = {}
            for key, value in turn_values.items():
                reference = river_values[key]
                ratios[key] = (
                    float(value) / float(reference)
                    if value is not None and reference not in (None, 0)
                    else None
                )
            spot_report[method] = {
                "status": "reported",
                "river_spot": river_id,
                "br_certification_measurements": {
                    "turn_runs": [
                        int(run["timing"]["checkpoints"])
                        for run in method_runs
                        if run.get("timing", {}).get("checkpoints")
                    ],
                    "river_runs": [
                        int(run["timing"]["checkpoints"])
                        for run in river_runs
                        if run.get("timing", {}).get("checkpoints")
                    ],
                },
                "turn_medians": turn_values,
                "river_baseline_medians": river_values,
                "turn_to_river_ratio": ratios,
            }
        report["ratios"][identifier] = spot_report
    return report


T95 = (
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
    2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
    2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
)


def t95(df: int) -> float:
    """Two-sided 95% Student-t quantile for paired seed differences."""
    if df < 1:
        raise ValueError("a confidence interval requires at least two seed pairs")
    if df <= len(T95):
        return T95[df - 1]
    z = 1.959963984540054
    z3, z5, z7 = z ** 3, z ** 5, z ** 7
    return (
        z + (z3 + z) / (4.0 * df)
        + (5.0 * z5 + 16.0 * z3 + 3.0 * z) / (96.0 * df * df)
        + (3.0 * z7 + 19.0 * z5 + 17.0 * z3 - 15.0 * z)
        / (384.0 * df ** 3)
    )


def same_comparison_game(runs: list[dict[str, Any]]) -> bool:
    """Require the same declared game and chance contract before pairing."""
    if not runs:
        return False
    required = ("game", "board", "pot", "stack", "bet_size", "big_blind",
                "first_to_act", "combos", "range_hashes")
    first = runs[0]
    identity = first.get("game_identity")
    if (not isinstance(identity, dict) or any(identity.get(k) is None for k in required)
            or not isinstance(identity["range_hashes"], list)
            or len(identity["range_hashes"]) != 2
            or any(not isinstance(h, str) or not h for h in identity["range_hashes"])
            or not isinstance(first.get("chance"), dict) or not first["chance"]
            or first.get("range_mode") not in ("sampled", "enumerated")):
        return False
    return all(run.get("game_identity") == identity and run.get("chance") == first["chance"]
               and run.get("range_mode") == first["range_mode"]
               and (run.get("range_hashes") is None or
                    run["range_hashes"] == identity["range_hashes"]) for run in runs)


def paired_seed_uncertainty(
    runs: list[dict[str, Any]], spots: list[str], baseline: str = "cfr"
) -> dict[str, Any]:
    """Compare fixed-horizon exploitability with same-seed paired differences.

    Positive differences mean the candidate is more exploitable than the
    baseline. Only complete runs with a final exact-BR checkpoint participate;
    missing pairs and duplicate seed rows remain explicit in the report.
    """
    eligible: dict[str, dict[str, dict[int, tuple[float, str | None, int, dict]]]] = {}
    for run in runs:
        if run.get("target_mbb") is not None or not run.get("complete"):
            continue
        checkpoints = run.get("checkpoints") or []
        if not checkpoints:
            continue
        final = checkpoints[-1]
        if (
            run.get("br_mode") != "exact"
            or run.get("guarantee") != "nash"
            or int(final.get("iteration", 0)) <= 0
            or final.get("exploitability_mbb_per_game") is None
        ):
            continue
        spot = str(run["spot"])
        method = str(run["method"])
        seed = int(run["seed"])
        values = eligible.setdefault(spot, {}).setdefault(method, {})
        if seed in values:
            raise ValueError(
                f"duplicate fixed-horizon run for {spot}/{method} seed {seed}"
            )
        values[seed] = (
            float(final["exploitability_mbb_per_game"]),
            run.get("range_mode"),
            int(final["iteration"]),
            run,
        )

    report: dict[str, Any] = {
        "baseline_method": baseline,
        "difference": "candidate minus baseline exploitability in mbb/game",
        "confidence_level": 0.95,
        "interval": "two-sided Student-t interval over same-seed differences",
        "spots": {},
    }
    for spot in spots:
        by_method = eligible.get(spot, {})
        baseline_runs = by_method.get(baseline, {})
        spot_report: dict[str, Any] = {}
        for method, method_runs in by_method.items():
            if method == baseline:
                continue
            common = sorted(set(baseline_runs) & set(method_runs))
            baseline_only = sorted(set(baseline_runs) - set(method_runs))
            method_only = sorted(set(method_runs) - set(baseline_runs))
            pairs = []
            incompatible = []
            for seed in common:
                reference, reference_range, reference_iteration, reference_run = baseline_runs[seed]
                candidate, candidate_range, candidate_iteration, candidate_run = method_runs[seed]
                if (
                    reference_range != candidate_range
                    or reference_iteration != candidate_iteration
                    or reference_range not in ("sampled", "enumerated")
                    or not same_comparison_game([reference_run, candidate_run])
                ):
                    incompatible.append(seed)
                    continue
                pairs.append({
                    "seed": seed,
                    "range_mode": reference_range,
                    "iteration": reference_iteration,
                    "baseline_exploitability_mbb_per_game": reference,
                    "candidate_exploitability_mbb_per_game": candidate,
                    "difference_mbb_per_game": candidate - reference,
                })

            differences = [pair["difference_mbb_per_game"] for pair in pairs]
            count = len(differences)
            mean = statistics.mean(differences) if differences else None
            sd = statistics.stdev(differences) if count >= 2 else None
            half_width = (
                t95(count - 1) * sd / (count ** 0.5)
                if sd is not None else None
            )
            spot_report[method] = {
                "status": (
                    "reported" if count >= 2 else
                    "insufficient_pairs" if not incompatible else
                    "incompatible_pair_inputs"
                ),
                "paired_seed_count": count,
                "paired_seeds": [pair["seed"] for pair in pairs],
                "unpaired_baseline_seeds": baseline_only,
                "unpaired_candidate_seeds": method_only,
                "incompatible_seeds": incompatible,
                "paired_differences": pairs,
                "mean_difference_mbb_per_game": mean,
                "sample_sd_mbb_per_game": sd,
                "ci95_lower_mbb_per_game": (
                    mean - half_width if half_width is not None else None
                ),
                "ci95_upper_mbb_per_game": (
                    mean + half_width if half_width is not None else None
                ),
            }
        spot_report["status"] = (
            "baseline_missing" if baseline not in by_method else "reported"
        )
        report["spots"][spot] = spot_report
    return report


def _group_runs(
    runs: list[dict[str, Any]], spots: list[str],
    methods: list[str] | None = None,
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Index runs by spot and method, in the declared order of both."""
    return {
        spot: {
            method: [
                run for run in runs
                if run["spot"] == spot and run["method"] == method
            ]
            for method in (methods or list(METHOD_LABELS))
        }
        for spot in spots
    }


def equal_time_quality(
    runs: list[dict[str, Any]], spots: list[str], methods: list[str],
    baseline: str,
) -> dict[str, Any]:
    """Compare exact exploitability at a matched wall-clock budget.

    For each spot and seed, the budget is the shortest completed elapsed time
    among the selected methods. Each method contributes its last exact-BR
    checkpoint at or before that budget, so solving and certification time are
    both charged and no quality value is interpolated between measurements.
    """
    eligible: dict[str, dict[str, dict[int, dict[str, Any]]]] = {}
    for run in runs:
        checkpoints = run.get("checkpoints") or []
        if (run.get("target_mbb") is not None or not run.get("complete") or
                run.get("br_mode") != "exact" or
                run.get("guarantee") != "nash" or not checkpoints):
            continue
        spot = str(run["spot"])
        method = str(run["method"])
        seed = int(run["seed"])
        by_seed = eligible.setdefault(spot, {}).setdefault(method, {})
        if seed in by_seed:
            raise ValueError(
                f"duplicate fixed-horizon run for {spot}/{method} seed {seed}"
            )
        valid = [
            checkpoint for checkpoint in checkpoints
            if checkpoint.get("elapsed_seconds") is not None and
            checkpoint.get("exploitability_mbb_per_game") is not None and
            int(checkpoint.get("iteration", 0)) > 0
        ]
        valid.sort(key=lambda checkpoint: (
            float(checkpoint["elapsed_seconds"]),
            int(checkpoint["iteration"]),
        ))
        if valid:
            by_seed[seed] = {"run": run, "checkpoints": valid}

    report: dict[str, Any] = {
        "baseline_method": baseline,
        "quality": "exact exploitability in mbb/game at matched elapsed wall time",
        "budget_rule": (
            "For each spot and seed, use the minimum final reported elapsed "
            "time across selected methods; choose each method's last exact-BR "
            "checkpoint at or before that budget. This charges solve and BR "
            "time and does not interpolate checkpoints."
        ),
        "confidence_level": 0.95,
        "interval": "two-sided Student-t interval over same-seed differences",
        "spots": {},
    }
    for spot in spots:
        by_method = eligible.get(spot, {})
        common_seeds = set.intersection(*[
            set(by_method.get(method, {})) for method in methods
        ]) if methods else set()
        paired: dict[str, list[dict[str, Any]]] = {
            method: [] for method in methods
        }
        budgets: list[float] = []
        incompatible_seeds = []
        for seed in sorted(common_seeds):
            matched_runs = [by_method[method][seed] for method in methods]
            if not same_comparison_game([item["run"] for item in matched_runs]):
                incompatible_seeds.append(seed)
                continue
            final_times = []
            for item in matched_runs:
                final_time = item["run"].get("timing", {}).get(
                    "elapsed_seconds"
                )
                if final_time is None:
                    final_time = item["run"].get("seconds")
                if final_time is None:
                    raise ValueError(
                        f"missing elapsed time for {spot}/{seed}"
                    )
                final_times.append(float(final_time))
            budget = min(final_times)
            selected: dict[str, dict[str, Any]] = {}
            for method in methods:
                item = by_method[method][seed]
                checkpoints = [
                    checkpoint for checkpoint in item["checkpoints"]
                    if float(checkpoint["elapsed_seconds"]) <= budget
                ]
                if not checkpoints:
                    break
                checkpoint = checkpoints[-1]
                selected[method] = {
                    "seed": seed,
                    "common_time_budget_seconds": budget,
                    "checkpoint_elapsed_seconds": float(
                        checkpoint["elapsed_seconds"]
                    ),
                    "iteration": int(checkpoint["iteration"]),
                    "exploitability_mbb_per_game": float(
                        checkpoint["exploitability_mbb_per_game"]
                    ),
                }
            if len(selected) != len(methods):
                continue
            budgets.append(budget)
            for method in methods:
                paired[method].append(selected[method])

        baseline_by_seed = {
            row["seed"]: row["exploitability_mbb_per_game"]
            for row in paired.get(baseline, [])
        }
        method_report: dict[str, Any] = {}
        for method, rows in paired.items():
            differences = [
                row["exploitability_mbb_per_game"] - baseline_by_seed[row["seed"]]
                for row in rows if row["seed"] in baseline_by_seed
            ]
            count = len(differences)
            mean = statistics.mean(differences) if differences else None
            sd = statistics.stdev(differences) if count >= 2 else None
            half_width = (
                t95(count - 1) * sd / (count ** 0.5)
                if sd is not None else None
            )
            values = [row["exploitability_mbb_per_game"] for row in rows]
            method_report[method] = {
                "matched_seed_count": len(rows),
                "median_exploitability_mbb_per_game": _median(values),
                "median_checkpoint_elapsed_seconds": _median(
                    [row["checkpoint_elapsed_seconds"] for row in rows]
                ),
                "paired_difference_vs_baseline_mbb_per_game": {
                    "seed_count": count,
                    "mean": mean,
                    "median": _median(differences),
                    "ci95_lower": mean - half_width if half_width is not None else None,
                    "ci95_upper": mean + half_width if half_width is not None else None,
                    "per_seed": differences,
                },
                "per_seed": rows,
            }
        report["spots"][spot] = {
            "status": (
                "reported" if paired.get(baseline) else
                "incompatible_game_inputs" if incompatible_seeds else
                "no_common_completed_checkpoints"
            ),
            "matched_seed_count": len(paired.get(baseline, [])),
            "incompatible_seeds": incompatible_seeds,
            "common_time_budget_seconds": _stats(budgets),
            "methods": method_report,
        }
    return report


def _cost_fields(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Memory and stopping evidence, shared by both summaries."""
    return {
        "peak_rss_bytes": _stats([run.get("peak_rss_bytes") for run in runs]),
        "solver_storage_bytes": _stats(
            [run.get("storage_bytes") for run in runs]
        ),
        "terminal_value_batches": _stats(
            [run.get("terminal_value_batches") for run in runs]
        ),
        "terminal_value_slots": _stats(
            [run.get("terminal_value_slots") for run in runs]
        ),
        "terminal_showdown_batches": _stats(
            [run.get("terminal_showdown_batches") for run in runs]
        ),
        "terminal_river_evaluations": _stats(
            [run.get("terminal_river_evaluations") for run in runs]
        ),
        "infosets": _stats([run.get("infosets") for run in runs]),
        "bytes_per_infoset": _stats(
            [run.get("bytes_per_infoset") for run in runs]
        ),
        "full_vector_update_passes": _stats(
            [run.get("full_vector_update_passes") for run in runs]
        ),
        "stopping_reasons": sorted(
            {run.get("stopping_reason") for run in runs} - {None}
        ),
    }


def methods_are_inert(runs: list[dict[str, Any]]) -> bool:
    """True when every available method measured the same thing.

    This happens on a driver that applies one update rule regardless of the
    preset: the algorithm axis is then recorded but has no effect, and the
    comparison would be meaningless. Only spots where every compared method
    actually ran are considered.
    """
    available: dict[str, set[str]] = {}
    grouped: dict[tuple[str, Any, int], list[dict[str, Any]]] = {}
    for run in runs:
        available.setdefault(run["spot"], set()).add(run["method"])
        grouped.setdefault(
            (run["spot"], run["target_mbb"], run["seed"]), []
        ).append(run)
    complete = [
        group for (spot, _, _), group in grouped.items()
        if {run["method"] for run in group} == available[spot]
    ]
    if not complete or any(len(methods) < 2 for methods in available.values()):
        return False
    return all(
        len({
            (run["exploitability_mbb_per_game"], run["measurement_iteration"])
            for run in group
        }) == 1
        for group in complete
    )


def identical_method_groups(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """List methods that measured the same exploitability on every seed.

    Equality is over the whole per-seed vector, not a rounded median, so this
    only reports methods that are identical by construction (for example two
    traversals of the same update rule).
    """
    by_spot_target: dict[tuple[str, Any], dict[str, list[float]]] = {}
    for run in runs:
        by_spot_target.setdefault(
            (run["spot"], run["target_mbb"]), {}
        ).setdefault(run["method"], []).append(run["exploitability_mbb_per_game"])
    groups: list[dict[str, Any]] = []
    for (spot, target), per_method in sorted(
        by_spot_target.items(), key=lambda item: (item[0][0], str(item[0][1]))
    ):
        buckets: dict[tuple[float, ...], list[str]] = {}
        for method, values in per_method.items():
            buckets.setdefault(tuple(sorted(values)), []).append(method)
        for methods in buckets.values():
            if len(methods) > 1:
                groups.append({
                    "spot": spot,
                    "target_mbb": target,
                    "methods": sorted(methods),
                })
    return groups


def process_overhead_seconds(run: dict[str, Any]) -> float | None:
    """Wall-clock seconds a run spent outside the solver's own accounting.

    `seconds` is measured around the whole subprocess; `timing.elapsed_seconds`
    is what the solver reports for its own work. The difference is process
    startup plus anything the machine did to the process, and it stayed below
    0.02 s across the published campaigns. A larger gap means the ranking was
    timed against the machine, not against the method.
    """
    reported = (run.get("timing") or {}).get("elapsed_seconds")
    wall = run.get("seconds")
    if reported is None or wall is None:
        return None
    return float(wall) - float(reported)


def stalled_runs(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs whose wall clock ran away from the solver's own report.

    A run with no reported time cannot be checked and is not flagged; the
    diagnostics say so rather than assuming it was clean.
    """
    stalled: list[dict[str, Any]] = []
    for run in runs:
        overhead = process_overhead_seconds(run)
        if overhead is None or overhead <= STALL_SECONDS:
            continue
        stalled.append({
            "spot": run.get("spot"),
            "method": run.get("method"),
            "seed": run.get("seed"),
            "target_mbb": run.get("target_mbb"),
            "wall_seconds": run.get("seconds"),
            "reported_seconds": (run.get("timing") or {}).get(
                "elapsed_seconds"
            ),
            "overhead_seconds": overhead,
        })
    return stalled


def seeds_are_inert(runs: list[dict[str, Any]]) -> bool:
    """True when every seed measured the same exploitability on a sampled range.

    A fully enumerated range is seed-independent by construction, so identical
    rows are expected there and never flagged. A sampled range that reports one
    number for every seed is the failure mode this catches: `--seed` never
    reached the range sample, so the reported spread would be invented. At
    least two seeds of the same spot, method and target are required before the
    claim means anything.
    """
    grouped: dict[tuple[str, str, Any], list[dict[str, Any]]] = {}
    for run in runs:
        grouped.setdefault(
            (run["spot"], run["method"], run["target_mbb"]), []
        ).append(run)
    for group in grouped.values():
        if len({run.get("seed") for run in group}) < 2:
            continue
        if not all(run.get("range_mode") == "sampled" for run in group):
            continue
        if len({run["exploitability_mbb_per_game"] for run in group}) == 1:
            return True
    return False


def render_fixed_markdown(
    summary: dict[str, Any], spots: list[str],
    paired: dict[str, Any] | None = None,
) -> str:
    lines: list[str] = []
    for spot in spots:
        if spot not in summary:
            continue
        lines.append(f"### {spot}")
        lines.append(
            "| method | role | completed | final iter | median exploitability "
            "| min | max | solve ms/iter | solve s | BR s | wall s | peak MiB |"
        )
        lines.append(
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
        )
        for method, entry in summary[spot].items():
            final_iteration = entry["median_final_iteration"]
            lines.append(
                "| {method} | {role} | {completed}/{runs} | {iteration} | "
                "{expl} | {emin} | {emax} | {solve_iter} | {solve} | {br} | "
                "{wall} | {peak} |".format(
                    method=method,
                    role=entry["role"],
                    completed=entry["completed"],
                    runs=entry["runs"],
                    iteration=(
                        f"{final_iteration:.0f}"
                        if final_iteration is not None else "-"
                    ),
                    expl=_format_optional(
                        entry["median_exploitability_mbb_per_game"], 3
                    ),
                    emin=_format_optional(
                        entry["min_exploitability_mbb_per_game"], 3
                    ),
                    emax=_format_optional(
                        entry["max_exploitability_mbb_per_game"], 3
                    ),
                    solve_iter=_format_optional(
                        entry["median_solve_ms_per_iteration"], 3
                    ),
                    solve=_format_optional(entry["median_solve_seconds"], 3),
                    br=_format_optional(entry["median_br_seconds"], 3),
                    wall=_format_optional(entry["median_seconds"], 3),
                    peak=_mib(entry.get("peak_rss_bytes", {}).get("max")),
                )
            )
        lines.append("")
    if paired is not None:
        lines.extend(["", "## Paired seed uncertainty", ""])
        baseline = paired.get("baseline_method", "cfr")
        lines.append(
            f"Difference is candidate minus {baseline} exploitability; "
            "positive values "
            "are worse. Intervals use matched seeds and a two-sided 95% "
            "Student-t confidence interval."
        )
        for spot in spots:
            spot_entry = paired.get("spots", {}).get(spot, {})
            if not spot_entry:
                continue
            lines.extend(["", f"### {spot}"])
            lines.append(
                "| method | paired seeds | mean delta mbb/game | 95% CI |"
            )
            lines.append("|---|---:|---:|---:|")
            for method, entry in spot_entry.items():
                if method == "status":
                    continue
                lower = entry.get("ci95_lower_mbb_per_game")
                upper = entry.get("ci95_upper_mbb_per_game")
                interval = (
                    f"[{lower:.3f}, {upper:.3f}]"
                    if lower is not None and upper is not None else
                    entry["status"]
                )
                mean = entry.get("mean_difference_mbb_per_game")
                mean_text = f"{mean:.3f}" if mean is not None else "-"
                lines.append(
                    f"| {method} | {entry['paired_seed_count']} | "
                    f"{mean_text} | {interval} |"
                )
    return "\n".join(lines).rstrip()


def render_markdown(
    summary: dict[str, Any], spots: list[str], targets: list[float]
) -> str:
    """Render the time-to-target tables with certification and memory cost.

    "unreached" marks a target no seed reached; the certification (BR) and
    solver (solve) seconds are the components of the crossing time, and the
    peak RSS is the process high-water mark of the same runs.
    """
    lines: list[str] = []
    for spot in spots:
        if spot not in summary:
            continue
        lines.append(f"### {spot}")
        lines.append(
            "| target (mbb/game) | method | reached | median s | min s | max s "
            "| solve s | BR s | peak MiB |"
        )
        lines.append("|---:|---|---:|---:|---:|---:|---:|---:|---:|")
        for target in targets:
            key = f"{target:.17g}"
            for method, by_target in summary[spot].items():
                entry = by_target.get(key)
                if entry is None:
                    continue
                median = entry["median_seconds"]
                lines.append(
                    "| {target:.0f} | {method} | {reached}/{runs} | {median} | "
                    "{minimum} | {maximum} | {solve} | {br} | {peak} |".format(
                        target=target,
                        method=method,
                        reached=entry["reached"],
                        runs=entry["runs"],
                        median=(
                            f"{median:.3f}" if median is not None
                            else "unreached"
                        ),
                        minimum=(
                            f"{entry['min_seconds']:.3f}"
                            if entry["min_seconds"] is not None else "-"
                        ),
                        maximum=(
                            f"{entry['max_seconds']:.3f}"
                            if entry["max_seconds"] is not None else "-"
                        ),
                        solve=_format_optional(
                            entry.get("median_solve_seconds_to_first_below"), 3
                        ),
                        br=_format_optional(
                            entry.get("median_br_seconds_to_first_below"), 3
                        ),
                        peak=_mib(
                            entry.get("peak_rss_bytes", {}).get("max")
                        ),
                    )
                )
        lines.append("")
    return "\n".join(lines).rstrip()


def cpu_model() -> str | None:
    """Best-effort CPU model name; None when the platform does not expose it."""
    system = platform.system()
    try:
        if system == "Darwin":
            completed = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True, text=True, check=False, timeout=5,
            )
            return completed.stdout.strip() or None
        if system == "Linux":
            text = Path("/proc/cpuinfo").read_text(
                encoding="utf-8", errors="replace"
            )
            for line in text.splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[-1].strip() or None
            return None
        if system == "Windows":
            return os.environ.get("PROCESSOR_IDENTIFIER", "").strip() or None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def physical_cores() -> int | None:
    """Best-effort physical core count, separate from logical workers."""
    try:
        if platform.system() == "Darwin":
            value = subprocess.check_output(
                ["sysctl", "-n", "hw.physicalcpu"], text=True, timeout=5)
            return int(value.strip())
        if platform.system() == "Linux":
            blocks = Path("/proc/cpuinfo").read_text().split("\n\n")
            cores = set()
            for block in blocks:
                fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
                fields = {k.strip(): v.strip() for k, v in fields.items()}
                if "physical id" in fields and "core id" in fields:
                    cores.add((fields["physical id"], fields["core id"]))
            return len(cores) or None
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def binary_sha256(path: Any) -> str | None:
    if not isinstance(path, (str, Path)) or not Path(path).is_file():
        return None
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_targets(text: str) -> list[float]:
    targets = sorted({float(part) for part in text.split(",")}, reverse=True)
    if not targets or any(not math.isfinite(target) or target <= 0.0 for target in targets):
        raise argparse.ArgumentTypeError("targets must be finite positive mbb/game values")
    return targets


def parse_seeds(text: str) -> list[int]:
    seeds = [int(part) for part in text.split(",")]
    if not seeds or any(seed < 0 for seed in seeds):
        raise argparse.ArgumentTypeError("seeds must be non-negative integers")
    return seeds


def parse_int_list(text: str) -> list[int]:
    try:
        values = [int(part) for part in text.split(",") if part.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("values must be integers") from exc
    if not values or any(value <= 0 for value in values):
        raise argparse.ArgumentTypeError("values must be positive integers")
    return values


def parse_token_list(text: str) -> list[str]:
    values = [part.strip() for part in text.split(",") if part.strip()]
    if not values:
        raise argparse.ArgumentTypeError("at least one value is required")
    return values


def campaign(
    solver: Path,
    spots: list[str],
    options: argparse.Namespace,
    targets: list[float | None],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    """Run every available (spot, method, target, seed) and collect the runs.

    A preset the driver refuses for a spot is recorded once with the driver's
    message and skipped for that spot, so one inapplicable preset cannot abort
    the campaign. The per-run solver reports are intermediates, not artifacts:
    they live in a temporary directory, so pointing --output at a baseline
    directory does not litter the repository with one JSON per run.
    """
    runs: list[dict[str, Any]] = []
    unavailable: dict[str, dict[str, str]] = {}
    precision_args = (
        () if options.precision == "f64" and
        options.precision_error_budget == 1e-6
        else (options.precision, options.precision_error_budget)
    )
    with tempfile.TemporaryDirectory(prefix="pe-plo4-ttt-") as scratch:
        workdir = Path(scratch)
        for identifier in spots:
            spot = spot_by_id(identifier)
            for method in (
                METHODS_BY_LABEL[label] for label in options.methods
            ):
                minimum_iterations = int(method.get("minimum_iterations", 1))
                if options.iterations < minimum_iterations:
                    unavailable.setdefault(identifier, {})[
                        method["method"]
                    ] = (
                        f"requested horizon {options.iterations} is below the "
                        f"minimum {minimum_iterations} needed for a valid "
                        "average policy"
                    )
                    continue
                error = preflight(solver, spot, method, workdir, *precision_args)
                if error is not None:
                    unavailable.setdefault(identifier, {})[
                        method["method"]
                    ] = error
                    print(
                        f"skipping {identifier}/{method['method']}: {error}",
                        file=sys.stderr,
                    )
                    continue
                for target in targets:
                    for seed in options.seeds:
                        outcome = run_once(
                                solver, spot, method, seed, target,
                                options.iterations, options.interval,
                                options.combos, workdir, *precision_args,
                            )
                        identity = outcome.get("game_identity")
                        if identity is not None:
                            for previous in runs:
                                if (previous.get("spot") == identifier and
                                        previous.get("seed") == seed and
                                        previous.get("game_identity") != identity):
                                    raise RuntimeError(
                                        f"unmatched game or range for {identifier}/seed {seed}"
                                    )
                        runs.append(outcome)
    return runs, unavailable


def build_document(
    options: argparse.Namespace,
    spots: list[str],
    runs: list[dict[str, Any]],
    unavailable: dict[str, dict[str, str]],
    fixed_horizon: bool,
) -> dict[str, Any]:
    """Assemble the artifact: geometry, methods, diagnostics and summary.

    The summary and the diagnostics are computed from the full checkpoint
    history, so omitting the histories from the written copy cannot change what
    the document claims.
    """
    summary = (
        summarize_fixed(runs, spots, options.methods) if fixed_horizon
        else summarize(runs, spots, options.targets, options.methods)
    )
    paired = (
        paired_seed_uncertainty(runs, spots, options.baseline_method)
        if fixed_horizon else {
            "status": "not_applicable_time_to_target_runs_have_different_horizons",
            "baseline_method": options.baseline_method,
            "spots": {},
        }
    )
    equal_time = (
        equal_time_quality(runs, spots, options.methods,
                           options.baseline_method)
        if fixed_horizon else {
            "status": "not_applicable_time_to_target_runs_have_different_horizons",
            "baseline_method": options.baseline_method,
            "spots": {},
        }
    )
    turn_river_costs = turn_river_cost_comparison(runs, spots)
    inert = methods_are_inert(runs)
    seeds_inert = seeds_are_inert(runs)
    stalled = stalled_runs(runs)
    overheads = [
        overhead for overhead in (process_overhead_seconds(run) for run in runs)
        if overhead is not None
    ]
    return {
        "schema": SCHEMA,
        "issue": 284,
        "related_issues": [285, 306, 339, 340, 345, 355],
        "campaign_mode": "fixed-horizon" if fixed_horizon else "time-to-target",
        "spots": [
            {key: spot[key] for key in (
                "id", "street", "board", "pot", "stack", "bet_size",
                "river_baseline_id", "group", "reference", "note"
            ) if key in spot}
            for spot in (spot_by_id(identifier) for identifier in spots)
        ],
        "chance_contract": {
            "turn_mode": "enumerated_terminal_exact",
            "candidate_outcomes": 48,
            "weight_per_candidate": 1.0 / 48.0,
            "legal_outcomes_per_combo_pair": 40,
            "weighting": (
                "uniform over cards unseen on the four-card board; a river "
                "overlapping either four-card hand has zero mass; compatible "
                "runouts are normalized by their exact joint deal mass"
            ),
            "sampled_chance_preset": "unavailable until the adapter exposes "
            "an explicit direct-chance-sampling node",
        },
        "game": {
            "game": GAME,
            "big_blind": BIG_BLIND,
            "first_to_act": FIRST_TO_ACT,
            "combos": options.combos,
            "iterations_cap": options.iterations,
            "fixed_horizon": fixed_horizon,
            "exploitability_interval": options.interval,
            "targets_mbb_per_game": [] if fixed_horizon else options.targets,
            "seeds": options.seeds,
            "precision": getattr(options, "precision", "f64"),
            "precision_error_budget": getattr(
                options, "precision_error_budget", 1e-6
            ),
        },
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor() or None,
            "cpu_model": cpu_model(),
            "logical_cores": os.cpu_count(),
            "physical_cores": physical_cores(),
            "solver_binary_sha256": binary_sha256(getattr(options, "solver", None)),
            "python": platform.python_version(),
            "note": (
                "Wall clocks and peak RSS are machine-specific evidence, not "
                "a CI speed gate."
            ),
        },
        "methods": {
            "compared": [
                {
                    "method": entry["method"],
                    "algorithm": entry["algorithm"],
                    "schedule": entry["schedule"],
                    "role": entry["role"],
                    "ablation": entry.get("ablation"),
                }
                for entry in (
                    METHODS_BY_LABEL[label] for label in options.methods
                )
            ],
            "comparison_baseline": options.baseline_method,
            "quality_definition": (
                "exploitability_mbb_per_game: exploitability (half the raw "
                "NashConv) in mbb per hand of the declared big blind, from the "
                "same exact best-response evaluator for every method"
            ),
            "unavailable": unavailable,
            "unsupported": list(UNSUPPORTED_METHODS),
        },
        "br_quality": {
            "mode": sorted({run["br_mode"] for run in runs}),
            "guarantee": sorted({run["guarantee"] for run in runs}),
            "note": (
                "Lane A measures exact best responses; the fixed horizon is "
                "an iteration count, not a reached target."
                if fixed_horizon else
                "Lane A measures exact best responses; a reached target is a "
                "measured value, not a sampled estimate."
            ),
        },
        "paired_seed_uncertainty": paired,
        "equal_time_quality": equal_time,
        "pot_normalized_time_to_target": (
            pot_target_analysis(runs, spots) if fixed_horizon else {
                "status": "requires_fixed_horizon_checkpoints"
            }
        ),
        "turn_river_cost_comparison": turn_river_costs,
        "diagnostics": {
            "methods_are_inert": inert,
            "seeds_are_inert": seeds_inert,
            "identical_method_groups": identical_method_groups(runs),
            "stalled_runs": stalled,
            "max_process_overhead_seconds": (
                max(overheads) if overheads else None
            ),
            "methods_note": (
                "True means every available method produced the same "
                "measurement at the same iteration: the driver applies one "
                "update rule and the algorithm axis is not a comparison."
            ) if inert else (
                "Methods produced different measurements; the summary is a "
                "comparison. `identical_method_groups` lists methods that "
                "agreed on every seed, which is expected when two presets "
                "share an update rule on a spot without chance nodes."
            ),
            "seeds_note": (
                "True means every seed measured the same exploitability "
                "while the range was sampled: --seed never reached the range "
                "sample, so the per-seed spread is a repetition check, not a "
                "distribution."
            ) if seeds_inert else (
                "No seed group reported one measurement across a sampled "
                "range; an enumerated range is seed-independent and is not "
                "flagged."
            ),
            "stall_note": (
                f"{len(stalled)} run(s) took more than {STALL_SECONDS:g} s of "
                "wall clock beyond the time the solver reported for itself: "
                "the machine stalled mid-run, so their times measure the "
                "machine and not the method."
            ) if stalled else (
                f"No run spent more than {STALL_SECONDS:g} s of wall clock "
                "beyond the solver's own report, so the wall clocks above "
                "are method measurements."
            ),
        },
        "runs": runs,
        "summary": summary,
        "checkpoints_omitted": options.omit_checkpoints,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--solver", default="build/local/tools/pe-plo4-lane-a",
        help="path to pe-plo4-lane-a",
    )
    parser.add_argument(
        "--spot", type=parse_spots, default=None,
        help=(
            "comma-separated spot ids or groups, or 'all' (default, "
            f"{len(spot_ids())} spots; matrix default k9_certified); "
            f"known: {', '.join(known_spot_ids())}; "
            f"opt-in groups: {', '.join(SPOT_GROUPS)}"
        ),
    )
    parser.add_argument(
        "--methods", type=parse_methods, default=None,
        help=(
            "comma-separated method ids, or 'all' (default); "
            f"known: {', '.join(METHOD_LABELS)}"
        ),
    )
    parser.add_argument(
        "--matrix", action="store_true",
        help=(
            "run the issue #627 cross-backend execution matrix instead of "
            "the single-axis time-to-target campaign"
        ),
    )
    parser.add_argument(
        "--backends", type=parse_token_list, default=None,
        help=(
            "matrix backend axis: cpu_ref,cpu_par,metal,cuda,hip,opencl "
            "(default: cpu_ref)"
        ),
    )
    parser.add_argument(
        "--simd-kernels", type=parse_token_list, default=None,
        help=(
            "matrix kernel axis: scalar,auto,neon,avx2,avx512 "
            "(default: scalar,auto)"
        ),
    )
    parser.add_argument(
        "--threads", type=parse_int_list, default=None,
        help="matrix thread-count axis (default: 1)",
    )
    parser.add_argument(
        "--precisions", type=parse_token_list, default=None,
        help=(
            "matrix storage-precision axis: f64,f32,mixed,fixed16,adaptive "
            "(default: --precision value)"
        ),
    )
    parser.add_argument(
        "--traversals", type=parse_token_list, default=None,
        help="matrix traversal axis (default: full-vector)",
    )
    parser.add_argument(
        "--widths", type=parse_int_list, default=None,
        help="matrix combo-width axis (default: --combos value)",
    )
    parser.add_argument(
        "--certify", default=None,
        help=("independent CPU FP64 certifier path for --matrix "
              "(default: sibling pe-plo4-certify of --solver)"),
    )
    parser.add_argument(
        "--repo", default=".",
        help="repository directory used to run the matrix commands",
    )
    parser.add_argument(
        "--warmups", type=int, default=1,
        help="matrix warm-up runs per cell (default: 1)",
    )
    parser.add_argument(
        "--repeats", type=int, default=1,
        help="matrix measured repeats per cell (default: 1)",
    )
    parser.add_argument(
        "--certify-iterations", type=int, default=64,
        help="matrix independent BR iteration cap (default: 64)",
    )
    parser.add_argument(
        "--memory-budget-mib", type=float, default=256.0,
        help="matrix process-memory gate in MiB (default: 256)",
    )
    parser.add_argument(
        "--compute-bench", default=None,
        help=("optional bench_pe_compute path for separate dense-kernel "
              "throughput probes"),
    )
    parser.add_argument(
        "--baseline-method", default="cfr",
        help=(
            "fixed-horizon paired-difference baseline; must also appear in "
            "--methods (default: cfr)"
        ),
    )
    parser.add_argument(
        "--list-spots", action="store_true",
        help="print the built-in spots and exit",
    )
    parser.add_argument(
        "--iterations", type=int, default=DEFAULT_ITERATIONS,
        help="iteration cap; exact horizon with --fixed-horizon",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--fixed-horizon", action="store_true",
        help="run every method to --iterations without stopping on a target",
    )
    mode.add_argument(
        "--targets", type=parse_targets, default=DEFAULT_TARGETS,
        help="comma-separated exploitability targets in mbb/game",
    )
    parser.add_argument(
        "--seeds", type=parse_seeds, default=DEFAULT_SEEDS,
        help="comma-separated seeds",
    )
    parser.add_argument(
        "--combos", type=int, default=COMBOS,
        help="combos per range (exact enumeration or deterministic sample)",
    )
    parser.add_argument(
        "--precision", choices=("f64", "f32", "mixed", "fixed16", "adaptive"),
        default="f64", help="solver storage precision (default: f64)",
    )
    parser.add_argument(
        "--precision-error-budget", type=float, default=1e-6,
        help="positive finite error budget for adaptive precision",
    )
    parser.add_argument(
        "--interval", type=int, default=DEFAULT_INTERVAL,
        help="iterations between exact-BR measurements",
    )
    parser.add_argument(
        "--omit-checkpoints", action="store_true",
        help=(
            "write summaries and per-run metrics without the per-run "
            "checkpoint histories"
        ),
    )
    parser.add_argument(
        "--output", default=None,
        help="JSON destination",
    )
    options = parser.parse_args(argv[1:])

    if options.spot is None:
        options.spot = ["k9_certified"] if options.matrix else list(spot_ids())
    if options.methods is None:
        if options.matrix:
            options.methods = [
                "cfr", "cfr_plus", "dcfr", "dcfr_hs15", "dcfr_hs30"
            ]
        else:
            options.methods = list(METHOD_LABELS)

    if options.list_spots:
        for spot in SPOTS:
            print(
                f"{spot['id']:<24} {spot['street']:<5} {spot['board']}  "
                f"pot {spot['pot']:g}  "
                f"stack {spot['stack']:g}  bet {spot['bet_size']:g}  "
                f"river baseline {spot.get('river_baseline_id', '—')}  "
                f"({spot['note']})"
            )
        return 0
    if options.iterations <= 0:
        parser.error("--iterations must be positive")
    if options.interval <= 0:
        parser.error("--interval must be positive")
    if not (options.precision_error_budget > 0.0 and
            options.precision_error_budget < float("inf")):
        parser.error("--precision-error-budget must be finite and positive")
    fixed_horizon = options.fixed_horizon
    if options.baseline_method not in METHODS_BY_LABEL:
        parser.error(
            f"unknown baseline method {options.baseline_method!r}; "
            f"known: {', '.join(METHOD_LABELS)}"
        )
    if fixed_horizon and options.baseline_method not in options.methods:
        parser.error(
            f"baseline method {options.baseline_method!r} must be included "
            "in --methods for a paired fixed-horizon comparison"
        )
    if fixed_horizon and options.iterations % options.interval != 0:
        parser.error(
            "--iterations must be a multiple of --interval in fixed-horizon mode"
        )
    if options.output:
        output = Path(options.output)
    elif options.matrix:
        output = Path("build/plo4-cross-backend-matrix.json")
    elif fixed_horizon:
        output = Path("build/plo4-fixed-horizon.json")
    else:
        output = Path("build/plo4-time-to-target.json")

    solver = Path(options.solver)
    if not solver.is_file():
        print(f"missing solver: {solver}", file=sys.stderr)
        return 2
    output.parent.mkdir(parents=True, exist_ok=True)

    if options.matrix:
        import plo4_cross_backend_matrix as matrix
        options.output = str(output)
        return matrix.run(options)

    spots = options.spot
    targets: list[float | None] = (
        [None] if fixed_horizon else list(options.targets)
    )
    try:
        runs, unavailable = campaign(solver, spots, options, targets)
    except RuntimeError as runtime_error:
        print(str(runtime_error), file=sys.stderr)
        return 1
    if not runs:
        print("no method could run the selected spots", file=sys.stderr)
        return 1
    if fixed_horizon:
        for run in runs:
            last = (run.get("checkpoints") or [{}])[-1]
            if (
                not run.get("complete")
                or int(last.get("iteration", 0)) != options.iterations
            ):
                print(
                    "fixed-horizon run did not produce a final checkpoint at "
                    "the horizon",
                    file=sys.stderr,
                )
                return 1

    document = build_document(options, spots, runs, unavailable, fixed_horizon)
    if options.omit_checkpoints:
        # The summary and the diagnostics were computed from the full
        # histories; only the written copy drops them.
        for run in document["runs"]:
            run.pop("checkpoints", None)
    with open(output, "w", encoding="utf-8") as output_file:
        json.dump(document, output_file, indent=2, sort_keys=True)
        output_file.write("\n")

    print(
        render_fixed_markdown(
            document["summary"], spots,
            document["paired_seed_uncertainty"],
        )
        if fixed_horizon
        else render_markdown(document["summary"], spots, options.targets)
    )
    print(f"wrote {output}")
    diagnostics = document["diagnostics"]
    if diagnostics["methods_are_inert"]:
        print(
            "error: every method produced the same measurement; this driver "
            "applied a single update rule, so the rows above are not an "
            "algorithm comparison",
            file=sys.stderr,
        )
    if diagnostics["seeds_are_inert"]:
        print(
            "error: every seed measured the same exploitability on a sampled "
            "range; --seed did not reach the range sample, so the per-seed "
            "spread is not a distribution",
            file=sys.stderr,
        )
    if diagnostics["stalled_runs"]:
        worst = max(
            diagnostics["stalled_runs"],
            key=lambda run: run["overhead_seconds"],
        )
        print(
            f"error: {len(diagnostics['stalled_runs'])} run(s) took more wall "
            f"clock than the solver reported for itself (worst: "
            f"{worst['spot']}/{worst['method']} seed {worst['seed']} target "
            f"{worst['target_mbb']}, {worst['overhead_seconds']:.3f} s "
            "outside the solver); the machine stalled mid-run, so those "
            "crossing times are not method measurements",
            file=sys.stderr,
        )
    if (
        diagnostics["methods_are_inert"]
        or diagnostics["seeds_are_inert"]
        or diagnostics["stalled_runs"]
    ):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
