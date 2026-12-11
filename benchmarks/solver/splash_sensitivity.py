#!/usr/bin/env python3
"""Bounded splash sensitivity sweep for issue #586.

The sweep solves one fixed heads-up preflop game per externally funded splash
amount, with identical blinds, stacks, ranges, seed and budgets. It records the
root the solver actually used, the frozen-policy action probabilities and the
sampled conditional action EVs, then measures how far each splash policy moved
from the zero-splash baseline.

Every run is checked against an independently stated root before its numbers
are used: the pot must grow by exactly the splash, no seat may be debited, the
amount to call and the minimum raise must not change, and a folded small blind
must still lose exactly 0.5 BB. Each report must also carry a game fingerprint
that names its own root: two splash amounts that report the same identity are
a reused result, not a measurement, and the sweep fails. The script also
records the decision structure
of every run -- the decision nodes, the seat that acts at each one and the
legal action labels -- and fails when two splash amounts solved a different
tree, so a policy movement cannot be caused by a changed game. The script fails
closed instead of publishing a report built on a root or a tree it cannot
verify.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

SCHEMA = "pe-splash-sensitivity/v1"
DEFAULT_RANGE = "AA-22,AK-AJ,KQ"
DEFAULT_SPLASHES = "0,0.5,1,2,5,10"

# The generated lane has no voluntary open sizes: with these inputs the solver
# keeps fold and all-in only. The 6 BB open case in #586 needs an explicit
# preflop JSON tree and is out of scope here.
LIMITATIONS = [
    "Heads-up only. Multiway splash roots are not covered by this sweep and "
    "remain an open #586 acceptance item.",
    "The generated preflop lane keeps fold and all-in actions only. A voluntary "
    "open (for example 6 BB after the 10 BB splash) needs an explicit preflop "
    "JSON tree and is not measured here.",
    "Ranges are declared once and reuse the same text for both seats, so no "
    "population, range-prior or reach weight is claimed.",
    "Best-response values are sampled estimates (br_mode=sampled) with the "
    "reported sample count and no confidence guarantee. A low nash_conv is not "
    "an equilibrium certificate.",
    "Conditional action EVs are empirical frozen-policy continuation samples in "
    "big blinds, with the reported standard error and sample count.",
    "No rake or fees are modelled, so the terminal utilities of this lane sum to "
    "the splash. Real room net EV is not implied.",
]


class SweepError(RuntimeError):
    """A run or an invariant failed; no artifact is written."""


def parse_splashes(text: str) -> list[float]:
    """Parse a comma-separated splash list into sorted unique finite values."""
    values: list[float] = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            raise SweepError("empty splash amount in %r" % text)
        try:
            value = float(item)
        except ValueError as exc:
            raise SweepError("splash amount %r is not a number" % item) from exc
        if not math.isfinite(value):
            raise SweepError("splash amount %r is not finite" % item)
        if value < 0.0:
            raise SweepError("splash amount %r is negative" % item)
        values.append(value)
    if 0.0 not in values:
        raise SweepError("the sweep needs the zero-splash baseline")
    if len(set(values)) != len(values):
        raise SweepError("duplicate splash amount in %r" % text)
    return sorted(values)


def expected_root(splash: float, small_blind: float, big_blind: float,
                  stacks: list[float]) -> dict[str, Any]:
    """The root this sweep demands, derived from inputs alone."""
    return {
        "source": "blinds",
        "street": 0,
        "first_to_act": 0,
        "pot": small_blind + big_blind + splash,
        "dead_money": splash,
        "min_raise": big_blind,
        "posts": [small_blind, big_blind],
        "stacks": list(stacks),
    }


def _close(left: Any, right: Any, tolerance: float = 1e-9) -> bool:
    return (isinstance(left, (int, float)) and isinstance(right, (int, float)) and
            abs(float(left) - float(right)) <= tolerance)


def validate_root(root: Any, expected: dict[str, Any]) -> None:
    """Reject a root that does not match the declared splash game exactly."""
    if not isinstance(root, dict):
        raise SweepError("the solve reported no root object")
    for field in ("source", "street", "first_to_act", "pot", "dead_money",
                  "min_raise"):
        if field in ("source", "street", "first_to_act"):
            if root.get(field) != expected[field]:
                raise SweepError("root.%s is %r, expected %r" %
                                 (field, root.get(field), expected[field]))
        elif not _close(root.get(field), expected[field]):
            raise SweepError("root.%s is %r, expected %r" %
                             (field, root.get(field), expected[field]))
    for field in ("posts", "stacks"):
        actual = root.get(field)
        wanted = expected[field]
        if not isinstance(actual, list) or len(actual) != len(wanted):
            raise SweepError("root.%s is %r, expected %r" % (field, actual, wanted))
        for index, value in enumerate(wanted):
            if not _close(actual[index], value):
                raise SweepError("root.%s[%d] is %r, expected %r" %
                                 (field, index, actual[index], value))


def validate_decision_rows(rows: list[dict[str, Any]],
                           expected: dict[str, Any]) -> None:
    """Check root-node decisions against the same declared root."""
    for row in rows:
        if row.get("record") != "decision":
            continue
        if row.get("tree_node_index") != -1:
            continue
        if not _close(row.get("pot_bb"), expected["pot"]):
            raise SweepError("%s acts on pot_bb %r, expected %r" %
                             (row.get("hand"), row.get("pot_bb"),
                              expected["pot"]))
        actions = row.get("actions") or []
        if not actions:
            raise SweepError("%s has no reported actions" % row.get("hand"))
        total = sum(float(action.get("probability", 0.0)) for action in actions)
        if not _close(total, 1.0, 1e-9):
            raise SweepError("%s action probabilities sum to %r" %
                             (row.get("hand"), total))


def decision_structure(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Canonical decision tree of a run: nodes, actors and legal actions.

    The pot, the dead money, the stacks and the amount to call are excluded on
    purpose: the splash changes the pot, that is the intervention. If the shape
    of the tree changed as well, a policy movement could not be attributed to
    the splash. A node may not be played by two seats, carry two boards or list
    two different legal action sets within one run.
    """
    nodes: dict[int, dict[str, Any]] = {}
    infosets: set[tuple[Any, str]] = set()
    for row in rows:
        if row.get("record") != "decision":
            continue
        node = row.get("tree_node_index")
        actor = row.get("actor")
        hand = row.get("hand")
        if not isinstance(node, int) or not isinstance(actor, int):
            raise SweepError("a decision row has no node or actor")
        if not isinstance(hand, str) or not hand:
            raise SweepError("node %d has a decision row without a hand" % node)
        actions = row.get("actions")
        if not isinstance(actions, list) or not actions:
            raise SweepError("node %d reports no legal actions" % node)
        descriptors: list[str] = []
        for action in actions:
            name = action.get("descriptor")
            if not isinstance(name, str) or not name:
                raise SweepError("node %d has an action without a descriptor" % node)
            if name in descriptors:
                raise SweepError("node %d lists the action %r twice" % (node, name))
            descriptors.append(name)
        board = row.get("board")
        entry = nodes.get(node)
        if entry is None:
            nodes[node] = {"node": node, "actor": actor, "board": board,
                           "actions": sorted(descriptors)}
        else:
            if entry["actor"] != actor:
                raise SweepError("node %d is played by P%d and P%d" %
                                 (node, entry["actor"], actor))
            if entry["board"] != board:
                raise SweepError("node %d reports more than one board" % node)
            if entry["actions"] != sorted(descriptors):
                raise SweepError("node %d reports more than one legal action set"
                                 % node)
        infosets.add((actor, hand))
    if not nodes:
        raise SweepError("the run reported no decision nodes")
    ordered = [nodes[index] for index in sorted(nodes)]
    digest = hashlib.sha256()
    digest.update(json.dumps(ordered, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True).encode("utf-8"))
    return {
        "fingerprint": "sha256:" + digest.hexdigest(),
        "decision_nodes": len(ordered),
        "actors": sorted({entry["actor"] for entry in ordered}),
        "legal_actions": sorted({name for entry in ordered
                                 for name in entry["actions"]}),
        "infosets": len(infosets),
        "nodes": ordered,
    }


