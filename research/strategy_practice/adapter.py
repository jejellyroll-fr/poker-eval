"""Filesystem and JSON adapters for offline exercise plans and sessions."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from research.strategy_knowledge.adapter import read_bundle, write_json

from .domain import (
    PracticeError,
    assess_delayed_session,
    assess_session,
    blind_plan_view,
    build_exercise_set,
    research_protocol,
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
