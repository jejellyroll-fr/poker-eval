"""Pure exercise selection and assessment rules for verified knowledge bundles."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from research.strategy_knowledge.domain import BundleError, verify_bundle

PLAN_SCHEMA = "pe-strategy-practice-plan/v1"
SESSION_SCHEMA = "pe-strategy-practice-session/v1"
PROTOCOL_SCHEMA = "pe-strategy-practice-protocol/v1"
CATEGORIES = (
    "frequency_memory", "high_reach_material_ev_loss", "near_indifference", "high_cost_rare_error",
    "blocker_draw_contrast", "context_counterexample",
)
SELECTION_MODES = ("adaptive", "fixed_curriculum", "uniform_random", "ev_only")
SCHEDULE_SIMULATION_SCHEMA = "pe-strategy-practice-schedule-simulation/v1"
SCHEDULE_POLICIES = SELECTION_MODES


class PracticeError(ValueError):
    """Invalid source bundle, selection request, or assessment response."""


def _canonical(value: Mapping[str, Any]) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise PracticeError("practice artifact contains invalid canonical JSON") from error


def _digest(value: Mapping[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value)).hexdigest()


def _number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PracticeError(f"{label} must be finite")
    return float(value)


def _row_local_metrics(row: Mapping[str, Any]) -> dict[str, Any]:
    ev = row.get("conditional_action_ev")
    probs = row.get("action_probabilities")
    if not isinstance(ev, list) or not isinstance(probs, list) or len(ev) != len(probs):
        raise PracticeError("verified source row has malformed action vectors")
    if not ev or any(value is None for value in ev):
        return {"ev_status": "unavailable", "local_loss": None,
                "best_action_ids": [], "best_action_gap": None}
    values = [_number(value, "conditional action EV") for value in ev]
    best = max(values)
    best_ids = [index for index, value in enumerate(values) if value == best]
    ordered = sorted(values, reverse=True)
    policy_value = sum(_number(p, "action probability") * value
                       for p, value in zip(probs, values))
    return {"ev_status": "available", "local_loss": max(0.0, best - policy_value),
            "best_action_ids": best_ids,
            "best_action_gap": ordered[0] - ordered[1] if len(ordered) > 1 else None}


def _bundle_index(bundles: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Mapping[str, Any]], dict[tuple[str, str], Mapping[str, Any]]]:
    by_hash: dict[str, Mapping[str, Any]] = {}
    rows: dict[tuple[str, str], Mapping[str, Any]] = {}
    for bundle in bundles:
        try:
            verify_bundle(bundle)
        except BundleError as error:
            raise PracticeError(f"source knowledge bundle failed verification: {error}") from error
        bundle_hash = bundle["bundle_sha256"]
        if bundle_hash in by_hash:
            continue
        by_hash[bundle_hash] = bundle
        for row in bundle["evidence"]["rows"]:
            key = (bundle_hash, row["evidence_id"])
            if key in rows:
                raise PracticeError("duplicate evidence identity in verified bundles")
            rows[key] = row
    if not by_hash:
        raise PracticeError("at least one verified knowledge bundle is required")
    return by_hash, rows


def _exercise_id(bundle_hashes: Sequence[str], category: str, evidence_ids: Sequence[str],
                 seed: int, exercise_split: str = "practice") -> str:
    return _digest({"schema": "pe-practice-exercise-id/v1", "bundles": list(bundle_hashes),
                    "category": category, "evidence": list(evidence_ids), "seed": seed,
                    "split": exercise_split})


def _source_exercise(bundle: Mapping[str, Any], row: Mapping[str, Any], category: str,
                     seed: int, ev_units: str | None,
                     exercise_split: str = "practice") -> dict[str, Any]:
    context = bundle["context"]
    metrics = _row_local_metrics(row)
    actions = context["legal_actions"]
    if metrics["ev_status"] == "unavailable":
        explanation = {
            "basis": "source action frequencies only",
            "text": "Recall the mixed action frequencies. Conditional EV is unavailable, "
                    "so this exercise does not score the economic choice.",
        }
    elif category == "near_indifference":
        explanation = {
            "basis": "conditional action EV and source mix",
            "text": f"The best two action EVs differ by {metrics['best_action_gap']} {ev_units}; "
                    "compare the near-indifferent alternatives with the source mix.",
        }
    else:
        explanation = {
            "basis": "reach-weighted local action EV evidence",
            "text": f"The source mix has {metrics['local_loss']} {ev_units} of local regret "
                    "on this row versus its best conditional action. This is local evidence, "
                    "not a global strategy or causal claim.",
        }
    difficulty = {
        "frequency_memory": 1,
        "near_indifference": 2,
        "high_cost_rare_error": 4,
        "blocker_draw_contrast": 3,
        "context_counterexample": 3,
    }.get(category)
    if category == "high_reach_material_ev_loss":
        difficulty = min(5, 2 + int((metrics["local_loss"] or 0) > 0))
    return {
        "exercise_id": _exercise_id([bundle["bundle_sha256"]], category,
                                     [row["evidence_id"]], seed, exercise_split),
        "category": category,
        "answer_mode": "frequency_and_decision",
        "context_hash": context["decision_context_hash"],
        "source_bundle_sha256": bundle["bundle_sha256"],
        "evidence_ids": [row["evidence_id"]],
        "row_index": row["row_index"],
        "hand_mask": row["hand_mask"],
        "legal_actions": actions,
        "target_action_probabilities": row["action_probabilities"],
        "conditional_action_ev": row["conditional_action_ev"],
        "ev_status": metrics["ev_status"],
        "ev_units": ev_units if metrics["ev_status"] == "available" else None,
        "local_loss": metrics["local_loss"],
        "best_action_ids": metrics["best_action_ids"],
        "best_action_gap": metrics["best_action_gap"],
        "reach_weight": row["reach_weight"],
        "difficulty": difficulty,
        "explanation": explanation,
        "included_in_weighted_aggregates": row["reach_weight"] > 0 and metrics["ev_status"] == "available",
    }


def _candidate_order(candidate: Any, category: str, selection_mode: str, seed: int) -> Any:
    if selection_mode in ("adaptive", "ev_only"):
        return candidate[0]
    value = candidate[1]
    if category in ("blocker_draw_contrast", "context_counterexample"):
        identity = [list(item) for item in value]
    else:
        identity = list(value)
    if selection_mode == "fixed_curriculum":
        return identity
    return _digest({"seed": seed, "category": category, "identity": identity})


def _validate_families(family_assignments: Mapping[str, Any], rows: Mapping[tuple[str, str], Mapping[str, Any]],
                       heldout_families: set[str]) -> tuple[dict[tuple[str, str], str], dict[str, Any]]:
    split_by_source: dict[tuple[str, str], str] = {}
    training_families: set[str] = set()
    assessment_families: set[str] = set(heldout_families)
    for identity, assignment in family_assignments.items():
        if not isinstance(assignment, Mapping):
            raise PracticeError("family assignments must be objects")
        bundle_hash, evidence_id = identity.split("#", 1) if "#" in identity else ("", "")
        key = (bundle_hash, evidence_id)
        if key not in rows:
            raise PracticeError("family assignment references unknown source evidence")
        family = assignment.get("family_id")
        split = assignment.get("split")
        if not isinstance(family, str) or not family.strip() or split not in ("practice", "assessment"):
            raise PracticeError("family assignment requires family_id and practice/assessment split")
        related = assignment.get("related_family_ids", [])
        if (not isinstance(related, list) or
                any(not isinstance(item, str) or not item.strip() for item in related)):
            raise PracticeError("related family identifiers must be a list of non-empty strings")
        split_by_source[key] = split
        target_families = training_families if split == "practice" else assessment_families
        target_families.update({family, *related})
    overlap = training_families & assessment_families
    if overlap:
        raise PracticeError("board/tree/range families leak across practice and assessment splits")
    if not assessment_families:
        raise PracticeError("at least one held-out assessment family must be declared")
    return split_by_source, {
        "status": "verified_disjoint",
        "practice_families": sorted(training_families),
        "assessment_families": sorted(assessment_families),
    }


def build_exercise_set(
    bundles: Sequence[Mapping[str, Any]], *, seed: int, session_budget: int,
    quotas: Mapping[str, int], family_assignments: Mapping[str, Any],
    heldout_families: Sequence[str] = (), min_material_loss: float = 0.0,
    rare_reach_fraction: float = 0.1, min_rare_cost: float = 0.0,
    near_indifference_max_gap: float = 0.0,
    annotated_pairs: Sequence[Mapping[str, Any]] = (),
    exercise_split: str = "practice",
    selection_mode: str = "adaptive",
) -> dict[str, Any]:
    """Select a reproducible, non-overlapping set from verified bundle rows.

    Pair exercises require explicit annotations that identify their changed
    feature and controlled fields. The selector never infers causality from two
    different hands or decision contexts.
    """
    if isinstance(seed, bool) or seed < 0 or session_budget <= 0:
        raise PracticeError("seed must be nonnegative and session budget positive")
    if exercise_split not in ("practice", "assessment"):
        raise PracticeError("exercise split must be practice or assessment")
    if selection_mode not in SELECTION_MODES:
        raise PracticeError("unsupported practice selection mode")
    if set(quotas) - set(CATEGORIES):
        raise PracticeError("exercise quotas contain an unsupported category")
    normalized_quotas = {category: quotas.get(category, 0) for category in CATEGORIES}
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in normalized_quotas.values()):
        raise PracticeError("exercise quotas must be nonnegative integers")
    if sum(normalized_quotas.values()) > session_budget:
        raise PracticeError("category quotas exceed the session budget")
    if selection_mode == "ev_only" and any(
        normalized_quotas[category] for category in CATEGORIES
        if category not in ("high_reach_material_ev_loss", "high_cost_rare_error")
    ):
        raise PracticeError("EV-only schedules may select only economic-loss categories")
    min_material_loss = _number(min_material_loss, "minimum material loss")
    rare_reach_fraction = _number(rare_reach_fraction, "rare reach fraction")
    min_rare_cost = _number(min_rare_cost, "minimum rare cost")
    near_indifference_max_gap = _number(near_indifference_max_gap, "near-indifference gap")
    if min_material_loss < 0 or not 0 <= rare_reach_fraction <= 1 or min_rare_cost < 0 or near_indifference_max_gap < 0:
        raise PracticeError("selection thresholds are outside their valid range")
    by_hash, row_index = _bundle_index(bundles)
    split_by_source, leakage = _validate_families(family_assignments, row_index, set(heldout_families))
    if not any(split == exercise_split for split in split_by_source.values()):
        raise PracticeError(f"at least one source family must be assigned to {exercise_split}")
    used_evidence: set[tuple[str, str]] = set()
    selected: list[dict[str, Any]] = []
    coverage: dict[str, dict[str, int]] = {}
    candidates: dict[str, list[Any]] = {category: [] for category in CATEGORIES}
    total_reach_by_bundle = {
        bundle_hash: sum(float(row["reach_weight"]) for row in bundle["evidence"]["rows"])
        for bundle_hash, bundle in by_hash.items()
    }
    for identity, row in row_index.items():
        if split_by_source.get(identity) != exercise_split:
            continue
        bundle = by_hash[identity[0]]
        reach = float(row["reach_weight"])
        total_reach = total_reach_by_bundle[identity[0]]
        reach_share = reach / total_reach if total_reach > 0 else 0.0
        metrics = _row_local_metrics(row)
        loss = metrics["local_loss"]
        tie_break = _digest({"seed": seed, "identity": list(identity)})
        if metrics["ev_status"] == "unavailable":
            candidates["frequency_memory"].append(((-reach, tie_break, identity), identity))
        if loss is not None and loss > 0 and loss >= min_material_loss and reach > 0:
            candidates["high_reach_material_ev_loss"].append(((-reach * loss, -reach, tie_break, identity), identity))
            if reach_share <= rare_reach_fraction and reach * loss >= min_rare_cost:
                candidates["high_cost_rare_error"].append(((-reach * loss, reach, tie_break, identity), identity))
        gap = metrics["best_action_gap"]
        if gap is not None and gap <= near_indifference_max_gap:
            candidates["near_indifference"].append(((gap, -reach, tie_break, identity), identity))

    for pair in annotated_pairs:
        if not isinstance(pair, Mapping):
            raise PracticeError("annotated pair must be an object")
        category = pair.get("category")
        if category not in ("blocker_draw_contrast", "context_counterexample"):
            raise PracticeError("annotated pair category is unsupported")
        left = pair.get("left")
        right = pair.get("right")
        if not isinstance(left, Mapping) or not isinstance(right, Mapping):
            raise PracticeError("annotated pair requires two evidence references")
        li = (str(left.get("bundle_sha256")), str(left.get("evidence_id")))
        ri = (str(right.get("bundle_sha256")), str(right.get("evidence_id")))
        if li not in row_index or ri not in row_index or li == ri:
            raise PracticeError("annotated pair references unknown or duplicate evidence")
        if any(split_by_source.get(identity) != exercise_split for identity in (li, ri)):
            raise PracticeError("contrastive exercise evidence must match the selected split")
        changed = pair.get("changed_features")
        controlled = pair.get("controlled_fields")
        if not isinstance(changed, list) or not changed or not isinstance(controlled, list):
            raise PracticeError("contrastive pair must declare changed and controlled fields")
        feature_values: list[Mapping[str, Any]] = []
        for identity, side in ((li, left), (ri, right)):
            artifact = next((item for item in by_hash[identity[0]]["evidence"]["artifacts"]
                             if item.get("artifact_id") == side.get("feature_artifact_id")), None)
            if (not isinstance(artifact, Mapping) or artifact.get("kind") != "hand_features" or
                    artifact.get("sha256") != side.get("feature_artifact_sha256")):
                raise PracticeError("contrastive features require a linked hand_features evidence artifact")
            feature_content = artifact.get("content")
            if not isinstance(feature_content, Mapping):
                raise PracticeError("hand feature artifact content is invalid")
            feature_row = next((item for item in feature_content.get("observations", [])
                                if item.get("evidence_id") == identity[1]), None)
            if (not isinstance(feature_row, Mapping) or
                    feature_row.get("hand_mask") != row_index[identity].get("hand_mask") or
                    not isinstance(feature_row.get("features"), Mapping)):
                raise PracticeError("hand feature artifact does not match the cited evidence row")
            feature_values.append(feature_row["features"])
        if any(field not in feature_values[0] or field not in feature_values[1] or
               feature_values[0][field] == feature_values[1][field] for field in changed):
            raise PracticeError("declared contrast feature does not differ in the cited rows")
        if any(field not in feature_values[0] or field not in feature_values[1] or
               feature_values[0][field] != feature_values[1][field] for field in controlled):
            raise PracticeError("contrast pair changes a declared controlled field")
        if category == "blocker_draw_contrast" and not set(changed) & {"blocker", "draw"}:
            raise PracticeError("blocker/draw pair does not identify a blocker or draw feature")
        if category == "context_counterexample":
            if li[0] == ri[0] or not controlled:
                raise PracticeError("context counterexamples require distinct contexts and controls")
            if by_hash[li[0]]["context"]["decision_context_hash"] == by_hash[ri[0]]["context"]["decision_context_hash"]:
                raise PracticeError("context counterexample must differ in decision context")
        priority = _digest({"seed": seed, "pair": pair})
        candidates[category].append(((priority,), (li, ri), pair, feature_values))

    # Fill the most constrained quotas first so an overlapping candidate does
    # not consume the only evidence available to a later category.
    category_order = sorted(
        CATEGORIES,
        key=lambda category: (
            len(candidates[category]) / normalized_quotas[category]
            if normalized_quotas[category] else float("inf"),
            CATEGORIES.index(category),
        ),
    )
    for category in category_order:
        available = len(candidates[category])
        quota = normalized_quotas[category]
        picked = 0
        for candidate in sorted(
            candidates[category],
            key=lambda item: _candidate_order(item, category, selection_mode, seed),
        ):
            if picked >= quota or len(selected) >= session_budget:
                break
            if category in ("blocker_draw_contrast", "context_counterexample"):
                _, identities, annotation, feature_values = candidate
                if any(identity in used_evidence for identity in identities):
                    continue
                refs = []
                for identity in identities:
                    bundle = by_hash[identity[0]]
                    row = row_index[identity]
                    refs.append(_source_exercise(bundle, row, category, seed,
                                                 bundle["source_profile"]["conditional_ev_units"],
                                                 exercise_split))
                exercise = {
                    "exercise_id": _exercise_id([ref["source_bundle_sha256"] for ref in refs], category,
                                                 [ref["evidence_ids"][0] for ref in refs], seed,
                                                 exercise_split),
                    "category": category,
                    "answer_mode": "compare",
                    "source_bundle_sha256s": [ref["source_bundle_sha256"] for ref in refs],
                    "context_hashes": [ref["context_hash"] for ref in refs],
                    "evidence_ids": [ref["evidence_ids"][0] for ref in refs],
                    "feature_artifact_refs": [
                        {"bundle_sha256": identity[0],
                         "artifact_id": side["feature_artifact_id"],
                         "artifact_sha256": side["feature_artifact_sha256"]}
                        for identity, side in zip(identities, (annotation["left"], annotation["right"]))
                    ],
                    "changed_features": list(annotation["changed_features"]),
                    "controlled_fields": list(annotation["controlled_fields"]),
                    "feature_values": [dict(value) for value in feature_values],
                    "causal_claim": "association_only",
                    "difficulty": 3,
                    "explanation": {
                        "basis": "linked hand-feature artifact and controlled contrast",
                        "text": "Compare the declared feature difference while the listed controls match. "
                                "The pair is descriptive and does not establish a causal rule.",
                    },
                }
                used_evidence.update(identities)
            else:
                _, identity = candidate
                if identity in used_evidence:
                    continue
                bundle = by_hash[identity[0]]
                row = row_index[identity]
                exercise = _source_exercise(bundle, row, category, seed,
                                             bundle["source_profile"]["conditional_ev_units"],
                                             exercise_split)
                used_evidence.add(identity)
                identities = (identity,)
            exercise["family_assignments"] = [
                {"bundle_sha256": identity[0], "evidence_id": identity[1],
                 "family_id": family_assignments[f"{identity[0]}#{identity[1]}"]["family_id"],
                 "related_family_ids": list(family_assignments[
                     f"{identity[0]}#{identity[1]}"].get("related_family_ids", [])),
                 "split": exercise_split}
                for identity in identities
            ]
            selected.append(exercise)
            picked += 1
        coverage[category] = {"quota": quota, "available": available,
                              "selected": picked, "shortfall": max(0, quota - picked)}

    plan: dict[str, Any] = {
        "schema": PLAN_SCHEMA,
        "seed": seed,
        "exercise_split": exercise_split,
        "session_budget": session_budget,
        "exercises": selected,
        "coverage": coverage,
        "leakage": leakage,
        "source_bundles": sorted(by_hash),
        "selection_config": {
            "quotas": normalized_quotas,
            "min_material_loss": min_material_loss,
            "rare_reach_fraction": rare_reach_fraction,
            "min_rare_cost": min_rare_cost,
            "near_indifference_max_gap": near_indifference_max_gap,
            "heldout_families": sorted(set(heldout_families)),
            "exercise_split": exercise_split,
            "selection_mode": selection_mode,
        },
        "selection_policy": {
            "material_loss": "positive reach; rank by reach_weight * local_regret",
            "rare_costly": "reach share <= configured threshold and reach-weighted regret >= threshold",
            "near_indifference": "complete action EVs and top-two EV gap <= configured threshold",
            "unknown_ev": "never imputed; economic score unavailable",
            "category_overlap": "one source evidence row is used at most once",
        },
    }
    plan["plan_sha256"] = _digest(plan)
    return plan


def verify_plan(plan: Mapping[str, Any], bundles: Sequence[Mapping[str, Any]]) -> None:
    if plan.get("schema") != PLAN_SCHEMA:
        raise PracticeError("unsupported practice plan schema")
    unhashed = dict(plan)
    digest = unhashed.pop("plan_sha256", None)
    if digest != _digest(unhashed):
        raise PracticeError("practice plan digest mismatch")
    bundle_index, rows = _bundle_index(bundles)
    if sorted(bundle_index) != plan.get("source_bundles"):
        raise PracticeError("practice plan source bundle set is stale")
    if len(plan.get("exercises", [])) > plan.get("session_budget", 0):
        raise PracticeError("practice plan exceeds its declared session budget")
    leakage = plan.get("leakage")
    if (not isinstance(leakage, Mapping) or leakage.get("status") != "verified_disjoint" or
            set(leakage.get("practice_families", [])) & set(leakage.get("assessment_families", []))):
        raise PracticeError("practice plan does not demonstrate disjoint held-out families")
    config = plan.get("selection_config")
    if not isinstance(config, Mapping) or set(config.get("quotas", {})) != set(CATEGORIES):
        raise PracticeError("practice plan selection configuration is incomplete")
    selection_mode = config.get("selection_mode", "adaptive")
    if selection_mode not in SELECTION_MODES:
        raise PracticeError("practice plan selection mode is invalid")
    if selection_mode == "ev_only" and any(
        config["quotas"].get(category, 0) for category in CATEGORIES
        if category not in ("high_reach_material_ev_loss", "high_cost_rare_error")
    ):
        raise PracticeError("EV-only practice plan contains a non-economic category")
    exercise_split = plan.get("exercise_split")
    if exercise_split not in ("practice", "assessment") or config.get("exercise_split") != exercise_split:
        raise PracticeError("practice plan split configuration is invalid")
    used: set[tuple[str, str]] = set()
    exercise_ids: set[str] = set()
    for exercise in plan.get("exercises", []):
        if not isinstance(exercise, Mapping) or exercise.get("exercise_id") in exercise_ids:
            raise PracticeError("practice plan contains a malformed or duplicate exercise")
        exercise_ids.add(exercise["exercise_id"])
        if exercise.get("category") not in CATEGORIES:
            raise PracticeError("practice plan contains an unsupported category")
        bundle_hashes = exercise.get("source_bundle_sha256s") or [exercise.get("source_bundle_sha256")]
        evidence_ids = exercise.get("evidence_ids", [])
        if not evidence_ids or len(bundle_hashes) != len(evidence_ids):
            raise PracticeError("practice exercise evidence references are malformed")
        for evidence_id, bundle_hash in zip(evidence_ids, bundle_hashes):
            key = (bundle_hash, evidence_id)
            if key not in rows or key in used:
                raise PracticeError("practice plan evidence is stale, invalid, or reused")
            used.add(key)
            bundle = bundle_index[bundle_hash]
            if exercise.get("context_hash") not in (None, bundle["context"]["decision_context_hash"]):
                raise PracticeError("practice exercise context hash is stale")
        family_refs = exercise.get("family_assignments")
        if not isinstance(family_refs, list) or len(family_refs) != len(evidence_ids):
            raise PracticeError("practice exercise split provenance is incomplete")
        for ref, bundle_hash, evidence_id in zip(family_refs, bundle_hashes, evidence_ids):
            if (not isinstance(ref, Mapping) or ref.get("bundle_sha256") != bundle_hash or
                    ref.get("evidence_id") != evidence_id or ref.get("split") != exercise_split or
                    ref.get("family_id") not in leakage.get(
                        "practice_families" if exercise_split == "practice" else "assessment_families", [])):
                raise PracticeError("practice exercise family assignment is invalid")
            related = ref.get("related_family_ids", [])
            valid_families = leakage.get(
                "practice_families" if exercise_split == "practice" else "assessment_families", []
            )
            if (not isinstance(related, list) or
                    any(not isinstance(item, str) or item not in valid_families for item in related)):
                raise PracticeError("practice exercise related family assignment is invalid")
        if exercise.get("answer_mode") == "compare":
            context_hashes = [bundle_index[bundle_hash]["context"]["decision_context_hash"]
                              for bundle_hash in bundle_hashes]
            if exercise.get("context_hashes") != context_hashes:
                raise PracticeError("contrastive exercise context references are stale")
            if exercise.get("causal_claim") != "association_only" or exercise.get("difficulty") != 3:
                raise PracticeError("contrastive exercise scope or difficulty is invalid")
            feature_refs = exercise.get("feature_artifact_refs")
            feature_values = exercise.get("feature_values")
            if not isinstance(feature_refs, list) or not isinstance(feature_values, list) or \
                    len(feature_refs) != 2 or len(feature_values) != 2:
                raise PracticeError("contrastive feature evidence is incomplete")
            for index, (ref, bundle_hash, evidence_id) in enumerate(
                    zip(feature_refs, bundle_hashes, evidence_ids)):
                if not isinstance(ref, Mapping):
                    raise PracticeError("contrastive feature artifact reference is malformed")
                if ref.get("bundle_sha256") != bundle_hash:
                    raise PracticeError("contrastive feature artifact bundle reference is stale")
                artifact = next((item for item in bundle_index[bundle_hash]["evidence"]["artifacts"]
                                 if item.get("artifact_id") == ref.get("artifact_id")), None)
                if not isinstance(artifact, Mapping) or artifact.get("sha256") != ref.get("artifact_sha256"):
                    raise PracticeError("contrastive feature artifact digest is invalid")
                feature_row = next((item for item in artifact.get("content", {}).get("observations", [])
                                    if item.get("evidence_id") == evidence_id), None)
                if not isinstance(feature_row, Mapping) or feature_values[index] != feature_row.get("features"):
                    raise PracticeError("contrastive feature values differ from their artifact")
            changed = exercise.get("changed_features")
            controlled = exercise.get("controlled_fields")
            if (not isinstance(changed, list) or not changed or
                    any(field not in feature_values[0] or field not in feature_values[1] or
                        feature_values[0][field] == feature_values[1][field] for field in changed)):
                raise PracticeError("contrastive changed feature is unsupported by its evidence")
            if (not isinstance(controlled, list) or
                    any(field not in feature_values[0] or field not in feature_values[1] or
                        feature_values[0][field] != feature_values[1][field] for field in controlled)):
                raise PracticeError("contrastive controls do not match their evidence")
            if exercise.get("category") == "blocker_draw_contrast" and not set(changed) & {"blocker", "draw"}:
                raise PracticeError("blocker/draw exercise lacks a blocker or draw feature")
            if exercise.get("category") == "context_counterexample" and len(set(context_hashes)) < 2:
                raise PracticeError("context counterexample must use distinct contexts")
            if exercise.get("exercise_id") != _exercise_id(bundle_hashes, exercise["category"],
                                                            evidence_ids, plan["seed"], exercise_split):
                raise PracticeError("contrastive exercise ID does not match its provenance")
        else:
            bundle_hash = exercise.get("source_bundle_sha256")
            row = rows[(bundle_hash, evidence_ids[0])]
            source_bundle = bundle_index[bundle_hash]
            row_metrics = _row_local_metrics(row)
            expected = _source_exercise(
                source_bundle, row, exercise["category"], plan["seed"],
                source_bundle["source_profile"]["conditional_ev_units"],
                exercise_split,
            )
            expected["family_assignments"] = exercise.get("family_assignments")
            if exercise.get("exercise_id") != expected["exercise_id"]:
                raise PracticeError("exercise ID does not match its context and evidence")
            if (exercise.get("context_hash") != source_bundle["context"]["decision_context_hash"] or
                    exercise.get("legal_actions") != source_bundle["context"]["legal_actions"] or
                    exercise.get("row_index") != row.get("row_index") or
                    exercise.get("hand_mask") != row.get("hand_mask") or
                    exercise.get("reach_weight") != row.get("reach_weight") or
                    exercise.get("target_action_probabilities") != row.get("action_probabilities") or
                    exercise.get("conditional_action_ev") != row.get("conditional_action_ev")):
                raise PracticeError("practice exercise values differ from verified source evidence")
            for key, expected in (
                ("ev_status", row_metrics["ev_status"]),
                ("local_loss", row_metrics["local_loss"]),
                ("best_action_ids", row_metrics["best_action_ids"]),
                ("best_action_gap", row_metrics["best_action_gap"]),
                ("included_in_weighted_aggregates",
                 row.get("reach_weight", 0) > 0 and row_metrics["ev_status"] == "available"),
            ):
                if exercise.get(key) != expected:
                    raise PracticeError("practice exercise metric differs from verified source evidence")
            for key in ("difficulty", "explanation"):
                expected_value = _source_exercise(
                    source_bundle, row, exercise["category"], plan["seed"],
                    source_bundle["source_profile"]["conditional_ev_units"], exercise_split,
                )[key]
                if exercise.get(key) != expected_value:
                    raise PracticeError("exercise explanation or difficulty differs from evidence")
            if (exercise.get("ev_status") == "unavailable" and
                    (exercise.get("local_loss") is not None or exercise.get("ev_units") is not None)):
                raise PracticeError("unknown EV exercise must remain unavailable")
    coverage = plan.get("coverage")
    if not isinstance(coverage, Mapping) or set(coverage) != set(CATEGORIES):
        raise PracticeError("practice plan category coverage is incomplete")
    selected_counts = {category: sum(exercise.get("category") == category
                                     for exercise in plan["exercises"])
                       for category in CATEGORIES}
    for category, count in selected_counts.items():
        item = coverage[category]
        if (item.get("quota") != config["quotas"][category] or
                item.get("selected") != count or item.get("available", 0) < count or
                item.get("shortfall") != max(0, item["quota"] - count)):
            raise PracticeError("practice plan quota coverage is inconsistent")


def blind_plan_view(plan: Mapping[str, Any],
                    bundles: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Return a learner-facing assessment plan without answer or feedback data."""
    if plan.get("schema") != PLAN_SCHEMA or plan.get("exercise_split") != "assessment":
        raise PracticeError("only a blind assessment plan can be redacted for learners")
    verify_plan(plan, bundles)
    bundle_index, rows = _bundle_index(bundles)

    def public_context(bundle_hash: str, evidence_id: str) -> dict[str, Any]:
        bundle = bundle_index[bundle_hash]
        context = bundle["context"]
        row = rows[(bundle_hash, evidence_id)]
        return {
            "game_id": context["game_id"],
            "variant_id": context["variant_id"],
            "deck_card_count": context["deck_card_count"],
            "street_id": context["street_id"],
            "acting_seat": context["acting_seat"],
            "seat_count": context["seat_count"],
            "board_card_count": context["board_card_count"],
            "board_mask": context["board_mask"],
            "hand_mask": row["hand_mask"],
            "legal_actions": context["legal_actions"],
        }

    public_exercises = []
    for exercise in plan.get("exercises", []):
        bundle_hashes = exercise.get("source_bundle_sha256s") or [exercise["source_bundle_sha256"]]
        contexts = [public_context(bundle_hash, evidence_id)
                    for bundle_hash, evidence_id in zip(bundle_hashes, exercise["evidence_ids"])]
        public = {
            "exercise_id": exercise["exercise_id"],
            "category": exercise["category"],
            "answer_mode": exercise["answer_mode"],
            "difficulty": exercise["difficulty"],
            "contexts": contexts,
            "prompt": ("Compare the linked situations. State your judgment and confidence; "
                       "you may abstain when evidence is insufficient."
                       if exercise["answer_mode"] == "compare" else
                       "Estimate the action mix, select an action, and record confidence. "
                       "You may abstain when evidence is insufficient."),
        }
        public_exercises.append(public)
    view = {
        "schema": "pe-strategy-practice-blind-assessment/v1",
        "plan_sha256": plan["plan_sha256"],
        "session_budget": plan["session_budget"],
        "exercise_split": "assessment",
        "exercises": public_exercises,
        "human_learning_effectiveness": {"status": "not_evaluated", "claim": "none"},
    }
    view["view_sha256"] = _digest(view)
    return view


