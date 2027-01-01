#!/usr/bin/env python3
"""Bounded PLO4 river blocker-ablation benchmark for issue #555.

The benchmark compares four declared policies on bounded heads-up PLO4 river
contexts:

* a frozen equilibrium reference for a reduced one-decision normal-form game;
* a population-aware heuristic that uses aggregate response frequencies and
  blocker-blind showdown strength, with no blocker features;
* a nuts-blocker-only heuristic that removes only hero-blocked top-ranked
  opponent combos, without fold-conditioned or unblocker effects;
* a full conditional feature policy that uses the exact compatible range,
  per-combo model responses, fold-removal effects and exact action EVs.

All candidate heuristics share the same declared safety-margin tuning grid,
state budget and feature budget. Tuning uses only development contexts and
their nominal models. Evaluation reports fixed-model results separately from
bounded model adaptation, with in-domain and held-out context/model splits,
local regret, signed EV delta, baseline-relative recovery, decision flips,
near-indifference/far-from-threshold strata, non-inferiority and loss-ceiling
status. All arithmetic is exact rational arithmetic over small declared
fixtures. This is an offline research adapter, not a new solver or a claim
about population validity or whole-game equilibrium quality.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research" / "population_calibration"))
import plo4_blocker_sensitivity as blocker
import robust_exploitation as robust

SCHEMA = "pe-strategy-generalization-river-blocker-ablation-campaign/v1"
REPORT_SCHEMA = "pe-strategy-generalization-river-blocker-ablation-report/v1"
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
FRACTION_RE = re.compile(r"^-?(?:[0-9]+(?:\.[0-9]+)?|[0-9]+/[1-9][0-9]*)$")
CONTEXT_SPLITS = ("development", "held_out")
MODEL_SPLITS = ("nominal", "compatible", "held_out", "misspecified")
ARMS = (
    "frozen_equilibrium_reference",
    "blocker_blind_population_heuristic",
    "nuts_blocker_only_heuristic",
    "full_conditional_feature_policy",
)
CANDIDATE_ARMS = ARMS[1:]
BASELINES = ("uniform_legal_action", "lowest_action_id")
STRATA = ("near_indifference", "far_from_threshold")
MAX_CONTEXTS = 8
MAX_MARGIN_STATES = 8
MAX_FEATURE_DIMENSIONS = 16
ZERO = Fraction(0)
ONE = Fraction(1)

ARM_FEATURES: dict[str, tuple[str, ...]] = {
    "frozen_equilibrium_reference": (
        "reduced_game_reference_matrix",
        "reduced_game_equilibrium_mixture",
    ),
    "blocker_blind_population_heuristic": (
        "aggregate_fold_frequency",
        "aggregate_call_frequency",
        "aggregate_raise_frequency",
        "full_range_check_payoff",
        "full_range_call_payoff_by_size",
    ),
    "nuts_blocker_only_heuristic": (
        "aggregate_fold_frequency",
        "aggregate_call_frequency",
        "aggregate_raise_frequency",
        "full_range_check_payoff",
        "full_range_call_payoff_by_size",
        "opponent_top_rank_combo_identity",
        "hero_blocked_top_rank_weight",
    ),
    "full_conditional_feature_policy": (
        "per_combo_model_response_policies",
        "hero_conditioned_compatible_range",
        "compatible_fold_call_raise_masses",
        "compatible_check_ev",
        "compatible_bet_ev_by_size",
    ),
}

ARM_EXCLUSIONS: dict[str, tuple[str, ...]] = {
    "frozen_equilibrium_reference": (
        "population_response_frequencies",
        "per_combo_model_response_policies",
        "hidden_opponent_combo_identity",
    ),
    "blocker_blind_population_heuristic": (
        "hero_conditioned_compatible_range_removal",
        "fold_conditioned_blockers",
        "unblocker_fold_removal_effect",
        "per_combo_model_response_policies",
        "top_rank_nuts_blocker_features",
        "hidden_opponent_combo_identity",
    ),
    "nuts_blocker_only_heuristic": (
        "non_top_rank_hero_blocker_removal",
        "fold_conditioned_blockers",
        "unblocker_fold_removal_effect",
        "per_combo_model_response_policies",
        "compatible_fold_call_raise_masses",
        "hidden_opponent_combo_identity",
    ),
    "full_conditional_feature_policy": (
        "hidden_opponent_combo_identity",
        "clairvoyant_actual_opponent_combo_access",
    ),
}


class CampaignError(ValueError):
    """Malformed, leaky, or unsupported ablation campaign."""


def fail(message: str) -> None:
    raise CampaignError(message)


def exact_keys(value: Any, required: set[str], allowed: set[str], label: str) -> None:
    if not isinstance(value, dict):
        fail(f"{label} must be an object")
    missing = required - set(value)
    extra = set(value) - allowed
    if missing or extra:
        fail(
            f"{label} has missing keys {sorted(missing)} or unexpected keys "
            f"{sorted(extra)}"
        )


def parse_fraction(value: Any, label: str, *, minimum: Fraction | None = None,
                   maximum: Fraction | None = None,
                   positive: bool = False) -> Fraction:
    if isinstance(value, bool):
        fail(f"{label} must be a finite rational number")
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            fail(f"{label} must be a finite rational number")
        text = str(value)
    elif isinstance(value, str) and FRACTION_RE.fullmatch(value):
        text = value
    else:
        fail(f"{label} must be a finite rational number")
    result = Fraction(text)
    if positive and result <= ZERO:
        fail(f"{label} must be positive")
    if (minimum is not None and result < minimum) or (
            maximum is not None and result > maximum):
        fail(f"{label} is outside its supported range")
    return result


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def canonical_digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(value)).hexdigest()


def parse_context(raw: Any, label: str) -> dict[str, Any]:
    required = {
        "context_id", "context_split", "board_family", "range_family",
        "source_campaign",
    }
    exact_keys(raw, required, required, label)
    context_id = raw["context_id"]
    if not isinstance(context_id, str) or not ID_RE.fullmatch(context_id):
        fail(f"{label}.context_id must be a bounded identifier")
    split = raw["context_split"]
    if not isinstance(split, str) or split not in CONTEXT_SPLITS:
        fail(f"{label}.context_split must be development or held_out")
    families = {}
    for field in ("board_family", "range_family"):
        value = raw[field]
        if not isinstance(value, str) or not ID_RE.fullmatch(value):
            fail(f"{label}.{field} must be a bounded identifier")
        families[field] = value
    source_raw = raw["source_campaign"]
    if not isinstance(source_raw, dict):
        fail(f"{label}.source_campaign must be an object")
    try:
        campaign = blocker.parse_campaign(source_raw, canonical_bytes(source_raw))
    except blocker.CampaignError as error:
        fail(f"{label}.source_campaign is invalid: {error}")
    if campaign["variant"] != "plo4" or campaign["hand_card_count"] != 4:
        fail(f"{label}.source_campaign must be a PLO4 context")
    report = blocker.evaluate_exact(campaign)
    return {
        "context_id": context_id,
        "context_split": split,
        "board_family": families["board_family"],
        "range_family": families["range_family"],
        "source_campaign_sha256": canonical_digest(source_raw),
        "campaign": campaign,
        "report": report,
    }


def parse_campaign(value: Any, raw: bytes) -> dict[str, Any]:
    required = {
        "schema", "campaign_id", "variant", "near_indifference_gap",
        "non_inferiority_margin_ev", "absolute_loss_ceiling_ev",
        "minimum_coverage", "baseline", "tuning", "contexts",
    }
    exact_keys(value, required, required, "campaign")
    if value["schema"] != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    campaign_id = value["campaign_id"]
    if (not isinstance(campaign_id, str) or not campaign_id or
            len(campaign_id.encode("utf-8")) > 256 or
            any(ord(character) < 0x20 for character in campaign_id)):
        fail("campaign_id must be a bounded non-empty string")
    if value["variant"] != "plo4":
        fail("variant must be plo4")
    near_gap = parse_fraction(
        value["near_indifference_gap"], "near_indifference_gap", minimum=ZERO,
    )
    non_inferiority_margin = parse_fraction(
        value["non_inferiority_margin_ev"], "non_inferiority_margin_ev",
        minimum=ZERO,
    )
    absolute_loss_ceiling = parse_fraction(
        value["absolute_loss_ceiling_ev"], "absolute_loss_ceiling_ev",
        minimum=ZERO,
    )
    minimum_coverage = parse_fraction(
        value["minimum_coverage"], "minimum_coverage",
        minimum=ZERO, maximum=ONE, positive=True,
    )
    baseline = value["baseline"]
    if not isinstance(baseline, str) or baseline not in BASELINES:
        fail(f"baseline must be one of {list(BASELINES)}")
    raw_tuning = value["tuning"]
    exact_keys(
        raw_tuning,
        {"safety_margin_grid", "max_tuning_states", "max_feature_dimensions"},
        {"safety_margin_grid", "max_tuning_states", "max_feature_dimensions"},
        "tuning",
    )
    raw_grid = raw_tuning["safety_margin_grid"]
    if (not isinstance(raw_grid, list) or not 1 <= len(raw_grid) <= MAX_MARGIN_STATES or
            any(isinstance(item, bool) or not isinstance(item, (int, float, str))
                for item in raw_grid)):
        fail(
            "tuning.safety_margin_grid must contain 1 to "
            f"{MAX_MARGIN_STATES} rational numbers"
        )
    grid = [
        parse_fraction(item, f"tuning.safety_margin_grid[{index}]", minimum=ZERO)
        for index, item in enumerate(raw_grid)
    ]
    if len(set(grid)) != len(grid):
        fail("tuning.safety_margin_grid must not contain duplicates")
    if any(grid[index] > grid[index + 1] for index in range(len(grid) - 1)):
        fail("tuning.safety_margin_grid must be sorted in ascending order")
    max_states = raw_tuning["max_tuning_states"]
    if (isinstance(max_states, bool) or not isinstance(max_states, int) or
            max_states < len(grid) or max_states > MAX_MARGIN_STATES):
        fail(
            "tuning.max_tuning_states must be an integer at least the grid size "
            f"and at most {MAX_MARGIN_STATES}"
        )
    max_features = raw_tuning["max_feature_dimensions"]
    if (isinstance(max_features, bool) or not isinstance(max_features, int) or
            not 1 <= max_features <= MAX_FEATURE_DIMENSIONS):
        fail(
            "tuning.max_feature_dimensions must be an integer between 1 and "
            f"{MAX_FEATURE_DIMENSIONS}"
        )
    for arm in CANDIDATE_ARMS:
        if len(ARM_FEATURES[arm]) > max_features:
            fail(f"feature budget does not cover the declared features for {arm}")

    raw_contexts = value["contexts"]
    if not isinstance(raw_contexts, list) or not 2 <= len(raw_contexts) <= MAX_CONTEXTS:
        fail(f"contexts must contain 2 to {MAX_CONTEXTS} entries")
    contexts: list[dict[str, Any]] = []
    context_ids: set[str] = set()
    context_hashes: set[str] = set()
    for index, raw_context in enumerate(raw_contexts):
        context = parse_context(raw_context, f"contexts[{index}]")
        context_id = context["context_id"]
        if context_id in context_ids:
            fail("context_id values must be unique")
        context_ids.add(context_id)
        context_hash = context["campaign"]["context_sha256"]
        if context_hash in context_hashes:
            fail("contexts must not duplicate the exact declared game context")
        context_hashes.add(context_hash)
        contexts.append(context)

    if not any(context["context_split"] == "development" for context in contexts):
        fail("campaign needs at least one development context")
    if not any(context["context_split"] == "held_out" for context in contexts):
        fail("campaign needs at least one held_out context")
    by_split = {
        split: [context for context in contexts if context["context_split"] == split]
        for split in CONTEXT_SPLITS
    }
    for field in ("board_family", "range_family"):
        development_values = {context[field] for context in by_split["development"]}
        heldout_values = {context[field] for context in by_split["held_out"]}
        if development_values & heldout_values:
            fail(
                f"development and held_out contexts must not share a {field}; "
                "hold out whole board/range families"
            )

    actions = contexts[0]["campaign"]["actions"]
    response_actions = contexts[0]["campaign"]["response_actions"]
    payment_fields = ("pot", "stack", "rake", "hero_reach")
    payment_values = tuple(contexts[0]["campaign"][field] for field in payment_fields)
    found_heldout_model = False
    for context in contexts:
        campaign = context["campaign"]
        if campaign["actions"] != actions or campaign["response_actions"] != response_actions:
            fail("all contexts must use identical legal action vocabularies")
        for field, expected in zip(payment_fields, payment_values):
            if campaign[field] != expected:
                fail("all contexts must use identical pot, stack, rake and hero reach")
        for model in campaign["models"]:
            if model["model_split"] in {"held_out", "misspecified"}:
                found_heldout_model = True
    if not found_heldout_model:
        fail("campaign needs at least one held_out or misspecified model family")

    return {
        "campaign_id": campaign_id,
        "campaign_sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
        "variant": "plo4",
        "near_indifference_gap": near_gap,
        "non_inferiority_margin_ev": non_inferiority_margin,
        "absolute_loss_ceiling_ev": absolute_loss_ceiling,
        "minimum_coverage": minimum_coverage,
        "baseline": baseline,
        "tuning": {
            "safety_margin_grid": grid,
            "max_tuning_states": max_states,
            "max_feature_dimensions": max_features,
        },
        "contexts": contexts,
    }


def read_campaign(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read campaign: {error}")
    return parse_campaign(value, raw), raw


def card_text(card: int) -> str:
    return blocker.RANKS[card % 13] + blocker.SUITS[card // 13]


def pair_lookup(report: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (row["hero_combo_id"], row["opponent_combo_id"]): row
        for row in report["pairwise_showdown_oracle"]
    }


def compute_context_reference(context: dict[str, Any]) -> dict[str, Any]:
    """Build the model-independent reduced-game equilibrium per hero combo."""
    campaign = context["campaign"]
    report = context["report"]
    positive = campaign["positive_opponents"]
    actions = campaign["actions"]
    bets = campaign["bet_amounts"]
    effective_pot = campaign["effective_pot"]
    pairs = pair_lookup(report)
    top_rank = max(entry["rank"] for entry in positive)
    nuts_entries = [entry for entry in positive if entry["rank"] == top_rank]
    nuts_ids = [entry["combo_id"] for entry in nuts_entries]
    nuts_total_weight = sum(
        (entry["normalized_positive_weight"] for entry in nuts_entries), ZERO,
    )
    hero_refs: dict[str, dict[str, Any]] = {}
    for hero in campaign["hero_range"]:
        hero_id = hero["combo_id"]
        hero_mask = blocker.cards_mask(hero["cards"])
        compatible = [
            entry for entry in positive
            if not (entry["mask"] & hero_mask)
        ]
        compatible_weight = sum(
            (entry["normalized_positive_weight"] for entry in compatible), ZERO,
        )
        blocked_nuts = [
            entry for entry in nuts_entries if entry["mask"] & hero_mask
        ]
        blocked_nuts_weight = sum(
            (entry["normalized_positive_weight"] for entry in blocked_nuts), ZERO,
        )
        allowed_sums = {
            entry["combo_id"]: entry for entry in positive
            if not (entry["combo_id"] in nuts_ids and entry["mask"] & hero_mask)
        }
        allowed_entries = list(allowed_sums.values())
        allowed_weight = sum(
            (entry["normalized_positive_weight"] for entry in allowed_entries), ZERO,
        )
        filtered_check_sum = sum(
            (
                entry["normalized_positive_weight"] *
                pairs[(hero_id, entry["combo_id"])]["check_payoff"]
                for entry in allowed_entries
            ),
            ZERO,
        )
        filtered_call_sums = {
            action: sum(
                (
                    entry["normalized_positive_weight"] *
                    pairs[(hero_id, entry["combo_id"])]["call_payoff_by_action"][action]
                    for entry in allowed_entries
                ),
                ZERO,
            )
            for action in actions[1:]
        }
        reference: dict[str, Any] = {
            "row_id": hero_id,
            "hero_compatible_weight": compatible_weight,
            "hero_reference_mass": sum(
                (entry["normalized_positive_weight"] for entry in positive), ZERO,
            ),
            "blocked_top_rank_combo_ids": [entry["combo_id"] for entry in blocked_nuts],
            "blocked_top_rank_weight": blocked_nuts_weight,
            "top_rank_total_weight": nuts_total_weight,
            "blocked_top_rank_fraction": (
                blocked_nuts_weight / nuts_total_weight
                if nuts_total_weight > ZERO else ZERO
            ),
            "blocks_top_rank_combo": bool(blocked_nuts),
            "nuts_only_allowed_weight": allowed_weight,
            "nuts_only_filtered_check_sum": filtered_check_sum,
            "nuts_only_filtered_call_sums": filtered_call_sums,
            "status": "ok",
            "matrix": None,
            "hero_policy": None,
            "opponent_policy": None,
            "value": None,
            "certificate_holds": False,
            "reference_choice": None,
            "reference_choice_tied": None,
        }
        if compatible_weight <= ZERO:
            reference.update({
                "status": "unsupported_zero_compatible_mass",
                "unavailable_reason": (
                    "hero combo leaves zero compatible opponent range mass"
                ),
            })
            hero_refs[hero_id] = reference
            continue
        compatible_check = sum(
            (
                entry["normalized_positive_weight"] *
                pairs[(hero_id, entry["combo_id"])]["check_payoff"]
                for entry in compatible
            ),
            ZERO,
        ) / compatible_weight
        compatible_calls = {
            action: sum(
                (
                    entry["normalized_positive_weight"] *
                    pairs[(hero_id, entry["combo_id"])]["call_payoff_by_action"][action]
                    for entry in compatible
                ),
                ZERO,
            ) / compatible_weight
            for action in actions[1:]
        }
        matrix: list[list[Fraction]] = [
            [compatible_check, compatible_check, compatible_check],
        ]
        for action, bet in zip(actions[1:], bets):
            matrix.append([
                effective_pot,
                compatible_calls[action],
                -bet,
            ])
        hero_policy, opponent_policy, value = robust.solve_zero_sum_equilibrium(matrix)
        certificate_holds = robust.equilibrium_certificate_holds(
            matrix, hero_policy, opponent_policy, value,
        )
        if not certificate_holds:
            fail(f"reduced reference equilibrium certificate failed for {hero_id}")
        max_probability = max(hero_policy)
        tied_indices = [
            index for index, probability in enumerate(hero_policy)
            if probability == max_probability
        ]
        reference_choice = actions[tied_indices[0]]
        reference.update({
            "matrix": matrix,
            "matrix_columns": ["fold", "call", "raise"],
            "hero_policy": {
                action: probability
                for action, probability in zip(actions, hero_policy)
            },
            "opponent_policy": {
                action: probability
                for action, probability in zip(("fold", "call", "raise"), opponent_policy)
            },
            "value": value,
            "certificate_holds": certificate_holds,
            "reference_choice": reference_choice,
            "reference_choice_tied": len(tied_indices) > 1,
        })
        hero_refs[hero_id] = reference
    return {
        "top_rank_opponent_combo_ids": nuts_ids,
        "top_rank_total_reference_weight": nuts_total_weight,
        "hero_references": hero_refs,
        "all_reference_certificates_hold": all(
            ref["certificate_holds"]
            for ref in hero_refs.values()
            if ref["status"] == "ok"
        ),
    }


def nuts_only_estimates(hero_ref: dict[str, Any], aggregate: dict[str, Fraction],
                        actions: list[str], bets: list[Fraction],
                        effective_pot: Fraction) -> dict[str, Fraction] | None:
    allowed_weight = hero_ref["nuts_only_allowed_weight"]
    if allowed_weight <= ZERO:
        return None
    check_value = hero_ref["nuts_only_filtered_check_sum"] / allowed_weight
    estimates: dict[str, Fraction] = {actions[0]: check_value}
    for action, bet in zip(actions[1:], bets):
        call_average = hero_ref["nuts_only_filtered_call_sums"][action] / allowed_weight
        estimates[action] = (
            aggregate["fold"] * effective_pot +
            aggregate["call"] * call_average +
            aggregate["raise"] * (-bet)
        )
    return estimates


def choose_with_margin(estimates: dict[str, Fraction | None], actions: list[str],
                       tie_tolerance: Fraction, safety_margin: Fraction
                       ) -> tuple[str, bool]:
    if any(estimates[action] is None for action in actions):
        fail("cannot choose an action with an unavailable estimate")
    values = [estimates[action] for action in actions]
    assert all(value is not None for value in values)
    best = max(value for value in values if value is not None)
    check_action = actions[0]
    check_value = estimates[check_action]
    assert check_value is not None
    if safety_margin > ZERO and check_value >= best - safety_margin:
        return check_action, False
    tied = [
        action for action in actions
        if estimates[action] is not None and
        best - estimates[action] <= tie_tolerance  # type: ignore[operator]
    ]
    return tied[0], len(tied) > 1


def baseline_policy(actions: list[str], baseline: str) -> dict[str, Fraction]:
    if baseline == "uniform_legal_action":
        probability = ONE / len(actions)
        return {action: probability for action in actions}
    return {
        action: (ONE if index == 0 else ZERO)
        for index, action in enumerate(actions)
    }


def relative_policy_loss(reference_ev: Fraction | None,
                         candidate_ev: Fraction | None,
                         tie_tolerance: Fraction) -> tuple[Fraction | None, str]:
    if reference_ev is None or candidate_ev is None:
        return None, "inconclusive_missing_ev"
    difference = reference_ev - candidate_ev
    if difference == ZERO:
        return ZERO, "resolved_equal_policy_value"
    if abs(reference_ev) <= tie_tolerance:
        return None, "inconclusive_zero_reference_ev_denominator"
    return difference / abs(reference_ev), "resolved"


def row_feature_estimates(arm: str, context: dict[str, Any],
                          model: dict[str, Any], row: dict[str, Any],
                          nominal_model: dict[str, Any],
                          nominal_row: dict[str, Any],
                          hero_ref: dict[str, Any], mode: str
                          ) -> tuple[dict[str, Fraction] | None, str | None]:
    campaign = context["campaign"]
    actions = campaign["actions"]
    bets = campaign["bet_amounts"]
    if row["classification"] != "ok":
        return None, "unsupported_zero_compatible_mass"
    if arm == "blocker_blind_population_heuristic":
        source_row = nominal_row if mode == "fixed" else row
        return source_row["blocker_blind_estimates"], None
    if arm == "nuts_blocker_only_heuristic":
        aggregate = (
            nominal_model["aggregate_response_frequencies"]
            if mode == "fixed"
            else model["aggregate_response_frequencies"]
        )
        estimates = nuts_only_estimates(
            hero_ref, aggregate, actions, bets, campaign["effective_pot"],
        )
        if estimates is None:
            return None, "unsupported_nuts_only_zero_allowed_mass"
        return estimates, None
    if arm == "full_conditional_feature_policy":
        source_row = nominal_row if mode == "fixed" else row
        if source_row["classification"] != "ok":
            return None, "unsupported_anchor_nominal_zero_compatible_mass"
        return source_row["action_ev"], None
    fail(f"unknown candidate arm {arm}")


def evaluate_arm_rows(arm: str, mode: str, context: dict[str, Any],
                      model: dict[str, Any], nominal_model: dict[str, Any],
                      context_reference: dict[str, Any],
                      safety_margin: Fraction | None,
                      campaign_config: dict[str, Any]) -> list[dict[str, Any]]:
    campaign = context["campaign"]
    model_rows = {row["row_id"]: row for row in model["hero_rows"]}
    nominal_rows = {row["row_id"]: row for row in nominal_model["hero_rows"]}
    actions = campaign["actions"]
    ties = campaign["tie_tolerance"]
    near_gap = campaign_config["near_indifference_gap"]
    margin_limit = campaign_config["non_inferiority_margin_ev"]
    ceiling = campaign_config["absolute_loss_ceiling_ev"]
    baseline_distribution = baseline_policy(actions, campaign_config["baseline"])
    output: list[dict[str, Any]] = []
    for hero in campaign["hero_range"]:
        row_id = hero["combo_id"]
        row = model_rows[row_id]
        nominal_row = nominal_rows[row_id]
        hero_ref = context_reference["hero_references"][row_id]
        weight = row["row_weight"]
        base_report: dict[str, Any] = {
            "row_id": row_id,
            "row_weight": weight,
            "hero_compatible_weight": hero_ref["hero_compatible_weight"],
            "blocks_top_rank_combo": hero_ref["blocks_top_rank_combo"],
            "blocked_top_rank_weight": hero_ref["blocked_top_rank_weight"],
            "blocked_top_rank_fraction": hero_ref["blocked_top_rank_fraction"],
            "status": "abstain",
            "abstention_reason": None,
            "choice": None,
            "reference_choice": hero_ref["reference_choice"],
            "policy_probabilities": None,
            "candidate_ev": None,
            "reference_ev": None,
            "baseline_ev": None,
            "full_conditional_best_ev": None,
            "full_conditional_choice": None,
            "local_regret": None,
            "signed_ev_delta_vs_reference": None,
            "policy_loss_vs_reference": None,
            "relative_policy_loss_vs_reference": None,
            "relative_policy_loss_status": None,
            "decision_flip_vs_reference": None,
            "ev_gap_best_vs_second": None,
            "exact_tie": None,
            "stratum": None,
            "within_non_inferiority_margin": None,
            "within_absolute_loss_ceiling": None,
            "feature_exclusions": list(ARM_EXCLUSIONS[arm]),
        }
        if row["classification"] != "ok" or row["action_ev"][actions[0]] is None:
            base_report["abstention_reason"] = "unsupported_zero_compatible_mass"
            output.append(base_report)
            continue
        action_ev = row["action_ev"]
        if any(action_ev[action] is None for action in actions):
            base_report["abstention_reason"] = "unsupported_missing_action_ev"
            output.append(base_report)
            continue
        exact_values = [action_ev[action] for action in actions]
        assert all(value is not None for value in exact_values)
        full_choice, full_ev, _ = blocker.choose_action(action_ev, actions, ties)
        sorted_values = sorted(
            (value for value in exact_values if value is not None), reverse=True,
        )
        gap = sorted_values[0] - sorted_values[1]
        stratum = "near_indifference" if gap <= near_gap else "far_from_threshold"
        exact_tie = gap <= ties
        reference_policy = hero_ref["hero_policy"]
        reference_choice = hero_ref["reference_choice"]
        if reference_policy is None or reference_choice is None:
            base_report["abstention_reason"] = "unsupported_reference_unavailable"
            base_report["full_conditional_best_ev"] = full_ev
            base_report["full_conditional_choice"] = full_choice
            output.append(base_report)
            continue
        reference_ev = sum(
            (
                reference_policy[action] * action_ev[action]
                for action in actions
            ),
            ZERO,
        )
        baseline_ev = sum(
            (
                baseline_distribution[action] * action_ev[action]
                for action in actions
            ),
            ZERO,
        )
        if arm == "frozen_equilibrium_reference":
            choice = reference_choice
            candidate_ev = reference_ev
            policy_probabilities = reference_policy
            tied = hero_ref["reference_choice_tied"]
        else:
            estimates, unavailable = row_feature_estimates(
                arm, context, model, row, nominal_model, nominal_row,
                hero_ref, mode,
            )
            if estimates is None:
                base_report["abstention_reason"] = unavailable
                base_report["full_conditional_best_ev"] = full_ev
                base_report["full_conditional_choice"] = full_choice
                output.append(base_report)
                continue
            assert safety_margin is not None
            choice, tied = choose_with_margin(estimates, actions, ties, safety_margin)
            candidate_ev = action_ev[choice]
            policy_probabilities = {
                action: (ONE if action == choice else ZERO) for action in actions
            }
        assert candidate_ev is not None
        local_regret = full_ev - candidate_ev
        if local_regret < ZERO:
            fail("exact local regret must not be negative")
        signed_delta = candidate_ev - reference_ev
        policy_loss = reference_ev - candidate_ev
        relative_loss, relative_status = relative_policy_loss(
            reference_ev, candidate_ev, ties,
        )
        decision_flip = (
            choice != reference_choice and abs(signed_delta) > ties
        )
        base_report.update({
            "status": "covered",
            "choice": choice,
            "choice_tied_within_tolerance": tied,
            "policy_probabilities": policy_probabilities,
            "candidate_ev": candidate_ev,
            "reference_ev": reference_ev,
            "baseline_ev": baseline_ev,
            "full_conditional_best_ev": full_ev,
            "full_conditional_choice": full_choice,
            "local_regret": local_regret,
            "signed_ev_delta_vs_reference": signed_delta,
            "policy_loss_vs_reference": policy_loss,
            "relative_policy_loss_vs_reference": relative_loss,
            "relative_policy_loss_status": relative_status,
            "decision_flip_vs_reference": decision_flip,
            "ev_gap_best_vs_second": gap,
            "exact_tie": exact_tie,
            "stratum": stratum,
            "within_non_inferiority_margin": local_regret <= margin_limit,
            "within_absolute_loss_ceiling": local_regret <= ceiling,
        })
        output.append(base_report)
    return output


def aggregate_rows(rows: list[dict[str, Any]], ties: Fraction,
                   minimum_coverage: Fraction, margin_limit: Fraction,
                   ceiling: Fraction) -> dict[str, Any]:
    total_weight = sum((row["row_weight"] for row in rows), ZERO)
    covered = [row for row in rows if row["status"] == "covered"]
    covered_weight = sum((row["row_weight"] for row in covered), ZERO)
    abstained = [row for row in rows if row["status"] != "covered"]
    coverage = covered_weight / total_weight if total_weight > ZERO else ZERO

    def weighted_mean(field: str, subset: list[dict[str, Any]] | None = None
                      ) -> Fraction | None:
        selected = covered if subset is None else subset
        weight_sum = sum((row["row_weight"] for row in selected), ZERO)
        if weight_sum <= ZERO:
            return None
        return sum(
            (row["row_weight"] * row[field] for row in selected), ZERO,
        ) / weight_sum

    def weighted_rate(field: str, subset: list[dict[str, Any]] | None = None
                      ) -> Fraction | None:
        selected = covered if subset is None else subset
        weight_sum = sum((row["row_weight"] for row in selected), ZERO)
        if weight_sum <= ZERO:
            return None
        return sum(
            (row["row_weight"] for row in selected if row[field]), ZERO,
        ) / weight_sum

    candidate_ev = weighted_mean("candidate_ev")
    reference_ev = weighted_mean("reference_ev")
    baseline_ev = weighted_mean("baseline_ev")
    full_ev = weighted_mean("full_conditional_best_ev")
    local_regret = weighted_mean("local_regret")
    signed_delta = weighted_mean("signed_ev_delta_vs_reference")
    reference_minus_candidate = (
        reference_ev - candidate_ev
        if reference_ev is not None and candidate_ev is not None else None
    )
    if reference_minus_candidate is None:
        relative_loss = None
        relative_status = "inconclusive_missing_ev"
    elif reference_minus_candidate == ZERO:
        relative_loss = ZERO
        relative_status = "resolved_equal_policy_value"
    elif reference_ev is not None and abs(reference_ev) <= ties:
        relative_loss = None
        relative_status = "inconclusive_zero_reference_ev_denominator"
    elif reference_ev is not None and reference_minus_candidate is not None:
        relative_loss = reference_minus_candidate / abs(reference_ev)
        relative_status = "resolved"
    else:
        relative_loss = None
        relative_status = "inconclusive_missing_ev"

    recovery_numerator = (
        candidate_ev - baseline_ev
        if candidate_ev is not None and baseline_ev is not None else None
    )
    recovery_denominator = (
        reference_ev - baseline_ev
        if reference_ev is not None and baseline_ev is not None else None
    )
    if recovery_denominator is None or recovery_numerator is None:
        recovery = {
            "status": "inconclusive_missing_ev",
            "ratio": None,
            "numerator_candidate_minus_baseline_ev": recovery_numerator,
            "denominator_reference_minus_baseline_ev": recovery_denominator,
        }
    elif recovery_denominator > ties:
        recovery = {
            "status": "resolved",
            "ratio": recovery_numerator / recovery_denominator,
            "numerator_candidate_minus_baseline_ev": recovery_numerator,
            "denominator_reference_minus_baseline_ev": recovery_denominator,
        }
    elif abs(recovery_denominator) <= ties:
        recovery = {
            "status": "inconclusive_denominator_not_above_tolerance",
            "ratio": None,
            "numerator_candidate_minus_baseline_ev": recovery_numerator,
            "denominator_reference_minus_baseline_ev": recovery_denominator,
        }
    else:
        recovery = {
            "status": "inconclusive_nonpositive_denominator",
            "ratio": None,
            "numerator_candidate_minus_baseline_ev": recovery_numerator,
            "denominator_reference_minus_baseline_ev": recovery_denominator,
        }

    max_row_local_regret = max(
        (row["local_regret"] for row in covered), default=None,
    )
    within_margin = (
        local_regret <= margin_limit if local_regret is not None else None
    )
    within_ceiling = (
        max_row_local_regret <= ceiling
        if max_row_local_regret is not None else None
    )
    if not covered or coverage < minimum_coverage:
        non_inferiority_status = "inconclusive"
    elif within_margin and within_ceiling:
        non_inferiority_status = "pass"
    else:
        non_inferiority_status = "fail"

    strata_reports: dict[str, Any] = {}
    for stratum in STRATA:
        subset = [row for row in covered if row["stratum"] == stratum]
        subset_weight = sum((row["row_weight"] for row in subset), ZERO)
        strata_reports[stratum] = {
            "row_count": len(subset),
            "weight": subset_weight,
            "weight_share_of_covered": (
                subset_weight / covered_weight if covered_weight > ZERO else None
            ),
            "weighted_local_regret": weighted_mean("local_regret", subset),
            "weighted_signed_ev_delta_vs_reference": weighted_mean(
                "signed_ev_delta_vs_reference", subset,
            ),
            "weighted_decision_flip_rate": weighted_rate(
                "decision_flip_vs_reference", subset,
            ),
            "max_local_regret": max(
                (row["local_regret"] for row in subset), default=None,
            ),
        }

    return {
        "total_row_count": len(rows),
        "covered_row_count": len(covered),
        "abstained_row_count": len(abstained),
        "abstained_row_ids": [row["row_id"] for row in abstained],
        "abstention_reasons": sorted({
            row["abstention_reason"] for row in abstained
            if row["abstention_reason"] is not None
        }),
        "total_row_weight": total_weight,
        "covered_row_weight": covered_weight,
        "coverage": coverage,
        "meets_minimum_coverage": coverage >= minimum_coverage,
        "weighted_candidate_ev": candidate_ev,
        "weighted_reference_ev": reference_ev,
        "weighted_baseline_ev": baseline_ev,
        "weighted_full_conditional_best_ev": full_ev,
        "weighted_local_regret": local_regret,
        "weighted_signed_ev_delta_vs_reference": signed_delta,
        "weighted_policy_loss_vs_reference": reference_minus_candidate,
        "weighted_relative_policy_loss_vs_reference": relative_loss,
        "relative_policy_loss_status": relative_status,
        "decision_flip_count": sum(
            1 for row in covered if row["decision_flip_vs_reference"]
        ),
        "weighted_decision_flip_rate": weighted_rate(
            "decision_flip_vs_reference",
        ),
        "exact_tie_count": sum(1 for row in covered if row["exact_tie"]),
        "max_row_local_regret": max_row_local_regret,
        "non_inferiority": {
            "status": non_inferiority_status,
            "within_non_inferiority_margin": within_margin,
            "within_absolute_loss_ceiling": within_ceiling,
            "non_inferiority_margin_ev": margin_limit,
            "absolute_loss_ceiling_ev": ceiling,
            "minimum_coverage": minimum_coverage,
        },
        "baseline_relative_recovery": recovery,
        "strata": strata_reports,
    }


def tune_safety_margins(campaign: dict[str, Any],
                        context_references: dict[str, dict[str, Any]]
                        ) -> dict[str, dict[str, Any]]:
    grid = campaign["tuning"]["safety_margin_grid"]
    tuning: dict[str, dict[str, Any]] = {}
    for arm in CANDIDATE_ARMS:
        per_margin: list[dict[str, Any]] = []
        for margin in grid:
            total_weight = ZERO
            total_value = ZERO
            covered_rows = 0
            for context in campaign["contexts"]:
                if context["context_split"] != "development":
                    continue
                inner = context["report"]
                model = next(
                    item for item in inner["models"]
                    if item["model_split"] == "nominal"
                )
                rows = evaluate_arm_rows(
                    arm, "adaptation", context, model, model,
                    context_references[context["context_id"]], margin, campaign,
                )
                for row in rows:
                    if row["status"] != "covered":
                        continue
                    covered_rows += 1
                    total_weight += row["row_weight"]
                    total_value += row["row_weight"] * row["candidate_ev"]
            per_margin.append({
                "safety_margin": margin,
                "covered_row_count": covered_rows,
                "covered_row_weight": total_weight,
                "development_nominal_weighted_ev": (
                    total_value / total_weight if total_weight > ZERO else None
                ),
            })
        available = [
            item for item in per_margin
            if item["development_nominal_weighted_ev"] is not None
        ]
        if not available:
            selected = per_margin[0]
            tuning_status = "inconclusive_no_covered_development_rows"
        else:
            selected = available[0]
            for candidate in available[1:]:
                if (candidate["development_nominal_weighted_ev"] >
                        selected["development_nominal_weighted_ev"]):
                    selected = candidate
            tuning_status = "selected_on_development_nominal_models"
        tuning[arm] = {
            "tuning_status": tuning_status,
            "selected_safety_margin": selected["safety_margin"],
            "tuning_states_examined": len(per_margin),
            "max_tuning_states": campaign["tuning"]["max_tuning_states"],
            "feature_dimensions": list(ARM_FEATURES[arm]),
            "realized_feature_count": len(ARM_FEATURES[arm]),
            "max_feature_dimensions": campaign["tuning"]["max_feature_dimensions"],
            "feature_exclusions": list(ARM_EXCLUSIONS[arm]),
            "development_nominal_evaluations": per_margin,
            "tuning_scope": (
                "development contexts and nominal models only; frozen before "
                "held_out context/model evaluation"
            ),
        }
    return tuning


def evaluate_campaign(campaign: dict[str, Any]) -> dict[str, Any]:
    context_references = {
        context["context_id"]: compute_context_reference(context)
        for context in campaign["contexts"]
    }
    tuning = tune_safety_margins(campaign, context_references)
    ties = campaign["contexts"][0]["campaign"]["tie_tolerance"]
    minimum_coverage = campaign["minimum_coverage"]
    margin_limit = campaign["non_inferiority_margin_ev"]
    ceiling = campaign["absolute_loss_ceiling_ev"]

    context_reports: list[dict[str, Any]] = []
    collected: list[dict[str, Any]] = []
    unsupported_cases: list[str] = []
    inconclusive_cases: list[str] = []
    for context in campaign["contexts"]:
        inner = context["campaign"]
        inner_report = context["report"]
        reference = context_references[context["context_id"]]
        nominal_model = next(
            model for model in inner_report["models"]
            if model["model_split"] == "nominal"
        )
        models_output: list[dict[str, Any]] = []
        for model in inner_report["models"]:
            evaluations: dict[str, Any] = {}
            for mode in ("fixed", "adaptation"):
                arm_reports: dict[str, Any] = {}
                for arm in ARMS:
                    margin = (
                        None if arm == "frozen_equilibrium_reference"
                        else tuning[arm]["selected_safety_margin"]
                    )
                    rows = evaluate_arm_rows(
                        arm, mode, context, model, nominal_model, reference,
                        margin, campaign,
                    )
                    summary = aggregate_rows(
                        rows, ties, minimum_coverage, margin_limit, ceiling,
                    )
                    arm_reports[arm] = {"summary": summary, "rows": rows}
                    for row in rows:
                        collected.append({
                            "context_id": context["context_id"],
                            "context_split": context["context_split"],
                            "model_id": model["model_id"],
                            "model_split": model["model_split"],
                            "mode": mode,
                            "arm": arm,
                            "row": row,
                        })
                    if summary["abstained_row_count"] > 0:
                        unsupported_cases.append(
                            f"{context['context_id']}/{model['model_id']}/"
                            f"{mode}/{arm}: {summary['abstained_row_count']} "
                            "abstained rows"
                        )
                    if summary["baseline_relative_recovery"]["status"].startswith(
                            "inconclusive"):
                        inconclusive_cases.append(
                            f"{context['context_id']}/{model['model_id']}/"
                            f"{mode}/{arm}: recovery "
                            f"{summary['baseline_relative_recovery']['status']}"
                        )
                    if summary["non_inferiority"]["status"] == "inconclusive":
                        inconclusive_cases.append(
                            f"{context['context_id']}/{model['model_id']}/"
                            f"{mode}/{arm}: non-inferiority inconclusive "
                            f"(coverage {summary['coverage']})"
                        )
                evaluations[mode] = arm_reports
            models_output.append({
                "model_id": model["model_id"],
                "model_split": model["model_split"],
                "aggregate_response_frequencies": model["aggregate_response_frequencies"],
                "fixed_evaluation": evaluations["fixed"],
                "adaptation_evaluation": evaluations["adaptation"],
            })
        context_board = "".join(card_text(card) for card in inner["board"])
        context_dead = "".join(card_text(card) for card in inner["dead"])
        public_reference_heroes = {
            hero_id: {
                key: value for key, value in hero_ref.items()
                if not key.startswith("nuts_only_")
            }
            for hero_id, hero_ref in reference["hero_references"].items()
        }
        context_reports.append({
            "context_id": context["context_id"],
            "context_split": context["context_split"],
            "board_family": context["board_family"],
            "range_family": context["range_family"],
            "context_sha256": inner["context_sha256"],
            "model_set_sha256": inner["model_set_sha256"],
            "source_campaign_sha256": context["source_campaign_sha256"],
            "board": context_board,
            "dead": context_dead,
            "actions": inner["actions"],
            "response_actions": inner["response_actions"],
            "pot": inner["pot"],
            "stack": inner["stack"],
            "rake": inner["rake"],
            "effective_pot": inner["effective_pot"],
            "hero_reach": inner["hero_reach"],
            "tie_tolerance": inner["tie_tolerance"],
            "top_rank_opponent_combo_ids": reference["top_rank_opponent_combo_ids"],
            "top_rank_total_reference_weight":
                reference["top_rank_total_reference_weight"],
            "reference_equilibrium": {
                "scope": (
                    "reduced one-decision normal-form game with opponent pure "
                    "fold/call/raise columns and compatible-range average showdown"
                ),
                "all_certificates_hold": reference["all_reference_certificates_hold"],
                "hero_references": public_reference_heroes,
            },
            "models": models_output,
        })

    def summarize_groups(key_fields: tuple[str, ...]) -> dict[str, Any]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for item in collected:
            key = "/".join(str(item[field]) for field in key_fields)
            groups.setdefault(key, []).append(item)
        summary: dict[str, Any] = {}
        for key, items in sorted(groups.items()):
            by_mode: dict[str, Any] = {}
            for mode in ("fixed", "adaptation"):
                by_arm: dict[str, Any] = {}
                for arm in ARMS:
                    rows = [
                        item["row"] for item in items
                        if item["mode"] == mode and item["arm"] == arm
                    ]
                    if rows:
                        by_arm[arm] = aggregate_rows(
                            rows, ties, minimum_coverage, margin_limit, ceiling,
                        )
                by_mode[mode] = by_arm
            summary[key] = by_mode
        return summary

    context_split_summary = summarize_groups(("context_split",))
    model_split_summary = summarize_groups(("model_split",))
    combined_split_summary = summarize_groups(("context_split", "model_split"))

    validation = {
        "all_contexts_same_actions": True,
        "all_contexts_same_economic_parameters": True,
        "development_and_held_out_board_range_families_distinct": True,
        "tuning_scope_development_nominal_only": True,
        "tuning_budget_matched_across_candidate_arms": len({
            tuning[arm]["max_tuning_states"] for arm in CANDIDATE_ARMS
        }) == 1 and len({
            tuning[arm]["tuning_states_examined"] for arm in CANDIDATE_ARMS
        }) == 1,
        "feature_budget_matched_across_candidate_arms": len({
            tuning[arm]["max_feature_dimensions"] for arm in CANDIDATE_ARMS
        }) == 1,
        "all_candidate_features_within_budget": all(
            tuning[arm]["realized_feature_count"] <=
            campaign["tuning"]["max_feature_dimensions"]
            for arm in CANDIDATE_ARMS
        ),
        "reference_certificates_hold": all(
            reference["all_reference_certificates_hold"]
            for reference in context_references.values()
        ),
        "held_out_context_ids": [
            context["context_id"] for context in campaign["contexts"]
            if context["context_split"] == "held_out"
        ],
        "held_out_model_ids": [
            model["model_id"]
            for context in campaign["contexts"]
            for model in context["campaign"]["models"]
            if model["model_split"] in {"held_out", "misspecified"}
        ],
        "fixed_models_separate_from_adaptation": True,
        "unsupported_cases": unsupported_cases,
        "inconclusive_cases": inconclusive_cases,
    }
    scope = {
        "offline_research_adapter": True,
        "bounded_synthetic_plo4_river_contexts": True,
        "exact_rational_arithmetic": True,
        "fixed_and_bounded_adaptation_separate": True,
        "in_domain_and_held_out_contexts_separate": True,
        "held_out_model_families_reported": True,
        "blocker_blind_arm_excludes_all_blocker_features": True,
        "nuts_only_arm_excludes_fold_removal_and_unblocker_effects": True,
        "full_conditional_feature_policy_not_clairvoyant": True,
        "retained_value_semantics_reused": True,
        "scorecard_semantics_reused": (
            "matched bounded tuning/feature budgets; no C scorecard artifact is "
            "claimed for this Python fixture"
        ),
        "reference_equilibrium_scope": (
            "exact reduced one-decision normal-form game; not a full-tree PLO4 "
            "equilibrium certificate"
        ),
        "independent_full_game_best_response": (
            "unsupported_in_this_adapter; reuse #555 bounded PLO4 BR study"
        ),
        "new_cfr_engine": False,
        "runtime_dependency_added": False,
        "population_validity": False,
        "live_assistance": False,
        "global_equilibrium_claim": False,
        "global_strategy_improvement": False,
    }
    unsupported_cases.extend([
        (
            "full-tree PLO4 equilibrium quality is not certified here; the "
            "reference policy is exact only for the declared reduced one-decision "
            "normal-form game"
        ),
        (
            "candidate heuristics are deterministic bounded policies over declared "
            "features; no C scorecard artifact or out-of-sample solver transfer is "
            "claimed"
        ),
        (
            "held_out contexts and model splits are declared synthetic fixtures; "
            "they do not establish population validity or transfer to other games"
        ),
    ])
    report = {
        "schema": REPORT_SCHEMA,
        "campaign_id": campaign["campaign_id"],
        "campaign_sha256": campaign["campaign_sha256"],
        "variant": campaign["variant"],
        "near_indifference_gap": campaign["near_indifference_gap"],
        "non_inferiority_margin_ev": campaign["non_inferiority_margin_ev"],
        "absolute_loss_ceiling_ev": campaign["absolute_loss_ceiling_ev"],
        "minimum_coverage": campaign["minimum_coverage"],
        "baseline": campaign["baseline"],
        "tuning": tuning,
        "contexts": context_reports,
        "context_split_summary": context_split_summary,
        "model_split_summary": model_split_summary,
        "combined_split_summary": combined_split_summary,
        "validation": validation,
        "scope": scope,
    }
    return report


def to_json(value: Any) -> Any:
    if isinstance(value, Fraction):
        return float(value)
    if isinstance(value, dict):
        return {key: to_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [to_json(item) for item in value]
    if isinstance(value, tuple):
        return [to_json(item) for item in value]
    return value


def run_campaign(path: Path) -> dict[str, Any]:
    campaign, _ = read_campaign(path)
    return to_json(evaluate_campaign(campaign))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = run_campaign(args.campaign.resolve())
        rendered = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            if output == args.campaign.resolve():
                fail("report output must not overwrite the campaign")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except (CampaignError, blocker.CampaignError) as error:
        print(f"river blocker ablation: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
