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
from dataclasses import dataclass
import hashlib
import json
import math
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
RANGE_PAIR_ID_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
CARD_RE = re.compile(r"[2-9TJQKA][cdhs]")
EV_RE = re.compile(r"([^,=]+)=(-?[0-9.]+)\+/-([0-9.]+)\[n=(\d+)\]")


@dataclass(frozen=True)
class WeightedRangePair:
    pair_id: str
    co_expression: str
    btn_expression: str
    co_combos: tuple[tuple[str, float], ...]
    btn_combos: tuple[tuple[str, float], ...]

    @property
    def co_solver_expression(self) -> str:
        return _solver_range_expression(self.co_combos)

    @property
    def btn_solver_expression(self) -> str:
        return _solver_range_expression(self.btn_combos)


def _solver_range_expression(combos: tuple[tuple[str, float], ...]) -> str:
    """Use literal concrete hands and `:weight` in solver inputs."""
    return ",".join(f"{combo}:{weight:g}" for combo, weight in combos)


def _parse_combo(combo: str) -> tuple[str, ...]:
    if len(combo) != 8:
        raise ValueError("each PLO4 combo must contain exactly four cards")
    cards = tuple(combo[index:index + 2] for index in range(0, 8, 2))
    if any(not CARD_RE.fullmatch(card) for card in cards):
        raise ValueError("combo cards must use rank+suit notation, e.g. As")
    if len(set(cards)) != 4:
        raise ValueError("a combo cannot contain a card more than once")
    return cards


def parse_weighted_combo_range(value: str) -> tuple[tuple[str, float], ...]:
    combos: list[tuple[str, float]] = []
    seen: set[tuple[str, ...]] = set()
    for token in value.split(","):
        combo, separator, raw_weight = token.strip().partition(":")
        cards = _parse_combo(combo)
        weight = 1.0
        if separator:
            try:
                weight = float(raw_weight)
            except ValueError as exc:
                raise ValueError(f"invalid combo weight in {token!r}") from exc
        if not math.isfinite(weight) or weight <= 0.0:
            raise ValueError("range combo weights must be finite and positive")
        canonical = tuple(sorted(cards))
        if canonical in seen:
            raise ValueError("a range cannot declare the same combo more than once")
        seen.add(canonical)
        combos.append((combo, weight))
    if not combos:
        raise ValueError("a range must contain at least one concrete combo")
    return tuple(combos)


def parse_weighted_range_pair(value: str) -> WeightedRangePair:
    parts = value.split("=", 2)
    if len(parts) != 3 or not RANGE_PAIR_ID_RE.fullmatch(parts[0]):
        raise ValueError(
            "weighted range pair must use ID=CO_COMBO:WEIGHT,...=BTN_COMBO:WEIGHT,..."
        )
    pair_id, co_expression, btn_expression = parts
    co_combos = parse_weighted_combo_range(co_expression)
    btn_combos = parse_weighted_combo_range(btn_expression)
    return WeightedRangePair(pair_id, co_expression, btn_expression,
                             co_combos, btn_combos)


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
    co_cards = _parse_combo(co_combo)
    btn_cards = _parse_combo(btn_combo)
    if set(co_cards).intersection(btn_cards):
        raise ValueError("CO and BTN combos must be card-compatible")
    return pair_id, co_combo, btn_combo