def score_response(exercise: Mapping[str, Any], response: Mapping[str, Any]) -> dict[str, Any]:
    """Score frequency memory, mixed-policy fidelity, and EV choice separately."""
    if exercise.get("answer_mode") == "compare":
        raise PracticeError("pairwise concept exercises require a comparative assessment")
    target = exercise.get("target_action_probabilities")
    if not isinstance(target, list) or not target:
        raise PracticeError("exercise has no target action mix")
    target_values = [_number(value, "target action probability") for value in target]
    if any(value < 0 or value > 1 for value in target_values) or abs(sum(target_values) - 1) > 1e-9:
        raise PracticeError("exercise target action probabilities are invalid")
    result: dict[str, Any] = {
        "exercise_id": exercise.get("exercise_id"),
        "response_status": "answered",
        "frequency_memory": {"status": "unavailable", "brier_loss": None},
        "mixed_policy_fidelity": {"status": "unavailable", "total_variation": None},
        "economic_decision": {"status": "unavailable", "selected_action_id": None,
                              "local_regret": None, "units": None},
    }
    if response.get("abstained") is True:
        reason = response.get("uncertainty_reason")
        if reason is not None and not isinstance(reason, str):
            raise PracticeError("uncertainty reason must be text when supplied")
        result["response_status"] = "abstained"
        result["abstention_reason"] = reason
        result["frequency_memory"]["status"] = "not_attempted"
        result["mixed_policy_fidelity"]["status"] = "not_attempted"
        result["economic_decision"]["status"] = "not_attempted"
        return result
    estimate = response.get("frequency_estimate")
    if estimate is not None:
        if not isinstance(estimate, list) or len(estimate) != len(target_values):
            raise PracticeError("frequency estimate must match the legal action count")
        values = [_number(value, "frequency estimate") for value in estimate]
        if any(value < 0 or value > 1 for value in values) or abs(sum(values) - 1) > 1e-9:
            raise PracticeError("frequency estimate must be a probability distribution")
        result["frequency_memory"] = {
            "status": "scored",
            "brier_loss": sum((actual - expected) ** 2 for actual, expected in zip(values, target_values)),
            "target_probabilities": target_values,
        }
    counts = response.get("played_action_counts")
    if counts is not None:
        if not isinstance(counts, list) or len(counts) != len(target_values):
            raise PracticeError("played action counts must match the legal action count")
        count_values = [_number(value, "played action count") for value in counts]
        if any(value < 0 for value in count_values) or sum(count_values) <= 0:
            raise PracticeError("played action counts must be nonnegative with positive total")
        observed = [value / sum(count_values) for value in count_values]
        result["mixed_policy_fidelity"] = {
            "status": "scored",
            "total_variation": 0.5 * sum(abs(actual - expected)
                                         for actual, expected in zip(observed, target_values)),
            "observed_probabilities": observed,
            "target_probabilities": target_values,
        }
    selected = response.get("selected_action_id")
    if selected is not None:
        if isinstance(selected, bool) or not isinstance(selected, int) or not 0 <= selected < len(target_values):
            raise PracticeError("selected action is not legal in this exercise")
        ev = exercise.get("conditional_action_ev")
        if (exercise.get("ev_status") == "available" and isinstance(ev, list) and
                all(value is not None for value in ev)):
            values = [_number(value, "conditional action EV") for value in ev]
            result["economic_decision"] = {
                "status": "scored", "selected_action_id": selected,
                "local_regret": max(values) - values[selected], "units": exercise.get("ev_units"),
            }
        else:
            result["economic_decision"] = {"status": "unavailable",
                                           "selected_action_id": selected,
                                           "local_regret": None, "units": None}
    return result