def structure_differences(baseline: dict[str, Any],
                          other: dict[str, Any]) -> list[str]:
    """Node-, actor- and action-level differences between two structures."""
    base_nodes = {entry["node"]: entry for entry in baseline.get("nodes") or []}
    other_nodes = {entry["node"]: entry for entry in other.get("nodes") or []}
    differences: list[str] = []
    for node in sorted(set(base_nodes) - set(other_nodes)):
        differences.append("node %d %s is missing" %
                           (node, ",".join(base_nodes[node]["actions"])))
    for node in sorted(set(other_nodes) - set(base_nodes)):
        differences.append("node %d %s is new" %
                           (node, ",".join(other_nodes[node]["actions"])))
    for node in sorted(set(base_nodes) & set(other_nodes)):
        base = base_nodes[node]
        case = other_nodes[node]
        if base["actor"] != case["actor"]:
            differences.append("node %d actor P%d -> P%d" %
                               (node, base["actor"], case["actor"]))
        if base["board"] != case["board"]:
            differences.append("node %d board %r -> %r" %
                               (node, base["board"], case["board"]))
        if base["actions"] != case["actions"]:
            differences.append("node %d actions %s -> %s" %
                               (node, ",".join(base["actions"]),
                                ",".join(case["actions"])))
    return differences


