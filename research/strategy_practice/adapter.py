"""Filesystem and JSON adapters for offline exercise plans and sessions."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from research.strategy_knowledge.adapter import read_bundle, write_json

from .domain import (
    SELECTION_MODES,
    PracticeError,
    _digest,
    assess_delayed_session,
    assess_session,
    blind_plan_view,
    build_exercise_set,
    research_protocol,
    simulate_schedules,
)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise PracticeError(f"cannot read practice input {path}: {error}") from error


def _read_bundles(request_path: Path, request: Mapping[str, Any]) -> list[dict[str, Any]]:
    sources = request.get("bundle_paths")
    if not isinstance(sources, list) or not sources:
        raise PracticeError("practice request must list one or more verified bundle_paths")
    bundles = []
    for source in sources:
        if not isinstance(source, str) or not source:
            raise PracticeError("bundle paths must be nonempty strings")
        path = Path(source)
        if not path.is_absolute():
            path = request_path.parent / path
        bundles.append(read_bundle(path))
    return bundles


def create_plan(input_path: str | Path, output_path: str | Path,
                learner_output_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(input_path)
    request = _read_json(path)
    if not isinstance(request, Mapping) or request.get("schema") != "pe-strategy-practice-request/v1":
        raise PracticeError("request must use pe-strategy-practice-request/v1")
    bundles = _read_bundles(path, request)
    settings = request.get("selection")
    if not isinstance(settings, Mapping):
        raise PracticeError("request selection settings are required")
    try:
        plan = build_exercise_set(
            bundles, seed=settings["seed"], session_budget=settings["session_budget"],
            quotas=settings["quotas"], family_assignments=request["family_assignments"],
            heldout_families=request.get("heldout_families", []),
            min_material_loss=settings.get("min_material_loss", 0.0),
            rare_reach_fraction=settings.get("rare_reach_fraction", 0.1),
            min_rare_cost=settings.get("min_rare_cost", 0.0),
            near_indifference_max_gap=settings.get("near_indifference_max_gap", 0.0),
            annotated_pairs=request.get("annotated_pairs", []),
            exercise_split=settings.get("exercise_split", "practice"),
            selection_mode=settings.get("selection_mode", "adaptive"),
        )
    except KeyError as error:
        raise PracticeError(f"request is missing field {error.args[0]}") from error
    if settings.get("exercise_split", "practice") == "assessment" and learner_output_path is None:
        raise PracticeError("assessment plans require a separate --learner-output blind view")
    if settings.get("exercise_split", "practice") != "assessment" and learner_output_path is not None:
        raise PracticeError("--learner-output is only valid for assessment plans")
    write_json(plan, output_path)
    if plan["exercise_split"] == "assessment":
        write_json(blind_plan_view(plan, bundles), learner_output_path)
    return plan


def _comparison_settings(settings: Any) -> tuple[int, int, int, Mapping[str, Any]]:
    if not isinstance(settings, Mapping):
        raise PracticeError("comparison settings are required")
    seed = settings.get("seed")
    budget = settings.get("session_budget")
    time_budget = settings.get("study_time_budget_seconds")
    policies = settings.get("policies")
    modes = set(SELECTION_MODES)
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise PracticeError("comparison seed must be a nonnegative integer")
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise PracticeError("comparison item budget must be positive")
    if isinstance(time_budget, bool) or not isinstance(time_budget, int) or time_budget < 1:
        raise PracticeError("comparison time budget must be positive seconds")
    if not isinstance(policies, Mapping) or set(policies) != modes:
        raise PracticeError("comparison requires adaptive, fixed, uniform, and EV-only schedules")
    return seed, budget, time_budget, policies


def _build_comparison_plans(request: Mapping[str, Any], bundles: list[dict[str, Any]],
                            settings: Mapping[str, Any], seed: int, budget: int,
                            policies: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    plans: dict[str, dict[str, Any]] = {}
    for mode in sorted(SELECTION_MODES):
        profile = policies[mode]
        quotas = profile.get("quotas") if isinstance(profile, Mapping) else None
        if (not isinstance(quotas, Mapping) or
                any(isinstance(value, bool) or not isinstance(value, int) or value < 0
                    for value in quotas.values()) or sum(quotas.values()) != budget):
            raise PracticeError(f"{mode} quotas must sum to the shared item budget")
        plan = build_exercise_set(
            bundles, seed=seed, session_budget=budget, quotas=quotas,
            family_assignments=request.get("family_assignments", {}),
            heldout_families=request.get("heldout_families", []),
            min_material_loss=settings.get("min_material_loss", 0.0),
            rare_reach_fraction=settings.get("rare_reach_fraction", 0.1),
            min_rare_cost=settings.get("min_rare_cost", 0.0),
            near_indifference_max_gap=settings.get("near_indifference_max_gap", 0.0),
            annotated_pairs=request.get("annotated_pairs", []),
            exercise_split="practice", selection_mode=mode,
        )
        if len(plan["exercises"]) != budget:
            raise PracticeError(f"{mode} schedule cannot fill the equal item budget")
        plans[mode] = plan
    return plans


def create_comparison(input_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    path = Path(input_path)
    request = _read_json(path)
    if (not isinstance(request, Mapping) or
            request.get("schema") != "pe-strategy-practice-comparison-request/v1"):
        raise PracticeError("comparison must use pe-strategy-practice-comparison-request/v1")
    bundles = _read_bundles(path, request)
    settings = request.get("comparison")
    seed, budget, time_budget, policies = _comparison_settings(settings)
    plans = _build_comparison_plans(request, bundles, settings, seed, budget, policies)
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    plan_files: dict[str, dict[str, Any]] = {}
    for mode, plan in plans.items():
        plan_name = f"{destination.stem}-{mode}.plan.json"
        plan_path = destination.parent / plan_name
        write_json(plan, plan_path)
        plan_files[mode] = {
            "path": plan_name,
            "plan_sha256": plan["plan_sha256"],
            "selected_exercise_ids": [item["exercise_id"] for item in plan["exercises"]],
            "coverage": plan["coverage"],
        }
    result: dict[str, Any] = {
        "schema": "pe-strategy-practice-equal-budget-plans/v1",
        "seed": seed,
        "session_budget": budget,
        "study_time_budget_seconds": time_budget,
        "plans": plan_files,
        "equal_item_budget": True,
        "equal_time_budget": True,
        "time_budget_enforcement": "caller_declared",
        "assessment_outcomes": "not_run",
        "human_learning_effectiveness": {"status": "not_evaluated", "claim": "none"},
    }
    result["comparison_sha256"] = _digest(result)
    write_json(result, output_path)
    return result


def create_simulation(input_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    path = Path(input_path)
    request = _read_json(path)
    if not isinstance(request, Mapping) or request.get("schema") != "pe-strategy-practice-request/v1":
        raise PracticeError("simulation request must use pe-strategy-practice-request/v1")
    bundles = _read_bundles(path, request)
    settings = request.get("selection")
    schedule = request.get("schedule", {})
    if not isinstance(settings, Mapping) or not isinstance(schedule, Mapping):
        raise PracticeError("schedule simulation requires selection and schedule settings")
    try:
        simulation = simulate_schedules(
            bundles, seed=settings["seed"], session_budget=settings["session_budget"],
            family_assignments=request["family_assignments"],
            heldout_families=request.get("heldout_families", []),
            min_material_loss=settings.get("min_material_loss", 0.0),
            rare_reach_fraction=settings.get("rare_reach_fraction", 0.1),
            min_rare_cost=settings.get("min_rare_cost", 0.0),
            near_indifference_max_gap=settings.get("near_indifference_max_gap", 0.0),
            max_difficulty=schedule.get("max_difficulty", 4),
            exploration_quota=schedule.get("exploration_quota", 1),
            review_interval=schedule.get("review_interval", 2),
        )
    except KeyError as error:
        raise PracticeError(f"request is missing field {error.args[0]}") from error
    write_json(simulation, output_path)
    return simulation


def create_assessment(input_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    path = Path(input_path)
    request = _read_json(path)
    if not isinstance(request, Mapping) or request.get("schema") != "pe-strategy-practice-assessment/v1":
        raise PracticeError("assessment must use pe-strategy-practice-assessment/v1")
    bundles = _read_bundles(path, request)
    plan_path = Path(request.get("plan_path", ""))
    if not plan_path.is_absolute():
        plan_path = path.parent / plan_path
    plan = _read_json(plan_path)
    responses = request.get("responses")
    if not isinstance(responses, Mapping):
        raise PracticeError("assessment responses must be an object")
    timing_fields = (
        "practice_completed_at_utc", "assessment_at_utc", "minimum_delay_seconds",
    )
    if any(field in request for field in timing_fields):
        if not all(field in request for field in timing_fields):
            raise PracticeError("delayed assessment requires completion, assessment, and minimum-delay fields")
        learner_view_source = request.get("learner_view_path")
        if not isinstance(learner_view_source, str) or not learner_view_source:
            raise PracticeError("delayed assessment requires its blind learner_view_path")
        learner_view_path = Path(learner_view_source)
        if not learner_view_path.is_absolute():
            learner_view_path = path.parent / learner_view_path
        learner_view = _read_json(learner_view_path)
        if not isinstance(learner_view, Mapping) or learner_view != blind_plan_view(plan, bundles):
            raise PracticeError("delayed assessment learner view does not match the held-out plan")
        session = assess_delayed_session(
            plan, responses, bundles,
            practice_completed_at_utc=request["practice_completed_at_utc"],
            assessment_at_utc=request["assessment_at_utc"],
            minimum_delay_seconds=request["minimum_delay_seconds"],
        )
    else:
        session = assess_session(plan, responses, bundles)
    write_json(session, output_path)
    return session


def create_protocol(output_path: str | Path) -> dict[str, Any]:
    protocol = research_protocol()
    write_json(protocol, output_path)
    return protocol
