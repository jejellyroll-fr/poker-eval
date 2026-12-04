#!/usr/bin/env python3
"""Run the bounded, paired PLO4 flop-lead campaign for issue #447.

This is an orchestration/reporting adapter over run_benchmarks.py and the
product solver. It does not duplicate solver or poker-rule logic. The checked
in trees are intentionally small structural fixtures; emitted results remain
exploratory until richer continuations and the independent oracles in #447 are
available.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
from typing import Any

from paired_tree_validation import validate_manifest_pairs


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "issue447_paired_cases.json"
RUNNER = Path(__file__).with_name("run_benchmarks.py")
SEEDS = (20261204, 20261205, 20261206)
TREE_NODE_IDS = {
    "co_limp": 0,
    "btn_iso_node": 3,
    "co_facing_iso": 5,
    "co_flop_after_limp_iso_call": 8,
}
ACTION_RE = re.compile(r"([^,=]+)=([^,]+)")
COMBO_PAIR_RE = re.compile(r"^([a-zA-Z0-9_-]+)=([^:]+):([^:]+)$")
CARD_RE = re.compile(r"[2-9TJQKA][cdhs]")
EV_RE = re.compile(r"([^,=]+)=(-?[0-9.]+)\+/-([0-9.]+)\[n=(\d+)\]")


def tree_hashes(pair: dict[str, Any], cases: list[dict[str, Any]]) -> dict[str, str]:
    by_id = {case["id"]: case for case in cases}
    baseline = by_id[pair["baseline_case"]]
    intervention = by_id[pair["intervention_case"]]
    hashes = {}
    for label, case in (("baseline", baseline), ("intervention", intervention)):
        tree_bytes = (ROOT / case["tree"]).read_bytes()
        hashes[label] = hashlib.sha256(tree_bytes).hexdigest()
    return hashes


def parse_combo_pair(value: str) -> tuple[str, str, str]:
    match = COMBO_PAIR_RE.fullmatch(value)
    if not match:
        raise ValueError("combo pair must use id=CO_COMBO:BTN_COMBO")
    pair_id, co_combo, btn_combo = match.groups()
    if len(co_combo) != 8 or len(btn_combo) != 8:
        raise ValueError("each PLO4 combo must contain exactly four cards")
    co_cards = [co_combo[index:index + 2] for index in range(0, 8, 2)]
    btn_cards = [btn_combo[index:index + 2] for index in range(0, 8, 2)]
    if any(not CARD_RE.fullmatch(card) for card in co_cards + btn_cards):
        raise ValueError("combo cards must use rank+suit notation, e.g. As")
    if len(set(co_cards)) != 4 or len(set(btn_cards)) != 4:
        raise ValueError("a combo cannot contain a card more than once")
    if set(co_cards).intersection(btn_cards):
        raise ValueError("CO and BTN combos must be card-compatible")
    return pair_id, co_combo, btn_combo


def build_manifest(iterations: int, ev_samples: int, br_samples: int,
                   combo_pairs: list[tuple[str, str, str]]) -> dict[str, Any]:
    base = json.loads(FIXTURE.read_text(encoding="utf-8"))
    defaults = dict(base.get("defaults", {}))
    defaults.update({
        "players": 2,
        "ranges": list(combo_pairs[0][1:]),
        "iterations": iterations,
        "showdown_samples": 16,
        "br_samples": br_samples,
        "ev_samples": ev_samples,
        "exploitability_interval": iterations,
        "algorithm": "external-mccfr",
        "backend": "cpu_ref",
        "precision": "f64",
        "threads": 1,
        "max_ram_mb": 512,
        "desc_limit_mb": 128,
        "report_rows": 0,
    })
    source_cases = {case["id"]: case for case in base["cases"]}
    source_pairs = base["paired_tree_controls"]
    cases = []
    pairs = []
    for pair_id, co_combo, btn_combo in combo_pairs:
        for seed in SEEDS:
            suffix = f"{pair_id}_seed{seed}"
            for pair in source_pairs:
                old_baseline = source_cases[pair["baseline_case"]]
                old_intervention = source_cases[pair["intervention_case"]]
                baseline = dict(old_baseline)
                intervention = dict(old_intervention)
                baseline.update({
                    "id": f"{baseline['id']}_{suffix}",
                    "tags": ["issue447-campaign", f"combo-{pair_id}"],
                    "ranges": [co_combo, btn_combo],
                    "seed": seed,
                })
                intervention.update({
                    "id": f"{intervention['id']}_{suffix}",
                    "tags": ["issue447-campaign", f"combo-{pair_id}"],
                    "ranges": [co_combo, btn_combo],
                    "seed": seed,
                })
                cases.extend((baseline, intervention))
                paired = dict(pair)
                paired.update({
                    "id": f"{pair['id']}_{suffix}",
                    "baseline_case": baseline["id"],
                    "intervention_case": intervention["id"],
                    "combo_pair_id": pair_id,
                })
                pairs.append(paired)
    manifest = {
        "schema": base["schema"],
        "description": (
            "Bounded exploratory PLO4 paired flop-lead campaign; three fixed "
            "independent seeds, one concrete combo per player, and the checked "
            "in simplified tree fixtures."
        ),
        "defaults": defaults,
        "cases": cases,
        "paired_tree_controls": pairs,
    }
    validate_manifest_pairs(manifest, ROOT)
    return manifest


def parse_assignments(text: str, pattern: re.Pattern[str], *, ev: bool = False) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for match in pattern.finditer(text):
        action = match.group(1).strip()
        if ev:
            parsed[action] = {
                "mean_bb": float(match.group(2)),
                "standard_error_bb": float(match.group(3)),
                "samples": int(match.group(4)),
            }
        else:
            value = match.group(2).strip()
            if value.endswith("%"):
                try:
                    parsed[action] = float(value[:-1]) / 100.0
                except ValueError:
                    pass
    return parsed


def parse_decisions(stdout: str) -> list[dict[str, Any]]:
    decisions: list[dict[str, Any]] = []
    lines = stdout.splitlines()
    for index, line in enumerate(lines):
        fields = line.split("\t")
        if len(fields) != 6 or not fields[0] or fields[0] == "ev_update":
            continue
        try:
            node_index = int(fields[1])
        except ValueError:
            continue
        if node_index not in TREE_NODE_IDS.values():
            continue
        ev_values: dict[str, Any] = {}
        if index + 1 < len(lines) and lines[index + 1].startswith("ev_update\t"):
            ev_fields = lines[index + 1].split("\t", 4)
            if len(ev_fields) == 5:
                ev_values = parse_assignments(ev_fields[4], EV_RE, ev=True)
        decisions.append({
            "hand": fields[0],
            "node_index": node_index,
            "actor": fields[2],
            "board": fields[5],
            "action_probability": parse_assignments(fields[3], ACTION_RE),
            "conditional_action_ev": ev_values,
        })
    return decisions


def representative_probability(rows: list[dict[str, Any]], node_index: int,
                               action_predicate) -> float | None:
    values = [
        row["action_probability"][action]
        for row in rows if row["node_index"] == node_index
        for action in row["action_probability"] if action_predicate(action)
    ]
    return sum(values) / len(values) if values else None


def path_frequencies(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    p_limp = representative_probability(
        rows, TREE_NODE_IDS["co_limp"], lambda action: action.casefold() == "call"
    )
    p_iso = representative_probability(
        rows, TREE_NODE_IDS["btn_iso_node"],
        lambda action: action.casefold().startswith("raise "),
    )
    p_fold = representative_probability(
        rows, TREE_NODE_IDS["co_facing_iso"],
        lambda action: action.casefold() == "fold",
    )
    joint = (
        p_limp * p_iso * p_fold
        if p_limp is not None and p_iso is not None and p_fold is not None
        else None
    )
    fold_reach = p_limp is not None and p_iso is not None and p_limp * p_iso > 0.0
    iso_reach = p_limp is not None and p_limp > 0.0
    return {
        "p_co_limp": p_limp,
        "p_btn_iso_given_limp": p_iso if iso_reach else None,
        "p_co_fold_given_limp_iso": p_fold if fold_reach else None,
        "p_co_fold_at_iso_node_unweighted": p_fold,
        "p_reach_limp_iso_node": p_limp * p_iso if p_limp is not None and p_iso is not None else None,
        "p_joint_limp_iso_fold_root": joint,
    }


def summarize_fold_deltas(
    paired_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, int], list[float]] = {}
    undefined: dict[tuple[str, int], int] = {}
    for row in paired_results:
        key = (row["combo_pair_id"], row["effective_stack_bb"])
        delta = row["intervention_minus_baseline"][
            "p_co_fold_given_limp_iso"
        ]
        if delta is None:
            undefined[key] = undefined.get(key, 0) + 1
        else:
            grouped.setdefault(key, []).append(delta)
    summary = []
    for key in sorted(set(grouped) | set(undefined)):
        combo_pair_id, stack_bb = key
        values = grouped.get(key, [])
        summary.append({
            "combo_pair_id": combo_pair_id,
            "effective_stack_bb": stack_bb,
            "seed_count_with_defined_fold_path": len(values),
            "undefined_fold_path_seed_count": undefined.get(key, 0),
            "mean_fold_probability_delta": (
                statistics.mean(values) if values else None
            ),
            "between_seed_sample_sd": (
                statistics.stdev(values) if len(values) > 1 else None
            ),
            "min_fold_probability_delta": min(values) if values else None,
            "max_fold_probability_delta": max(values) if values else None,
            "summary_scope": "descriptive across fixed seeds; not a confidence interval",
        })
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=5000)
    parser.add_argument("--ev-samples", type=int, default=128)
    parser.add_argument("--br-samples", type=int, default=128)
    parser.add_argument("--range0", default="AsAhKdQd",
                        help="explicit CO PLO4 combo for this exploratory fixture")
    parser.add_argument("--range1", default="KsKhJcTc",
                        help="explicit BTN PLO4 combo for this exploratory fixture")
    parser.add_argument(
        "--combo-pair", action="append", default=[],
        metavar="ID=CO_COMBO:BTN_COMBO",
        help="add a disjoint, explicitly selected PLO4 combo pair; repeatable",
    )
    args = parser.parse_args()
    if min(args.iterations, args.ev_samples, args.br_samples) <= 0:
        parser.error("iterations, EV samples and BR samples must be positive")

    out_dir = args.output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "issue447-campaign-manifest.json"
    try:
        combo_pairs = [parse_combo_pair(
            f"selected={args.range0}:{args.range1}"
        )]
        combo_pairs.extend(parse_combo_pair(value) for value in args.combo_pair)
    except ValueError as exc:
        parser.error(str(exc))
    if len({pair[0] for pair in combo_pairs}) != len(combo_pairs):
        parser.error("combo pair IDs must be unique")
    manifest = build_manifest(args.iterations, args.ev_samples, args.br_samples,
                              combo_pairs)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    runner_command = [
        sys.executable, str(RUNNER),
        "--manifest", str(manifest_path),
        "--suite", "issue447-campaign",
        "--solver", str(args.solver.resolve()),
        "--output-dir", str(out_dir / "runs"),
        "--strict",
    ]
    completed = subprocess.run(runner_command, cwd=ROOT, check=False)
    if completed.returncode != 0:
        return completed.returncode

    summary_path = out_dir / "runs" / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary_results = summary.get("results", [])
    by_id: dict[str, dict[str, Any]] = {}
    for item in summary_results:
        case_id = item["case"]
        result_path = out_dir / "runs" / case_id / "run-1" / "benchmark.json"
        by_id[case_id] = json.loads(result_path.read_text(encoding="utf-8"))
    paired_results = []
    for pair in manifest["paired_tree_controls"]:
        baseline = by_id[pair["baseline_case"]]
        intervention = by_id[pair["intervention_case"]]
        for label, result in (("baseline", baseline), ("intervention", intervention)):
            stdout = (out_dir / "runs" / result["process"]["stdout"]).read_text(
                encoding="utf-8"
            )
            result["decision_rows"] = parse_decisions(stdout)
            result["decision_rows_file"] = f"runs/{result['case']['id']}.json"
            (out_dir / result["decision_rows_file"]).write_text(
                json.dumps(result["decision_rows"], indent=2, sort_keys=True) + "\n"
            )
        baseline_frequencies = path_frequencies(baseline["decision_rows"])
        intervention_frequencies = path_frequencies(intervention["decision_rows"])
        frequency_delta = {
            key: (
                intervention_frequencies[key] - baseline_frequencies[key]
                if intervention_frequencies[key] is not None
                and baseline_frequencies[key] is not None
                else None
            )
            for key in baseline_frequencies
        }
        paired_results.append({
            "pair_id": pair["id"],
            "combo_pair_id": pair["combo_pair_id"],
            "effective_stack_bb": baseline["case"]["effective_stack_bb"],
            "seed": baseline["case"]["seed"],
            "baseline_case": baseline["case"]["id"],
            "intervention_case": intervention["case"]["id"],
            "baseline_metrics": baseline["benchmark"]["metrics"],
            "intervention_metrics": intervention["benchmark"]["metrics"],
            "baseline_frequencies": baseline_frequencies,
            "intervention_frequencies": intervention_frequencies,
            "intervention_minus_baseline": frequency_delta,
            "baseline_decision_rows_file": baseline["decision_rows_file"],
            "intervention_decision_rows_file": intervention["decision_rows_file"],
            "tree_hashes": tree_hashes(pair, manifest["cases"]),
        })
    report = {
        "schema": "pe-issue447-campaign-report/v1",
        "campaign_metadata": {
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "repository_revision": subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
                capture_output=True, text=True,
            ).stdout.strip(),
            "solver_sha256": hashlib.sha256(args.solver.resolve().read_bytes()).hexdigest(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "python": platform.python_version(),
        },
        "scope": {
            "game": "heads-up PLO4 chip EV, zero rake, fixed tree",
            "combo_pairs": [
                {"id": pair_id, "co": co_combo, "btn": btn_combo}
                for pair_id, co_combo, btn_combo in combo_pairs
            ],
            "range_selection": (
                "explicitly selected disjoint combo pairs; each pair is a "
                "separate stratum, not a population-weighted estimate or "
                "preregistered holdout"
            ),
            "stacks_bb": [20, 30, 40],
            "seeds": list(SEEDS),
            "algorithm": "external-mccfr",
            "backend": "cpu_ref",
            "threads": 1,
            "iterations_per_case": args.iterations,
            "br_samples_requested": args.br_samples,
            "ev_samples_per_action": args.ev_samples,
            "action_ev_convention": (
                "conditional rollout terminal_value after forcing an action, "
                "then following the solver's frozen average policy; values "
                "retain prior contributions (the root fold is -0.5 BB), "
                "so they are not node-incremental and fold is not normalized to zero"
            ),
            "continuation_scope": "simplified checked-in tree fixtures",
            "certificate_status": "exploratory empirical estimates; not certified",
            "limitations": [
                "One concrete combo per player per run; no range/feature-class population estimate.",
                "The fixture terminates at the simplified declared tree, not a full postflop game.",
                "A zero-probability path is reported as undefined at the downstream conditional decision; its node-local mix is retained separately and is not interpreted as indifference.",
                "BR values are sampled empirical estimates, not deterministic Nash bounds.",
                "No common larger-game strategy lift or independent oracle comparison is performed.",
            ],
        },
        "paired_results": paired_results,
        "fold_delta_summary_by_combo_and_stack": summarize_fold_deltas(
            paired_results
        ),
    }
    report_path = out_dir / "issue447-campaign-report.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    markdown = [
        "# Issue #447 bounded campaign",
        "",
        "Results are exploratory, empirical estimates from the fixed concrete-combo fixture.",
        "They are not deterministic Nash bounds, full-game certificates, population-weighted results, or vendor comparisons.",
        "",
        "| Combo pair | Stack (BB) | Seed | CO limp | BTN iso given limp | CO fold given limp+iso | Joint root limp/iso/fold | Δ conditional fold (lead − no lead) |",
        "|:---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in paired_results:
        baseline_rates = row["baseline_frequencies"]
        intervention_rates = row["intervention_frequencies"]
        delta = row["intervention_minus_baseline"]["p_co_fold_given_limp_iso"]
        show = lambda value: "n/a" if value is None else f"{value:.3g}"
        markdown.append(
            f"| {row['combo_pair_id']} | {row['effective_stack_bb']} | {row['seed']} | "
            f"{show(baseline_rates['p_co_limp'])} → {show(intervention_rates['p_co_limp'])} | "
            f"{show(baseline_rates['p_btn_iso_given_limp'])} → {show(intervention_rates['p_btn_iso_given_limp'])} | "
            f"{show(baseline_rates['p_co_fold_given_limp_iso'])} → {show(intervention_rates['p_co_fold_given_limp_iso'])} | "
            f"{show(baseline_rates['p_joint_limp_iso_fold_root'])} → {show(intervention_rates['p_joint_limp_iso_fold_root'])} | "
            f"{show(delta)} |"
        )
    markdown.extend([
        "",
        "## Across-seed fold-frequency deltas",
        "",
        "Descriptive summaries keep combo strata and effective stacks separate. "
        "The sample SD is variation across fixed seeds, not a confidence interval.",
        "",
        "| Combo pair | Stack (BB) | Defined seeds | Undefined path seeds | Mean Δ fold | Between-seed sample SD |",
        "|:---|---:|---:|---:|---:|---:|",
    ])
    for row in report["fold_delta_summary_by_combo_and_stack"]:
        delta_mean = row["mean_fold_probability_delta"]
        delta_sd = row["between_seed_sample_sd"]
        show = lambda value: "n/a" if value is None else f"{value:.3g}"
        markdown.append(
            f"| {row['combo_pair_id']} | {row['effective_stack_bb']} | "
            f"{row['seed_count_with_defined_fold_path']} | "
            f"{row['undefined_fold_path_seed_count']} | "
            f"{show(delta_mean)} | {show(delta_sd)} |"
        )
    markdown.extend([
        "",
        "Each arrow is no-lead → lead. Per-decision strategy probabilities and action EV means/standard errors/sample counts are in the JSON decision-row files under `runs/`. The joint path probability is the product of the three conditional policy probabilities for this one fixed combo pair.",
        "",
        "Campaign metadata and sampled BR metrics are in `issue447-campaign-report.json`; per-run solver logs and raw reports are under `runs/`.",
    ])
    (out_dir / "issue447-campaign-report.md").write_text("\n".join(markdown) + "\n")
    print(f"Campaign report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