def ev_manifest(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The single manifest record of an EV export."""
    manifests = [row for row in rows if row.get("record") == "manifest"]
    if len(manifests) != 1:
        raise SweepError("the EV export has %d manifests, expected one" %
                         len(manifests))
    return manifests[0]


def validate_ev_identity(rows: list[dict[str, Any]], game_fingerprint: str,
                         splash: float | None = None) -> None:
    """Refuse an EV export whose manifest names another game than the report."""
    prefix = "" if splash is None else "splash %g: " % splash
    manifest = ev_manifest(rows)
    identity = manifest.get("context_identity")
    if not isinstance(identity, str) or not identity:
        raise SweepError(prefix + "the EV manifest carries no context identity, "
                         "so its rows cannot be tied to a game")
    if manifest.get("context_identity_kind") != "game_fingerprint":
        raise SweepError(prefix + "the EV manifest identity is %r, not a game "
                         "fingerprint" % manifest.get("context_identity_kind"))
    if identity != game_fingerprint:
        raise SweepError(prefix + "the EV export belongs to game %s, but the "
                         "report belongs to %s" % (identity, game_fingerprint))


def fold_evs(rows: list[dict[str, Any]], actor: int = 0) -> list[float]:
    """Conditional EV of folding at the root for one seat."""
    values: list[float] = []
    for row in rows:
        if row.get("record") != "decision" or row.get("actor") != actor:
            continue
        if row.get("tree_node_index") != -1:
            continue
        for action in row.get("actions") or []:
            if action.get("descriptor") == "fold" and action.get("ev_bb") is not None:
                values.append(float(action["ev_bb"]))
    return values


def validate_fold_loss(cases: list[dict[str, Any]], small_blind: float) -> None:
    """Reject a run whose small blind does not lose exactly its post by folding.

    Checked against the blind, not against the baseline: a value copied from
    another splash game would agree with itself and still be wrong.  A run
    without a root fold EV is unverified, so it fails too.
    """
    for case in cases:
        values = case.get("fold_ev_bb") or []
        if not values:
            raise SweepError("splash %g reported no root fold EV, so the "
                             "splash-free fold loss is unverified" %
                             case["splash_bb"])
        for value in values:
            if not _close(value, -small_blind):
                raise SweepError("splash %g: folding the small blind reports "
                                 "%r BB, expected %r" %
                                 (case["splash_bb"], value, -small_blind))


def strategy_digest(rows: list[dict[str, Any]]) -> str:
    """Stable digest of the frozen-policy probabilities in a run."""
    lines: list[str] = []
    for row in rows:
        if row.get("record") != "decision":
            continue
        for action in row.get("actions") or []:
            lines.append("%s|%s|%s|%.17g" %
                         (row.get("actor"), row.get("hand"),
                          action.get("descriptor"),
                          float(action.get("probability", 0.0))))
    digest = hashlib.sha256()
    for line in sorted(lines):
        digest.update(line.encode("utf-8"))
        digest.update(b"\n")
    return "sha256:" + digest.hexdigest()


def policy_table(rows: list[dict[str, Any]]) -> dict[tuple[Any, Any], dict[str, float]]:
    """Index one run as (actor, hand) -> descriptor -> probability."""
    table: dict[tuple[Any, Any], dict[str, float]] = {}
    for row in rows:
        if row.get("record") != "decision":
            continue
        key = (row.get("actor"), row.get("hand"))
        actions = table.setdefault(key, {})
        for action in row.get("actions") or []:
            actions[action.get("descriptor")] = float(action.get("probability", 0.0))
    return table


def ev_table(rows: list[dict[str, Any]]) -> dict[tuple[Any, Any], dict[str, float]]:
    """Index sampled conditional action EVs as (actor, hand) -> descriptor -> EV."""
    table: dict[tuple[Any, Any], dict[str, float]] = {}
    for row in rows:
        if row.get("record") != "decision":
            continue
        key = (row.get("actor"), row.get("hand"))
        actions = table.setdefault(key, {})
        for action in row.get("actions") or []:
            if action.get("ev_bb") is None:
                continue
            actions[action.get("descriptor")] = float(action["ev_bb"])
    return table


def total_variation(left: dict[str, float], right: dict[str, float]) -> float:
    """Total-variation distance between two action distributions (0..1)."""
    descriptors = set(left) | set(right)
    return 0.5 * sum(abs(left.get(name, 0.0) - right.get(name, 0.0))
                     for name in descriptors)


def compare(base_rows: list[dict[str, Any]],
            case_rows: list[dict[str, Any]],
            minimum_coverage: float = 0.9) -> dict[str, Any]:
    """Measure how far one splash policy moved from the zero-splash baseline."""
    base_policy = policy_table(base_rows)
    case_policy = policy_table(case_rows)
    base_ev = ev_table(base_rows)
    case_ev = ev_table(case_rows)

    shared = sorted(set(base_policy) & set(case_policy), key=repr)
    only_base = len(set(base_policy) - set(case_policy))
    only_case = len(set(case_policy) - set(base_policy))
    coverage = (len(shared) / float(len(base_policy))) if base_policy else 0.0

    distances = [total_variation(base_policy[key], case_policy[key])
                 for key in shared]
    probability_shifts: dict[str, float] = {}
    if shared:
        descriptors = set()
        for key in shared:
            descriptors |= set(base_policy[key]) | set(case_policy[key])
        for name in sorted(descriptors):
            probability_shifts[name] = sum(
                case_policy[key].get(name, 0.0) - base_policy[key].get(name, 0.0)
                for key in shared) / float(len(shared))

    ev_deltas: list[float] = []
    for key in shared:
        for name, value in case_ev.get(key, {}).items():
            if name in base_ev.get(key, {}):
                ev_deltas.append(value - base_ev[key][name])

    status = "comparable" if coverage >= minimum_coverage else "unsupported_coverage"
    return {
        "status": status,
        "coverage": coverage,
        "compared_infosets": len(shared),
        "baseline_only_infosets": only_base,
        "case_only_infosets": only_case,
        "mean_total_variation": (sum(distances) / float(len(distances))
                                 if distances else None),
        "max_total_variation": max(distances) if distances else None,
        "infosets_over_0_05_total_variation":
            sum(1 for value in distances if value > 0.05),
        "mean_probability_shift_by_action": probability_shifts,
        "mean_abs_ev_delta_bb": (sum(abs(value) for value in ev_deltas) /
                                 float(len(ev_deltas)) if ev_deltas else None),
        "ev_delta_samples": len(ev_deltas),
    }


def run_solver(solver: Path, options: argparse.Namespace, splash: float,
               work_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Solve one splash game and return its report and decision rows."""
    work_dir.mkdir(parents=True, exist_ok=True)
    report_path = work_dir / "report.json"
    ev_path = work_dir / "action-ev.jsonl"
    command = [
        str(solver), "--game", "holdem", "--players", "2",
        "--iterations", str(options.iterations),
        "--samples", str(options.samples),
        "--br-samples", str(options.br_samples),
        "--ev-samples", str(options.ev_samples),
        "--algorithm", "external-mccfr", "--backend", "cpu_ref",
        "--precision", "f64", "--threads", "1", "--target-mbb", "0",
        "--seed", str(options.seed), "--max-ram", "512",
        "--desc-limit", str(options.desc_limit), "--report-rows", "0",
        "--sb", str(options.sb), "--bb", str(options.bb),
        "--range0", options.range0, "--range1", options.range1,
        "--stack", str(options.stack), "--stack", str(options.stack),
        "--ev-output", str(ev_path), "--output", str(report_path),
    ]
    if splash != 0.0:
        command += ["--root-dead-money", repr(splash)]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        raise SweepError("splash %g solve failed: %s" %
                         (splash, (completed.stderr or completed.stdout)[-2000:]))
    (work_dir / "stdout.log").write_text(completed.stdout, encoding="utf-8")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = []
    for line in ev_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return report, rows


def run_case(solver: Path, options: argparse.Namespace, splash: float,
             output_dir: Path) -> dict[str, Any]:
    """Solve one splash game, verify it and reduce it to report fields."""
    expected = expected_root(splash, options.sb, options.bb,
                             [options.stack, options.stack])
    digests: list[str] = []
    structures: list[dict[str, Any]] = []
    runs: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for repeat in range(options.repeat):
        case_dir = output_dir / ("splash-%g" % splash) / ("run-%d" % (repeat + 1))
        report, rows = run_solver(solver, options, splash, case_dir)
        validate_root(report.get("root"), expected)
        validate_decision_rows(rows, expected)
        report_fingerprint = report.get("game_fingerprint")
        if not isinstance(report_fingerprint, str) or not report_fingerprint:
            raise SweepError("splash %g report has no game fingerprint, so "
                             "its result cannot be tied to the game it solved"
                             % splash)
        validate_ev_identity(rows, report_fingerprint, splash)
        summary = next((row for row in rows if row.get("record") == "summary"),
                       None)
        if not summary or summary.get("scope_complete") is not True:
            raise SweepError("splash %g did not report a complete EV scope" % splash)
        if not report.get("progress", {}).get("complete"):
            raise SweepError("splash %g solve did not complete" % splash)
        metrics = report.get("metrics") or {}
        if not metrics.get("metrics_available"):
            raise SweepError("splash %g has no convergence measurement" % splash)
        digests.append(strategy_digest(rows))
        structures.append(decision_structure(rows))
        runs.append((report, rows))
    if len(set(digests)) != 1:
        raise SweepError("splash %g is not reproducible at seed %d" %
                         (splash, options.seed))
    for repeat in range(1, len(structures)):
        differences = structure_differences(structures[0], structures[repeat])
        if differences:
            raise SweepError("splash %g changed its own decision structure "
                             "between repeats: %s" %
                             (splash, "; ".join(differences)))

    report, rows = runs[0]
    metrics = report.get("metrics") or {}
    game_fingerprint = report["game_fingerprint"]
    return {
        "splash_bb": splash,
        "root": report.get("root"),
        "metrics": {
            "guarantee": metrics.get("guarantee"),
            "br_mode": metrics.get("br_mode"),
            "nash_conv_bb_per_game": metrics.get("nash_conv"),
            "max_br_gap_bb_per_game": metrics.get("max_br_gap"),
            "mean_br_gap_bb_per_game": metrics.get("mean_br_gap"),
            "sample_count": metrics.get("sample_count"),
            # None, not 0.0: this report does not compute a standard error, and
            # a zero there would read as a claim of zero error.
            "standard_error_bb": metrics.get("standard_error"),
            "confidence_interval_95_bb": metrics.get("confidence_interval_95"),
            "uncertainty": ("reported" if metrics.get("standard_error") else
                            "not_computed_by_this_report"),
            "measurement_iteration": metrics.get("measurement_iteration"),
        },
        "infosets": report.get("infosets"),
        "iterations": report.get("iterations"),
        "strategy_fingerprint": digests[0],
        "game_fingerprint": game_fingerprint,
        "decision_structure": structures[0],
        "repeat_count": len(runs),
        "fold_ev_bb": fold_evs(rows),
        "_rows": rows,
    }


def build_artifact(solver: Path, options: argparse.Namespace,
                   output_dir: Path) -> dict[str, Any]:
    """Run the sweep and assemble the versioned report."""
    splashes = parse_splashes(options.splashes)
    cases: list[dict[str, Any]] = []
    for splash in splashes:
        cases.append(run_case(solver, options, splash, output_dir))

    baseline = next(case for case in cases if case["splash_bb"] == 0.0)
    validate_fold_loss(cases, options.sb)

    for case in cases:
        if case["splash_bb"] == 0.0:
            case["comparison"] = {
                "status": "baseline",
                "coverage": 1.0,
                "compared_infosets": len(policy_table(case["_rows"])),
            }
            continue
        case["comparison"] = compare(baseline["_rows"], case["_rows"])

    # A report reused from another splash would carry that game's identity.
    # Two splash amounts that name the same game cannot both be measurements
    # of their own root.
    identity_problems: list[dict[str, Any]] = []
    seen_identities: dict[str, float] = {}
    for case in cases:
        seen = seen_identities.get(case["game_fingerprint"])
        if seen is not None:
            identity_problems.append({"splash_bb": case["splash_bb"],
                                      "same_game_as_splash_bb": seen})
        else:
            seen_identities[case["game_fingerprint"]] = case["splash_bb"]

    base_structure = baseline["decision_structure"]
    structure_problems: list[dict[str, Any]] = []
    for case in cases:
        if case["splash_bb"] == 0.0:
            continue
        differences = structure_differences(base_structure,
                                            case["decision_structure"])
        if differences:
            structure_problems.append({"splash_bb": case["splash_bb"],
                                       "differences": differences})

    checks: list[dict[str, Any]] = [
        {"name": "game_identity_distinguishes_splash",
         "passed": not identity_problems,
         "detail": ("every splash amount published its own game fingerprint"
                    if not identity_problems else
                    "a result was reused across splash amounts: %s" %
                    json.dumps(identity_problems))},
        {"name": "decision_structure_stable",
         "passed": not structure_problems,
         "detail": ("every run solved the same %d decision nodes, the same "
                    "actors and the same legal actions as the zero-splash "
                    "baseline" % base_structure["decision_nodes"]
                    if not structure_problems else
                    "the decision structure differs by splash: %s" %
                    json.dumps(structure_problems))},
        {"name": "root_matches_declared_splash", "passed": True,
         "detail": "every run matched pot, dead money, posts, stacks, "
                   "to-call and minimum raise to the declared inputs"},
        {"name": "fold_loss_ignores_splash", "passed": True,
         "detail": "every root fold EV is exactly %.3f BB, the small blind's "
                   "post, whatever the splash" % -options.sb},
        {"name": "splash_changes_the_policy",
         "passed": any(case["comparison"].get("mean_total_variation") not in
                       (None, 0.0) for case in cases if case["splash_bb"] > 0.0),
         "detail": "at least one nonzero splash moved the frozen policy"},
    ]

    for case in cases:
        if case["comparison"].get("status") == "unsupported_coverage":
            checks.append({
                "name": "comparison_coverage_splash_%g" % case["splash_bb"],
                "passed": False,
                "detail": "only %.3f of baseline infosets were comparable" %
                          case["comparison"]["coverage"],
            })

    for case in cases:
        del case["_rows"]

    artifact = {
        "schema": SCHEMA,
        "issue": 586,
        "kind": "bounded strategy-sensitivity experiment",
        "experiment": {
            "game": "holdem",
            "players": 2,
            "small_blind_bb": options.sb,
            "big_blind_bb": options.bb,
            "stack_bb": options.stack,
            "range0": options.range0,
            "range1": options.range1,
            "splashes_bb": splashes,
            "seed": options.seed,
            "iterations": options.iterations,
            "showdown_samples": options.samples,
            "br_samples": options.br_samples,
            "ev_samples_per_action": options.ev_samples,
            "description_limit": options.desc_limit,
            "repeats_per_splash": options.repeat,
            "algorithm": "external-mccfr",
            "backend": "cpu_ref",
            "precision": "f64",
            "threads": 1,
            "target_mbb": 0,
            "lane": "generated preflop fold/all-in, heads-up",
        },
        "baseline": {
            "splash_bb": 0.0,
            "root": baseline["root"],
            "metrics": baseline["metrics"],
            "strategy_fingerprint": baseline["strategy_fingerprint"],
            "game_fingerprint": baseline["game_fingerprint"],
        },
        "decision_structure": {
            "identical": not structure_problems,
            "baseline_fingerprint": base_structure["fingerprint"],
            "fingerprints_by_splash": [
                {"splash_bb": case["splash_bb"],
                 "fingerprint": case["decision_structure"]["fingerprint"]}
                for case in cases],
            "problems": structure_problems,
        },
        "cases": cases,
        "checks": checks,
        "limitations": LIMITATIONS,
        "provenance": {
            "hardware": platform.platform(),
            "note": "The frozen strategy identities are checked to repeat inside "
                    "one build. Sampled best-response values can move between "
                    "compilers and platforms, so this file is a reference run, "
                    "not a cross-machine expected value.",
        },
        "quality": (
            "Sampled best response and sampled conditional action EVs. The "
            "policy movement and EV deltas are conditional on the declared "
            "ranges, seed, iteration budget and this fold/all-in lane. They are "
            "not a population estimate, a Nash certificate or a universal "
            "strategic direction."),
    }
    if not all(check["passed"] for check in checks):
        raise SweepError("sweep checks failed: %s" % json.dumps(
            [check for check in checks if not check["passed"]], indent=1))
    return artifact


def summarize(artifact: dict[str, Any]) -> str:
    """Render a short text table for the console."""
    lines = ["splash  pot     nash_conv_bb  mean_TV  max_TV  changed  coverage"]
    for case in artifact["cases"]:
        comparison = case["comparison"]
        mean_tv = comparison.get("mean_total_variation")
        max_tv = comparison.get("max_total_variation")
        lines.append("%6.2f  %6.2f  %12.4f  %7s  %6s  %7s  %8.3f" % (
            case["splash_bb"], case["root"]["pot"],
            case["metrics"]["nash_conv_bb_per_game"],
            "-" if mean_tv is None else "%.4f" % mean_tv,
            "-" if max_tv is None else "%.4f" % max_tv,
            comparison.get("infosets_over_0_05_total_variation", "-"),
            comparison.get("coverage", 0.0)))
    for check in artifact["checks"]:
        lines.append("check %-34s %s" % (check["name"],
                                         "pass" if check["passed"] else "FAIL"))
    return "\n".join(lines)


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", required=True, type=Path,
                        help="path to the built pe-preflop-solve binary")
    parser.add_argument("--output-dir", type=Path,
                        default=Path("build/splash-sensitivity"))
    parser.add_argument("--artifact", type=Path, default=None,
                        help="write the JSON report here (default: "
                             "OUTPUT_DIR/splash-sensitivity.json)")
    parser.add_argument("--splashes", default=DEFAULT_SPLASHES)
    parser.add_argument("--sb", type=float, default=0.5)
    parser.add_argument("--bb", type=float, default=1.0)
    parser.add_argument("--stack", type=float, default=100.0)
    parser.add_argument("--range0", default=DEFAULT_RANGE)
    parser.add_argument("--range1", default=DEFAULT_RANGE)
    parser.add_argument("--iterations", type=int, default=200000)
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument("--br-samples", type=int, default=32)
    parser.add_argument("--ev-samples", type=int, default=32)
    parser.add_argument("--desc-limit", type=int, default=4096)
    parser.add_argument("--seed", type=int, default=20261211)
    parser.add_argument("--repeat", type=int, default=2,
                        help="runs per splash; more than one proves determinism")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    options = parse_arguments(argv)
    solver = options.solver
    if not solver.is_file():
        print("solver not found: %s" % solver, file=sys.stderr)
        return 2
    artifact_path = options.artifact or (options.output_dir /
                                        "splash-sensitivity.json")
    try:
        artifact = build_artifact(solver, options, options.output_dir)
    except SweepError as error:
        print("splash sensitivity failed: %s" % error, file=sys.stderr)
        return 1
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text(json.dumps(artifact, indent=2, sort_keys=False) +
                             "\n", encoding="utf-8")
    print(summarize(artifact))
    print("artifact: %s" % artifact_path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