def build_manifest(iterations: int, ev_samples: int, br_samples: int,
                   combo_pairs: list[tuple[str, str, str] | WeightedRangePair]) -> dict[str, Any]:
    range_pairs: list[WeightedRangePair] = []
    for pair in combo_pairs:
        if isinstance(pair, WeightedRangePair):
            range_pairs.append(pair)
        else:
            pair_id, co_combo, btn_combo = pair
            range_pairs.append(WeightedRangePair(
                pair_id, f"{co_combo}:1", f"{btn_combo}:1",
                ((co_combo, 1.0),), ((btn_combo, 1.0),)))
    if not range_pairs:
        raise ValueError("at least one range pair is required")
    base = json.loads(FIXTURE.read_text(encoding="utf-8"))
    defaults = dict(base.get("defaults", {}))
    defaults.update({
        "players": 2,
        "ranges": [range_pairs[0].co_solver_expression,
                   range_pairs[0].btn_solver_expression],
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
    for range_pair in range_pairs:
        pair_id = range_pair.pair_id
        for seed in SEEDS:
            suffix = f"{pair_id}_seed{seed}"
            for pair in source_pairs:
                old_baseline = source_cases[pair["baseline_case"]]
                old_intervention = source_cases[pair["intervention_case"]]
                baseline = dict(old_baseline)
                intervention = dict(old_intervention)
                baseline.update({
                    "id": f"{baseline['id']}_{suffix}",
                    "tags": ["issue447-campaign", f"range-{pair_id}", f"combo-{pair_id}"],
                    "ranges": [range_pair.co_solver_expression,
                               range_pair.btn_solver_expression],
                    "seed": seed,
                })
                intervention.update({
                    "id": f"{intervention['id']}_{suffix}",
                    "tags": ["issue447-campaign", f"range-{pair_id}", f"combo-{pair_id}"],
                    "ranges": [range_pair.co_solver_expression,
                               range_pair.btn_solver_expression],
                    "seed": seed,
                })
                cases.extend((baseline, intervention))
                paired = dict(pair)
                paired.update({
                    "id": f"{pair['id']}_{suffix}",
                    "baseline_case": baseline["id"],
                    "intervention_case": intervention["id"],
                    "range_pair_id": pair_id,
                    "combo_pair_id": pair_id,
                })
                pairs.append(paired)
    manifest = {
        "schema": base["schema"],
        "description": (
            "Bounded exploratory PLO4 paired flop-lead campaign; three fixed "
            "independent seeds, explicit weighted concrete ranges, and the "
            "checked in simplified tree fixtures."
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


def _decision_combo(hand: str) -> tuple[str, ...] | None:
    cards = tuple(CARD_RE.findall(hand))
    if len(cards) != 4 or len(set(cards)) != 4:
        return None
    return tuple(sorted(cards))


def _action_probability(row: dict[str, Any] | None, predicate) -> float | None:
    if row is None:
        return None
    return sum(
        probability for action, probability in row["action_probability"].items()
        if predicate(action)
    )


def _flop_lead_probability(row: dict[str, Any] | None) -> float | None:
    """Return the declared flop lead mass, refusing unknown action labels."""
    if row is None:
        return None
    actions = row.get("action_probability")
    if not isinstance(actions, dict) or not actions:
        return None
    lead = 0.0
    for action, probability in actions.items():
        normalized = action.strip().casefold()
        if normalized == "check":
            continue
        if (normalized in {"all_in", "all-in"} or
                normalized.startswith(("raise ", "bet ", "raise_", "bet_"))):
            lead += probability
            continue
        return None
    return lead


def decision_ev_diagnostics(row: dict[str, Any] | None) -> dict[str, Any]:
    """Compute an independent point-estimate local loss for one decision row."""
    if row is None:
        return {"status": "decision_row_missing"}
    probabilities = row.get("action_probability")
    action_evs = row.get("conditional_action_ev")
    if not isinstance(probabilities, dict) or not probabilities:
        return {"status": "action_probabilities_unavailable"}
    if not isinstance(action_evs, dict) or not action_evs:
        return {"status": "conditional_action_ev_unavailable"}
    if set(probabilities) != set(action_evs):
        return {"status": "action_semantics_mismatch"}
    if any(not isinstance(value, (int, float)) or not math.isfinite(value) or
           value < 0.0 or value > 1.0 for value in probabilities.values()):
        return {"status": "invalid_action_probabilities"}

    try:
        probability_sum = math.fsum(probabilities.values())
    except OverflowError:
        return {"status": "invalid_action_probabilities"}
    if (not math.isfinite(probability_sum) or probability_sum <= 0.0 or
            abs(probability_sum - 1.0) > 1e-6):
        return {"status": "invalid_action_probabilities"}

    action_means: dict[str, float] = {}
    action_standard_errors: dict[str, float] = {}
    action_samples: dict[str, int] = {}
    for action, probability in probabilities.items():
        estimate = action_evs[action]
        if (not isinstance(probability, (int, float)) or
                not math.isfinite(probability) or probability < 0.0 or
                probability > 1.0 or not isinstance(estimate, dict)):
            return {"status": "invalid_action_estimate"}
        mean = estimate.get("mean_bb")
        stderr = estimate.get("standard_error_bb")
        samples = estimate.get("samples")
        if (not isinstance(mean, (int, float)) or not math.isfinite(mean) or
                not isinstance(stderr, (int, float)) or
                not math.isfinite(stderr) or stderr < 0.0 or
                not isinstance(samples, int) or samples < 1):
            return {"status": "invalid_action_estimate"}
        action_means[action] = float(mean)
        action_standard_errors[action] = float(stderr)
        action_samples[action] = samples

    normalized_probabilities = {
        action: probability / probability_sum
        for action, probability in probabilities.items()
    }
    expected_policy_ev = math.fsum(
        normalized_probabilities[action] * action_means[action]
        for action in action_means
    )
    best_action = max(action_means, key=action_means.__getitem__)
    best_action_ev = action_means[best_action]
    local_loss = max(0.0, best_action_ev - expected_policy_ev)
    if not all(math.isfinite(value) for value in (
            expected_policy_ev, best_action_ev, local_loss)):
        return {"status": "invalid_action_estimate"}
    return {
        "status": "estimated_point_loss",
        "action_probability_mass": probability_sum,
        "policy_ev_bb": expected_policy_ev,
        "best_action": best_action,
        "best_action_ev_bb": best_action_ev,
        "estimated_local_ev_loss_bb": local_loss,
        "action_ev_standard_error_bb": action_standard_errors,
        "action_ev_samples": action_samples,
        "scope": "single_decision_point_estimate; no confidence or exploitability claim",
    }


def weighted_range_decision_economics(
    rows: list[dict[str, Any]],
    co_combos: tuple[tuple[str, float], ...],
    btn_combos: tuple[tuple[str, float], ...],
    node_index: int,
) -> dict[str, Any]:
    """Weight CO local EV losses by blocker mass and reach to the decision."""
    if node_index not in {
            TREE_NODE_IDS["co_facing_iso"],
            TREE_NODE_IDS["co_flop_after_limp_iso_call"]}:
        raise ValueError("decision economics is defined only for CO response nodes")
    indexed: dict[tuple[str, ...], dict[int, dict[str, Any]]] = {}
    for row in rows:
        combo = _decision_combo(row.get("hand", ""))
        if combo is not None:
            indexed.setdefault(combo, {})[row["node_index"]] = row

    compatible_pairs = 0
    reach_mass = 0.0
    scored_mass = 0.0
    policy_ev_sum = 0.0
    best_ev_sum = 0.0
    local_loss_sum = 0.0
    unscored_reach_mass = 0.0
    unsupported: set[str] = set()
    for co_combo, co_weight in co_combos:
        co_cards = set(_parse_combo(co_combo))
        for btn_combo, btn_weight in btn_combos:
            btn_cards = set(_parse_combo(btn_combo))
            if co_cards.intersection(btn_cards):
                continue
            compatible_pairs += 1
            pair_weight = co_weight * btn_weight
            co_nodes = indexed.get(tuple(sorted(co_cards)), {})
            btn_nodes = indexed.get(tuple(sorted(btn_cards)), {})
            p_limp = _action_probability(
                co_nodes.get(TREE_NODE_IDS["co_limp"]),
                lambda action: action.casefold() == "call",
            )
            if p_limp is None:
                unsupported.add("co_limp_probability_missing")
                continue
            if not math.isfinite(p_limp) or p_limp < 0.0 or p_limp > 1.0:
                unsupported.add("invalid_co_limp_probability")
                continue
            if p_limp == 0.0:
                continue
            p_iso = _action_probability(
                btn_nodes.get(TREE_NODE_IDS["btn_iso_node"]),
                lambda action: action.casefold().startswith("raise "),
            )
            if p_iso is None:
                unsupported.add("btn_iso_probability_missing")
                continue
            if not math.isfinite(p_iso) or p_iso < 0.0 or p_iso > 1.0:
                unsupported.add("invalid_btn_iso_probability")
                continue
            if p_iso == 0.0:
                continue
            path_probability = p_limp * p_iso
            if node_index == TREE_NODE_IDS["co_flop_after_limp_iso_call"]:
                p_call = _action_probability(
                    co_nodes.get(TREE_NODE_IDS["co_facing_iso"]),
                    lambda action: action.casefold() == "call",
                )
                if p_call is None:
                    if path_probability > 0.0:
                        unsupported.add("co_call_path_probability_missing")
                    continue
                if not math.isfinite(p_call) or p_call < 0.0 or p_call > 1.0:
                    unsupported.add("invalid_co_call_probability")
                    continue
                path_probability *= p_call
            weight = pair_weight * path_probability
            if not math.isfinite(weight) or not math.isfinite(reach_mass + weight):
                raise ValueError("blocker-conditioned decision reach mass overflowed")
            reach_mass += weight
            if weight == 0.0:
                continue
            diagnostics = decision_ev_diagnostics(co_nodes.get(node_index))
            if diagnostics["status"] != "estimated_point_loss":
                unsupported.add(diagnostics["status"])
                unscored_reach_mass += weight
                if not math.isfinite(unscored_reach_mass):
                    raise ValueError("unscored decision reach mass overflowed")
                continue
            next_scored_mass = scored_mass + weight
            next_policy_ev_sum = policy_ev_sum + weight * diagnostics["policy_ev_bb"]
            next_best_ev_sum = best_ev_sum + weight * diagnostics["best_action_ev_bb"]
            next_local_loss_sum = local_loss_sum + weight * diagnostics[
                "estimated_local_ev_loss_bb"
            ]
            if not all(math.isfinite(value) for value in (
                    next_scored_mass, next_policy_ev_sum,
                    next_best_ev_sum, next_local_loss_sum)):
                raise ValueError("weighted decision EV mass overflowed")
            scored_mass = next_scored_mass
            policy_ev_sum = next_policy_ev_sum
            best_ev_sum = next_best_ev_sum
            local_loss_sum = next_local_loss_sum

    if unsupported or unscored_reach_mass > 0.0:
        status = "incomplete_reach_or_ev_evidence"
    elif reach_mass == 0.0:
        status = "zero_reach"
    else:
        status = "complete_point_estimate"
    complete = status == "complete_point_estimate"
    return {
        "status": status,
        "decision_node_index": node_index,
        "compatible_combo_pair_count": compatible_pairs,
        "blocker_conditioned_reach_weight_mass": reach_mass,
        "scored_reach_weight_mass": scored_mass,
        "unscored_positive_reach_weight_mass": unscored_reach_mass,
        "unsupported_rows": sorted(unsupported),
        "weighted_policy_ev_bb": policy_ev_sum / scored_mass if complete else None,
        "weighted_best_action_ev_bb": best_ev_sum / scored_mass if complete else None,
        "weighted_estimated_local_ev_loss_bb": (
            local_loss_sum / scored_mass if complete else None
        ),
        "ev_origin": (
            "conditional rollout terminal utility including prior contributions; "
            "within-node EV differences cancel the shared prior contribution"
        ),
        "uncertainty_scope": (
            "action-level standard errors are preserved on decision rows; this "
            "weighted local loss is a point estimate, not a confidence interval"
        ),
    }


def weighted_range_frequencies(
    rows: list[dict[str, Any]],
    co_combos: tuple[tuple[str, float], ...],
    btn_combos: tuple[tuple[str, float], ...],
) -> dict[str, Any]:
    """Aggregate policy path probabilities under blocker-conditioned range weights."""
    indexed: dict[tuple[str, ...], dict[int, dict[str, Any]]] = {}
    for row in rows:
        combo = _decision_combo(row["hand"])
        if combo is not None:
            indexed.setdefault(combo, {})[row["node_index"]] = row

    root_mass = limp_mass = iso_mass = fold_mass = 0.0
    call_mass = flop_lead_mass = 0.0
    missing: set[str] = set()
    unsupported: set[str] = set()
    compatible_pairs = 0
    for co_combo, co_weight in co_combos:
        co_cards = set(_parse_combo(co_combo))
        for btn_combo, btn_weight in btn_combos:
            btn_cards = set(_parse_combo(btn_combo))
            if co_cards.intersection(btn_cards):
                continue
            compatible_pairs += 1
            weight = co_weight * btn_weight
            root_mass += weight
            if not math.isfinite(weight) or not math.isfinite(root_mass):
                raise ValueError("blocker-conditioned range weight mass overflowed")
            co_nodes = indexed.get(tuple(sorted(co_cards)), {})
            btn_nodes = indexed.get(tuple(sorted(btn_cards)), {})
            p_limp = _action_probability(
                co_nodes.get(TREE_NODE_IDS["co_limp"]),
                lambda action: action.casefold() == "call",
            )
            if p_limp is None:
                missing.add("co_limp")
                continue
            limp_mass += weight * p_limp
            if p_limp == 0.0:
                continue
            p_iso = _action_probability(
                btn_nodes.get(TREE_NODE_IDS["btn_iso_node"]),
                lambda action: action.casefold().startswith("raise "),
            )
            if p_iso is None:
                missing.add("btn_iso_given_limp")
                continue
            iso_mass += weight * p_limp * p_iso
            if p_iso == 0.0:
                continue
            p_fold = _action_probability(
                co_nodes.get(TREE_NODE_IDS["co_facing_iso"]),
                lambda action: action.casefold() == "fold",
            )
            p_call = _action_probability(
                co_nodes.get(TREE_NODE_IDS["co_facing_iso"]),
                lambda action: action.casefold() == "call",
            )
            if p_fold is None:
                missing.add("co_fold_given_limp_iso")
                continue
            if p_call is None:
                missing.add("co_call_given_limp_iso")
                continue
            fold_mass += weight * p_limp * p_iso * p_fold
            call_mass += weight * p_limp * p_iso * p_call
            if p_call == 0.0:
                continue
            flop_row = co_nodes.get(TREE_NODE_IDS["co_flop_after_limp_iso_call"])
            p_lead = _flop_lead_probability(flop_row)
            if p_lead is None:
                if flop_row is None:
                    missing.add("co_flop_lead_given_limp_iso_call")
                else:
                    unsupported.add("co_flop_action_semantics")
                continue
            flop_lead_mass += weight * p_limp * p_iso * p_call * p_lead

    if root_mass == 0.0:
        status = "no_compatible_combo_pairs"
    elif unsupported:
        status = "unsupported_action_semantics"
    elif missing:
        status = "missing_positive_reach_decisions"
    else:
        status = "complete"
    supported = status == "complete"
    return {
        "status": status,
        "missing_positive_reach_decisions": sorted(missing),
        "unsupported_action_semantics": sorted(unsupported),
        "compatible_combo_pair_count": compatible_pairs,
        "blocker_conditioned_root_weight_mass": root_mass,
        "limp_weight_mass": limp_mass if supported else None,
        "iso_after_limp_weight_mass": iso_mass if supported else None,
        "fold_after_limp_iso_weight_mass": fold_mass if supported else None,
        "call_after_limp_iso_weight_mass": call_mass if supported else None,
        "flop_lead_after_limp_iso_call_weight_mass": (
            flop_lead_mass if supported else None
        ),
        "p_co_limp": limp_mass / root_mass if supported else None,
        "p_btn_iso_given_limp": iso_mass / limp_mass if supported and limp_mass > 0 else None,
        "p_co_fold_given_limp_iso": fold_mass / iso_mass if supported and iso_mass > 0 else None,
        "p_co_call_given_limp_iso": call_mass / iso_mass if supported and iso_mass > 0 else None,
        "p_co_flop_lead_given_limp_iso_call": (
            flop_lead_mass / call_mass if supported and call_mass > 0 else None
        ),
        "p_reach_limp_iso_node": iso_mass / root_mass if supported else None,
        "p_joint_limp_iso_fold_root": fold_mass / root_mass if supported else None,
        "p_joint_limp_iso_call_flop_lead_root": (
            flop_lead_mass / root_mass if supported else None
        ),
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
    parser.add_argument(
        "--weighted-range-pair", action="append", default=[],
        metavar="ID=CO_COMBO:WEIGHT,...=BTN_COMBO:WEIGHT,...",
        help="add weighted concrete CO and BTN PLO4 ranges; repeatable",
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
        combo_pairs.extend(parse_weighted_range_pair(value)
                           for value in args.weighted_range_pair)
    except ValueError as exc:
        parser.error(str(exc))
    pair_ids = [pair.pair_id if isinstance(pair, WeightedRangePair) else pair[0]
                for pair in combo_pairs]
    if len(set(pair_ids)) != len(pair_ids):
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
            for decision in result["decision_rows"]:
                decision["economic_diagnostics"] = decision_ev_diagnostics(decision)
            result["decision_rows_file"] = f"runs/{result['case']['id']}.json"
            (out_dir / result["decision_rows_file"]).write_text(
                json.dumps(result["decision_rows"], indent=2, sort_keys=True) + "\n"
            )
        range_pair = next(
            item for item in combo_pairs
            if (item.pair_id if isinstance(item, WeightedRangePair) else item[0])
            == pair["range_pair_id"]
        )
        if not isinstance(range_pair, WeightedRangePair):
            range_pair = WeightedRangePair(
                range_pair[0], f"{range_pair[1]}:1", f"{range_pair[2]}:1",
                ((range_pair[1], 1.0),), ((range_pair[2], 1.0),),
            )
        baseline_frequencies = weighted_range_frequencies(
            baseline["decision_rows"], range_pair.co_combos, range_pair.btn_combos
        )
        intervention_frequencies = weighted_range_frequencies(
            intervention["decision_rows"], range_pair.co_combos, range_pair.btn_combos
        )
        decision_nodes = {
            "co_facing_iso": TREE_NODE_IDS["co_facing_iso"],
            "co_flop_after_limp_iso_call": TREE_NODE_IDS["co_flop_after_limp_iso_call"],
        }
        baseline_decision_economics = {
            name: weighted_range_decision_economics(
                baseline["decision_rows"], range_pair.co_combos,
                range_pair.btn_combos, node_index,
            )
            for name, node_index in decision_nodes.items()
        }
        intervention_decision_economics = {
            name: weighted_range_decision_economics(
                intervention["decision_rows"], range_pair.co_combos,
                range_pair.btn_combos, node_index,
            )
            for name, node_index in decision_nodes.items()
        }
        local_ev_loss_delta = {
            name: (
                intervention_decision_economics[name]["weighted_estimated_local_ev_loss_bb"]
                - baseline_decision_economics[name]["weighted_estimated_local_ev_loss_bb"]
                if (intervention_decision_economics[name]["status"] == "complete_point_estimate"
                    and baseline_decision_economics[name]["status"] == "complete_point_estimate")
                else None
            )
            for name in decision_nodes
        }
        probability_metrics = (
            "p_co_limp", "p_btn_iso_given_limp",
            "p_co_fold_given_limp_iso", "p_co_call_given_limp_iso",
            "p_co_flop_lead_given_limp_iso_call", "p_reach_limp_iso_node",
            "p_joint_limp_iso_fold_root",
            "p_joint_limp_iso_call_flop_lead_root",
        )
        frequency_delta = {
            key: (
                intervention_frequencies[key] - baseline_frequencies[key]
                if intervention_frequencies[key] is not None
                and baseline_frequencies[key] is not None
                else None
            )
            for key in probability_metrics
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
            "baseline_decision_economics": baseline_decision_economics,
            "intervention_decision_economics": intervention_decision_economics,
            "intervention_minus_baseline": frequency_delta,
            "intervention_minus_baseline_local_ev_loss_bb": local_ev_loss_delta,
            "baseline_decision_rows_file": baseline["decision_rows_file"],
            "intervention_decision_rows_file": intervention["decision_rows_file"],
            "tree_hashes": tree_hashes(pair, manifest["cases"]),
        })
    report = {
        "schema": "pe-issue447-campaign-report/v4",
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
            "ranges": [
                {
                    "id": pair.pair_id if isinstance(pair, WeightedRangePair) else pair[0],
                    "co": pair.co_expression if isinstance(pair, WeightedRangePair) else pair[1],
                    "btn": pair.btn_expression if isinstance(pair, WeightedRangePair) else pair[2],
                    "co_combo_count": len(pair.co_combos) if isinstance(pair, WeightedRangePair) else 1,
                    "btn_combo_count": len(pair.btn_combos) if isinstance(pair, WeightedRangePair) else 1,
                }
                for pair in combo_pairs
            ],
            "range_selection": (
                "explicit weighted concrete combo ranges; compatible CO/BTN "
                "assignments are blocker-conditioned and aggregated by product "
                "weights; each declared range pair remains a separate stratum"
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
                "Weighted results cover only explicitly declared concrete combos and weights; they are not a population or feature-class estimate.",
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
        "| Combo pair | Stack (BB) | Seed | CO limp | BTN iso given limp | CO fold given limp+iso | CO call given limp+iso | CO flop lead given call | Joint root limp/iso/fold | Joint root limp/iso/call/lead | Δ conditional fold (lead − no lead) | CO response local EV loss (no lead → lead) | Flop local EV loss (no lead → lead) |",
        "|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in paired_results:
        baseline_rates = row["baseline_frequencies"]
        intervention_rates = row["intervention_frequencies"]
        delta = row["intervention_minus_baseline"]["p_co_fold_given_limp_iso"]
        baseline_economics = row["baseline_decision_economics"]
        intervention_economics = row["intervention_decision_economics"]
        co_response_baseline = baseline_economics["co_facing_iso"][
            "weighted_estimated_local_ev_loss_bb"
        ]
        co_response_intervention = intervention_economics["co_facing_iso"][
            "weighted_estimated_local_ev_loss_bb"
        ]
        flop_baseline = baseline_economics["co_flop_after_limp_iso_call"][
            "weighted_estimated_local_ev_loss_bb"
        ]
        flop_intervention = intervention_economics[
            "co_flop_after_limp_iso_call"
        ]["weighted_estimated_local_ev_loss_bb"]
        show = lambda value: "n/a" if value is None else f"{value:.3g}"
        markdown.append(
            f"| {row['combo_pair_id']} | {row['effective_stack_bb']} | {row['seed']} | "
            f"{show(baseline_rates['p_co_limp'])} → {show(intervention_rates['p_co_limp'])} | "
            f"{show(baseline_rates['p_btn_iso_given_limp'])} → {show(intervention_rates['p_btn_iso_given_limp'])} | "
            f"{show(baseline_rates['p_co_fold_given_limp_iso'])} → {show(intervention_rates['p_co_fold_given_limp_iso'])} | "
            f"{show(baseline_rates['p_co_call_given_limp_iso'])} → {show(intervention_rates['p_co_call_given_limp_iso'])} | "
            f"{show(baseline_rates['p_co_flop_lead_given_limp_iso_call'])} → {show(intervention_rates['p_co_flop_lead_given_limp_iso_call'])} | "
            f"{show(baseline_rates['p_joint_limp_iso_fold_root'])} → {show(intervention_rates['p_joint_limp_iso_fold_root'])} | "
            f"{show(baseline_rates['p_joint_limp_iso_call_flop_lead_root'])} → {show(intervention_rates['p_joint_limp_iso_call_flop_lead_root'])} | "
            f"{show(delta)} | {show(co_response_baseline)} → "
            f"{show(co_response_intervention)} | {show(flop_baseline)} → "
            f"{show(flop_intervention)} |"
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
        "Each arrow is no-lead → lead. The conditional frequencies use the declared combo weights after removing blocked CO/BTN assignments. Local EV loss is best action EV minus policy-weighted action EV at that decision, weighted by blocker mass and reach to that node. It is a point estimate, not global exploitability or a confidence interval; action-level standard errors remain attached to each row. The terminal utility EVs include prior contributions, which cancel when comparing actions within one node. Exact compatible weight masses, status, per-combo strategy probabilities, and action EV means/standard errors/sample counts are in JSON decision-row files and under `runs/`. The joint path probability is the weighted root mass of limp → iso → fold divided by the blocker-conditioned root range mass.",
        "",
        "Campaign metadata and sampled BR metrics are in `issue447-campaign-report.json`; per-run solver logs and raw reports are under `runs/`.",
    ])
    (out_dir / "issue447-campaign-report.md").write_text("\n".join(markdown) + "\n")
    print(f"Campaign report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