def assess_session(plan: Mapping[str, Any], responses: Mapping[str, Mapping[str, Any]],
                   bundles: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    verify_plan(plan, bundles)
    exercise_by_id = {exercise["exercise_id"]: exercise for exercise in plan["exercises"]}
    if set(responses) - set(exercise_by_id):
        raise PracticeError("assessment response references an exercise outside the plan")
    scored = []
    for exercise_id, response in responses.items():
        exercise = exercise_by_id[exercise_id]
        if exercise.get("answer_mode") == "compare":
            if response.get("abstained") is True:
                scored.append({"exercise_id": exercise_id, "status": "abstained",
                               "uncertainty_reason": response.get("uncertainty_reason")})
            elif response.get("comparison_choice") in {"left", "right", "no_difference", "uncertain"}:
                scored.append({"exercise_id": exercise_id, "comparison": response["comparison_choice"],
                               "status": "recorded_not_scored"})
            else:
                raise PracticeError("pair comparison requires left/right/no_difference/uncertain or abstention")
        else:
            scored.append(score_response(exercise, response))
    numeric = [item for item in scored if "economic_decision" in item]
    economic = [item["economic_decision"]["local_regret"] for item in numeric
                if item.get("economic_decision", {}).get("local_regret") is not None]
    frequency = [item["frequency_memory"]["brier_loss"] for item in numeric
                 if item.get("frequency_memory", {}).get("brier_loss") is not None]
    answerable = [exercise for exercise in plan["exercises"]
                  if exercise.get("answer_mode") != "compare"]
    economic_eligible = [exercise for exercise in answerable
                         if exercise.get("ev_status") == "available"
                         and isinstance(exercise.get("conditional_action_ev"), list)
                         and len(exercise["conditional_action_ev"])
                         == len(exercise.get("target_action_probabilities", []))
                         and all(value is not None
                                 for value in exercise["conditional_action_ev"])]
    coverage_denominators = {
        "exercise_response": len(plan["exercises"]),
        "economic_decision": len(economic_eligible),
        "frequency_memory": len(answerable),
        "mixed_policy_fidelity": len(answerable),
    }
    coverage_numerators = {
        "exercise_response": len(scored),
        "economic_decision": len(economic),
        "frequency_memory": len(frequency),
        "mixed_policy_fidelity": sum(
            item.get("mixed_policy_fidelity", {}).get("status") == "scored"
            for item in numeric),
    }
    metric_coverage = {
        name: {
            "scored": coverage_numerators[name],
            "eligible": coverage_denominators[name],
            "fraction": (coverage_numerators[name] / coverage_denominators[name]
                         if coverage_denominators[name] else None),
        }
        for name in coverage_denominators
    }
    session = {
        "schema": SESSION_SCHEMA,
        "plan_sha256": plan["plan_sha256"],
        "source_bundles": plan["source_bundles"],
        "responses_recorded": len(scored),
        "metrics": {
            "frequency_memory_mean_brier": sum(frequency) / len(frequency) if frequency else None,
            "economic_mean_local_regret": sum(economic) / len(economic) if economic else None,
            "economic_scored": len(economic),
            "economic_unavailable": sum(item.get("economic_decision", {}).get("status") == "unavailable"
                                        for item in numeric),
            "mixed_policy_scored": sum(item.get("mixed_policy_fidelity", {}).get("status") == "scored"
                                        for item in numeric),
            "frequency_memory_scored": sum(item.get("frequency_memory", {}).get("status") == "scored"
                                           for item in numeric),
            "abstained": sum(item.get("response_status") == "abstained" or
                             item.get("status") == "abstained" for item in scored),
            "not_answered": len(plan["exercises"]) - len(scored),
            "metric_coverage": metric_coverage,
        },
        "results": scored,
        "human_learning_effectiveness": {"status": "not_evaluated", "claim": "none"},
    }
    session["session_sha256"] = _digest(session)
    return session


def assess_delayed_session(
    plan: Mapping[str, Any], responses: Mapping[str, Mapping[str, Any]],
    bundles: Sequence[Mapping[str, Any]], *, practice_completed_at_utc: str,
    assessment_at_utc: str, minimum_delay_seconds: int,
) -> dict[str, Any]:
    """Score a held-out assessment only after its declared delay has elapsed."""
    if not isinstance(plan, Mapping):
        raise PracticeError("delayed assessment plan must be an object")
    if plan.get("exercise_split") != "assessment":
        raise PracticeError("delayed assessment requires a held-out assessment plan")
    if (isinstance(minimum_delay_seconds, bool) or
            not isinstance(minimum_delay_seconds, int) or minimum_delay_seconds <= 0):
        raise PracticeError("minimum assessment delay must be a positive number of seconds")

    def parse_timestamp(value: str, label: str) -> datetime:
        if not isinstance(value, str) or not value:
            raise PracticeError(f"{label} must be a timezone-aware ISO 8601 timestamp")
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as error:
            raise PracticeError(f"{label} must be a timezone-aware ISO 8601 timestamp") from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise PracticeError(f"{label} must include a timezone")
        return parsed.astimezone(UTC)

    practice_completed = parse_timestamp(practice_completed_at_utc, "practice completion time")
    assessed = parse_timestamp(assessment_at_utc, "assessment time")
    elapsed_seconds = (assessed - practice_completed).total_seconds()
    if elapsed_seconds < minimum_delay_seconds:
        raise PracticeError("assessment occurred before the declared minimum delay")

    session = assess_session(plan, responses, bundles)
    session.pop("session_sha256")
    session["assessment_timing"] = {
        "kind": "delayed_blind_assessment",
        "practice_completed_at_utc": practice_completed.isoformat().replace("+00:00", "Z"),
        "assessment_at_utc": assessed.isoformat().replace("+00:00", "Z"),
        "elapsed_seconds": elapsed_seconds,
        "minimum_delay_seconds": minimum_delay_seconds,
        "timestamps_caller_declared": True,
    }
    session["session_sha256"] = _digest(session)
    return session


def _schedule_category(metrics: Mapping[str, Any], reach: float, reach_share: float, *,
                       min_material_loss: float, rare_reach_fraction: float,
                       min_rare_cost: float, near_indifference_max_gap: float) -> str:
    if metrics["ev_status"] == "unavailable":
        return "frequency_memory"
    loss = metrics["local_loss"] or 0.0
    gap = metrics["best_action_gap"]
    if gap is not None and gap <= near_indifference_max_gap:
        return "near_indifference"
    if (loss > 0 and reach > 0 and reach_share <= rare_reach_fraction and
            reach * loss >= min_rare_cost):
        return "high_cost_rare_error"
    if loss > 0 and loss >= min_material_loss:
        return "high_reach_material_ev_loss"
    return "frequency_memory"


def _schedule_pool(bundles: Sequence[Mapping[str, Any]], *, seed: int,
                   family_assignments: Mapping[str, Any], heldout_families: set[str],
                   min_material_loss: float, rare_reach_fraction: float,
                   min_rare_cost: float, near_indifference_max_gap: float,
                   max_difficulty: int) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    by_hash, row_index = _bundle_index(bundles)
    split_by_source, leakage = _validate_families(family_assignments, row_index, heldout_families)
    total_reach_by_bundle = {
        bundle_hash: sum(float(row["reach_weight"]) for row in bundle["evidence"]["rows"])
        for bundle_hash, bundle in by_hash.items()
    }
    candidates: list[dict[str, Any]] = []
    excluded_by_difficulty = 0
    practice_rows = 0
    for identity in sorted(row_index, key=lambda item: _digest({"identity": list(item)})):
        if split_by_source.get(identity) != "practice":
            continue
        practice_rows += 1
        bundle = by_hash[identity[0]]
        row = row_index[identity]
        reach = float(row["reach_weight"])
        total_reach = total_reach_by_bundle[identity[0]]
        reach_share = reach / total_reach if total_reach > 0 else 0.0
        metrics = _row_local_metrics(row)
        category = _schedule_category(
            metrics, reach, reach_share, min_material_loss=min_material_loss,
            rare_reach_fraction=rare_reach_fraction, min_rare_cost=min_rare_cost,
            near_indifference_max_gap=near_indifference_max_gap,
        )
        exercise = _source_exercise(
            bundle, row, category, seed, bundle["source_profile"]["conditional_ev_units"],
            "practice",
        )
        if exercise["difficulty"] > max_difficulty:
            excluded_by_difficulty += 1
            continue
        assignment = family_assignments[f"{identity[0]}#{identity[1]}"]
        candidates.append({
            "key": f"{identity[0]}#{identity[1]}",
            "exercise_id": exercise["exercise_id"],
            "bundle_sha256": identity[0],
            "evidence_id": identity[1],
            "context_hash": exercise["context_hash"],
            "family_id": assignment["family_id"],
            "related_family_ids": list(assignment.get("related_family_ids", [])),
            "category": category,
            "difficulty": exercise["difficulty"],
            "reach_weight": reach,
            "reach_share": reach_share,
            "ev_status": exercise["ev_status"],
            "local_loss": exercise["local_loss"],
            "avoidable_loss": reach * exercise["local_loss"]
            if exercise["ev_status"] == "available" and exercise["local_loss"] is not None else None,
            "missing_ev": exercise["ev_status"] == "unavailable",
            "rare_costly": category == "high_cost_rare_error",
            "near_indifference": category == "near_indifference",
            "tie_break": _digest({"seed": seed, "candidate": [identity[0], identity[1]]}),
        })
    if not candidates:
        raise PracticeError("no eligible practice concepts remain within the schedule constraints")
    eligible_ev = [candidate for candidate in candidates if candidate["avoidable_loss"] is not None]
    missing_ev = [candidate for candidate in candidates if candidate["missing_ev"]]
    rare = [candidate for candidate in candidates if candidate["rare_costly"]]
    near = [candidate for candidate in candidates if candidate["near_indifference"]]
    pool = {
        "practice_rows": practice_rows,
        "eligible_concepts": len(candidates),
        "excluded_by_difficulty": excluded_by_difficulty,
        "economic_eligible_concepts": len(eligible_ev),
        "economic_opportunity_mass": sum(candidate["reach_weight"] for candidate in eligible_ev),
        "frequency_only_concepts": len(missing_ev),
        "frequency_only_reach_mass": sum(candidate["reach_weight"] for candidate in missing_ev),
        "rare_costly_concepts": len(rare),
        "near_indifference_concepts": len(near),
        "category_concepts": {
            category: sum(candidate["category"] == category for candidate in candidates)
            for category in CATEGORIES
        },
        "unavailable_ev_counted_as_zero": False,
        "solver_reach_semantics": "source profile reach_weight; not an observed opportunity count",
        "observed_opportunities": "not supplied; no claim emitted",
        "manually_selected_favorites": "not supplied; no preference ranking emitted",
    }
    pool["pool_sha256"] = _digest({"seed": seed, "candidates": [
        {key: candidate[key] for key in (
            "bundle_sha256", "evidence_id", "context_hash", "category", "difficulty",
            "reach_weight", "avoidable_loss", "ev_status", "family_id", "related_family_ids",
        )} for candidate in candidates
    ]})
    return candidates, pool, leakage


def _simulate_schedule(candidates: Sequence[Mapping[str, Any]], *, policy: str, seed: int,
                       session_budget: int, exploration_quota: int,
                       review_interval: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    pool_size = len(candidates)
    effective_interval = min(review_interval, pool_size)
    quota = min(exploration_quota, session_budget)
    exploration_slots = {
        (index * session_budget) // (quota + 1) for index in range(1, quota + 1)
    } if quota else set()
    exposures = {candidate["key"]: 0 for candidate in candidates}
    last_slot: dict[str, int] = {}
    sequence: list[dict[str, Any]] = []

    def explore_key(candidate: Mapping[str, Any]) -> tuple[Any, ...]:
        if policy == "ev_only" and candidate["missing_ev"]:
            return (0, exposures[candidate["key"]], candidate["tie_break"], candidate["key"])
        return (1, exposures[candidate["key"]], _digest({
            "seed": seed, "policy": "explore", "slot": len(sequence),
            "candidate": candidate["key"],
        }))

    def rank_for_policy(candidate: Mapping[str, Any]) -> tuple[Any, ...]:
        key = candidate["key"]
        seen = exposures[key]
        if policy == "uniform_random":
            return (seen, _digest({"seed": seed, "policy": "uniform_random", "candidate": key}))
        if policy == "fixed_curriculum":
            return (seen, candidate["difficulty"], CATEGORIES.index(candidate["category"]),
                    candidate["tie_break"])
        if policy == "ev_only":
            if candidate["avoidable_loss"] is None:
                return (1, seen, -candidate["reach_weight"], candidate["tie_break"])
            return (0, seen, -candidate["avoidable_loss"], -candidate["reach_weight"],
                    candidate["tie_break"])
        slot = len(sequence)
        base = candidate["avoidable_loss"] if candidate["avoidable_loss"] is not None \
            else candidate["reach_weight"]
        rarity = 1.5 if candidate["rare_costly"] else 1.0
        retention_need = 1.0
        if seen:
            gap = slot - last_slot[key]
            retention_need = 1.0 + gap / max(1, 2 * effective_interval)
        score = float(base) * rarity * retention_need / (seen + 1)
        return (-score, seen, candidate["tie_break"])

    for slot in range(session_budget):
        eligible = [
            candidate for candidate in candidates
            if exposures[candidate["key"]] == 0 or
            slot - last_slot[candidate["key"]] >= effective_interval
        ]
        if not eligible:
            raise PracticeError("schedule cannot fill its equal budget without violating spacing")
        if slot in exploration_slots:
            chosen = min(eligible, key=explore_key)
            reason = ("missing_ev_exploration"
                      if policy == "ev_only" and chosen["missing_ev"]
                      else "seeded_exploration")
        elif policy == "ev_only":
            economic = [candidate for candidate in eligible
                        if candidate["avoidable_loss"] is not None]
            chosen = min(economic or eligible, key=rank_for_policy)
            seen = exposures[chosen["key"]]
            if chosen["avoidable_loss"] is None:
                reason = "ev_unavailable_not_zero"
            elif seen:
                reason = "ev_ranked_review"
            else:
                reason = "ev_ranked_opportunity"
        else:
            chosen = min(eligible, key=rank_for_policy)
            seen = exposures[chosen["key"]]
            if policy == "adaptive":
                if seen:
                    reason = "adaptive_delayed_review"
                elif chosen["missing_ev"]:
                    reason = "adaptive_unavailable_frequency_only"
                elif chosen["rare_costly"]:
                    reason = "adaptive_rare_costly"
                else:
                    reason = "adaptive_opportunity_priority"
            elif policy == "uniform_random":
                reason = "seeded_uniform_random"
            else:
                reason = "fixed_curriculum"
        key = chosen["key"]
        seen = exposures[key]
        gap = slot - last_slot[key] if seen else None
        sequence.append({
            "slot": slot,
            "time_unit": slot,
            "exercise_id": chosen["exercise_id"],
            "category": chosen["category"],
            "bundle_sha256": chosen["bundle_sha256"],
            "evidence_id": chosen["evidence_id"],
            "context_hash": chosen["context_hash"],
            "family_id": chosen["family_id"],
            "related_family_ids": chosen["related_family_ids"],
            "difficulty": chosen["difficulty"],
            "selection_reason": reason,
            "exposure_number": seen + 1,
            "is_review": seen > 0,
            "gap_since_last_attempt": gap,
            "delayed_review": seen > 0 and gap >= review_interval,
            "spacing_relaxed": seen > 0 and gap < review_interval,
            "economic_eligible": chosen["avoidable_loss"] is not None,
            "avoidable_loss": chosen["avoidable_loss"],
            "reach_weight": chosen["reach_weight"],
        })
        exposures[key] += 1
        last_slot[key] = slot

    unique_keys = {entry["bundle_sha256"] + "#" + entry["evidence_id"] for entry in sequence}
    exposed = [candidate for candidate in candidates if candidate["key"] in unique_keys]
    exposed_ev = [candidate for candidate in exposed if candidate["avoidable_loss"] is not None]
    exposed_missing = [candidate for candidate in exposed if candidate["missing_ev"]]
    exposed_rare = [candidate for candidate in exposed if candidate["rare_costly"]]
    exposed_near = [candidate for candidate in exposed if candidate["near_indifference"]]
    all_ev = [candidate for candidate in candidates if candidate["avoidable_loss"] is not None]
    all_missing = [candidate for candidate in candidates if candidate["missing_ev"]]
    all_rare = [candidate for candidate in candidates if candidate["rare_costly"]]
    all_near = [candidate for candidate in candidates if candidate["near_indifference"]]
    economic_mass = sum(candidate["reach_weight"] for candidate in exposed_ev)
    eligible_economic_mass = sum(candidate["reach_weight"] for candidate in all_ev)

    def fraction(numerator: int, denominator: int) -> float | None:
        return numerator / denominator if denominator else None

    summary = {
        "item_attempts": len(sequence),
        "time_units": len(sequence),
        "unique_concepts": len(exposed),
        "reviews": sum(entry["is_review"] for entry in sequence),
        "delayed_reviews": sum(entry["delayed_review"] for entry in sequence),
        "spacing_violations": sum(entry["spacing_relaxed"] for entry in sequence),
        "exploration_items": sum("exploration" in entry["selection_reason"] for entry in sequence),
        "max_difficulty_observed": max(entry["difficulty"] for entry in sequence),
        "category_exposure": {
            category: sum(entry["category"] == category for entry in sequence)
            for category in CATEGORIES
        },
        "selection_reasons": {
            reason: sum(entry["selection_reason"] == reason for entry in sequence)
            for reason in sorted({entry["selection_reason"] for entry in sequence})
        },
        "coverage": {
            "eligible_concepts": len(candidates),
            "exposed_unique_concepts": len(exposed),
            "exposed_unique_fraction": fraction(len(exposed), len(candidates)),
            "economic_eligible_concepts": len(all_ev),
            "economic_exposed_unique_concepts": len(exposed_ev),
            "economic_exposed_fraction": fraction(len(exposed_ev), len(all_ev)),
            "economic_opportunity_mass_eligible": eligible_economic_mass,
            "economic_opportunity_mass_exposed_unique": economic_mass,
            "economic_opportunity_mass_fraction": fraction(economic_mass, eligible_economic_mass),
            "frequency_only_eligible_concepts": len(all_missing),
            "frequency_only_exposed_unique_concepts": len(exposed_missing),
            "frequency_only_exposed_fraction": fraction(len(exposed_missing), len(all_missing)),
            "rare_costly_eligible_concepts": len(all_rare),
            "rare_costly_exposed_unique_concepts": len(exposed_rare),
            "rare_costly_exposed_fraction": fraction(len(exposed_rare), len(all_rare)),
            "near_indifference_eligible_concepts": len(all_near),
            "near_indifference_exposed_unique_concepts": len(exposed_near),
            "near_indifference_exposed_fraction": fraction(len(exposed_near), len(all_near)),
            "unavailable_ev_counted_as_zero": False,
        },
    }
    return sequence, summary


def simulate_schedules(
    bundles: Sequence[Mapping[str, Any]], *, seed: int, session_budget: int,
    family_assignments: Mapping[str, Any], heldout_families: Sequence[str] = (),
    min_material_loss: float = 0.0, rare_reach_fraction: float = 0.1,
    min_rare_cost: float = 0.0, near_indifference_max_gap: float = 0.0,
    max_difficulty: int = 4, exploration_quota: int = 1,
    review_interval: int = 2,
) -> dict[str, Any]:
    """Simulate deterministic schedules under one equal item/time budget.

    This is a synthetic scheduling-mechanics comparison. It makes no claim
    about human learning, transfer, or win rate. Missing EV is retained as
    unavailable and is never used as a zero-loss rank.
    """
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise PracticeError("seed must be a nonnegative integer")
    if isinstance(session_budget, bool) or not isinstance(session_budget, int) or session_budget <= 0:
        raise PracticeError("schedule budget must be a positive integer")
    if isinstance(max_difficulty, bool) or not isinstance(max_difficulty, int) or not 1 <= max_difficulty <= 5:
        raise PracticeError("maximum difficulty must be an integer from 1 to 5")
    if isinstance(exploration_quota, bool) or not isinstance(exploration_quota, int) or exploration_quota < 0:
        raise PracticeError("exploration quota must be a nonnegative integer")
    if isinstance(review_interval, bool) or not isinstance(review_interval, int) or review_interval < 1:
        raise PracticeError("review interval must be a positive integer")
    min_material_loss = _number(min_material_loss, "minimum material loss")
    rare_reach_fraction = _number(rare_reach_fraction, "rare reach fraction")
    min_rare_cost = _number(min_rare_cost, "minimum rare cost")
    near_indifference_max_gap = _number(near_indifference_max_gap, "near-indifference gap")
    if min_material_loss < 0 or not 0 <= rare_reach_fraction <= 1 or min_rare_cost < 0 or near_indifference_max_gap < 0:
        raise PracticeError("schedule thresholds are outside their valid range")
    candidates, pool, leakage = _schedule_pool(
        bundles, seed=seed, family_assignments=family_assignments,
        heldout_families=set(heldout_families), min_material_loss=min_material_loss,
        rare_reach_fraction=rare_reach_fraction, min_rare_cost=min_rare_cost,
        near_indifference_max_gap=near_indifference_max_gap, max_difficulty=max_difficulty,
    )
    policy_descriptions = {
        "uniform_random": "seeded uniform ordering across eligible concepts, respecting spacing",
        "fixed_curriculum": "fixed difficulty and category order with seeded tie-breaks",
        "ev_only": "descending avoidable local loss for EV rows; missing EV stays unavailable",
        "adaptive": "reach-weighted local loss, attempts, rarity and delayed review",
    }
    policies: dict[str, Any] = {}
    for policy in SCHEDULE_POLICIES:
        sequence, summary = _simulate_schedule(
            candidates, policy=policy, seed=seed, session_budget=session_budget,
            exploration_quota=exploration_quota, review_interval=review_interval,
        )
        policies[policy] = {
            "description": policy_descriptions[policy],
            "selection_policy": {
                "policy": policy,
                "bounded_difficulty": max_difficulty,
                "exploration_quota": exploration_quota,
                "review_interval": review_interval,
                "missing_ev": "unavailable; never treated as zero EV",
                "rare_high_cost": "separate category and adaptive boost",
            },
            "schedule": sequence,
            "summary": summary,
        }
    budgets = {policy: policies[policy]["summary"]["item_attempts"] for policy in SCHEDULE_POLICIES}
    report: dict[str, Any] = {
        "schema": SCHEDULE_SIMULATION_SCHEMA,
        "scoring_version": SESSION_SCHEMA,
        "seed": seed,
        "session_budget": session_budget,
        "budget_unit": "item_attempt",
        "equal_budget": {
            "status": "enforced",
            "item_attempts": budgets,
            "time_units": {policy: policies[policy]["summary"]["time_units"]
                           for policy in SCHEDULE_POLICIES},
            "all_equal": len(set(budgets.values())) == 1 and set(budgets.values()) == {session_budget},
        },
        "constraints": {
            "max_difficulty": max_difficulty,
            "exploration_quota": exploration_quota,
            "review_interval": review_interval,
            "delayed_review": "review only after the configured slot interval",
            "frozen_assessment": "held-out blind plan must be frozen before practice",
        },
        "leakage": leakage,
        "source_bundles": sorted({candidate["bundle_sha256"] for candidate in candidates}),
        "candidate_pool": pool,
        "policies": policies,
        "assessment_contract": {
            "heldout_plan_schema": PLAN_SCHEMA,
            "blind_view_schema": "pe-strategy-practice-blind-assessment/v1",
            "delayed_session_schema": SESSION_SCHEMA,
            "metric_denominators": [
                "exercise_response", "economic_decision", "frequency_memory",
                "mixed_policy_fidelity",
            ],
            "human_learning_effectiveness": {"status": "not_evaluated", "claim": "none"},
        },
        "scope": {
            "status": "synthetic_schedule_mechanics_only",
            "human_learning_effectiveness": {"status": "not_evaluated", "claim": "none"},
            "performance_claim": "none",
            "winrate_claim": "none",
            "biased_sample_guard": "coverage uses explicit eligible denominators; "
                                   "schedule order is not a learning effect",
        },
        "reproducibility": {
            "deterministic": True,
            "restart_replay": "same inputs and seed reproduce this simulation digest",
            "digest_scope": "canonical report without simulation_sha256",
        },
    }
    report["simulation_sha256"] = _digest(report)
    return report


def research_protocol() -> dict[str, Any]:
    protocol = {
        "schema": PROTOCOL_SCHEMA,
        "status": "design_only_not_run",
        "arms": ["uniform_random_schedule", "fixed_curriculum_schedule",
                 "ev_only_schedule", "adaptive_spaced_schedule"],
        "design": "randomized_counterbalanced_crossover; control carryover and order",
        "equal_study_time": True,
        "equal_item_budget": True,
        "baseline_skill_assessment": True,
        "predeclared_outcomes": ["held_out_local_ev_regret", "frequency_memory_brier",
                                 "mixed_policy_total_variation", "delayed_blind_retention",
                                 "transfer", "time_to_proficiency"],
        "analysis": {"report_uncertainty": True, "sample_size_power_plan_required": True,
                     "negative_or_null_effects_are_valid": True},
        "data_governance": {"opt_in_only": True, "consent_required": True,
                             "minimize_and_anonymize_participant_data": True,
                             "collect_by_default": False, "ethics_review_before_human_study": True},
        "prohibited_claims_without_study": ["learning effectiveness", "win-rate gains",
                                             "causal learning benefit"],
    }
    protocol["protocol_sha256"] = _digest(protocol)
    return protocol
