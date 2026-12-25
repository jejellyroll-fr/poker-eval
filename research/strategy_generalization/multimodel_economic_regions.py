"""Finite-model prior, dominance, and minimax analysis for fixed policies."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path


def _validate_matrix(matrix: Mapping[str, Mapping[str, float]], models: list[str]) -> dict[str, dict[str, float]]:
    if not matrix or not models or len(set(models)) != len(models):
        raise ValueError("nonempty candidates and unique declared models are required")
    result: dict[str, dict[str, float]] = {}
    for candidate, row in matrix.items():
        result[candidate] = {}
        for model in models:
            if model not in row:
                raise ValueError(f"candidate {candidate} lacks supported model {model}")
            value = row[model]
            numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
            try:
                converted = float(value) if numeric else math.nan
            except OverflowError as error:
                raise ValueError(f"EV for {candidate}/{model} must be finite") from error
            if not math.isfinite(converted):
                raise ValueError(f"EV for {candidate}/{model} must be finite")
            result[candidate][model] = converted
    return result


def _weights(weights: Mapping[str, float], models: list[str]) -> dict[str, float]:
    if set(weights) != set(models):
        raise ValueError("prior must name exactly the supported model IDs")
    values = {model: float(weights[model]) for model in models}
    if any(not math.isfinite(value) or value < 0 for value in values.values()):
        raise ValueError("prior weights must be finite and nonnegative")
    total = sum(values.values())
    if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("prior weights must sum to one")
    return {model: value / total for model, value in values.items()}


def _scores(matrix: dict[str, dict[str, float]], models: list[str], prior: dict[str, float]) -> dict[str, float]:
    return {candidate: sum(prior[model] * matrix[candidate][model] for model in models)
            for candidate in matrix}


def _simplex_grid(models: list[str], bins: int):
    if len(models) == 1:
        yield {models[0]: 1.0}
    elif len(models) == 2:
        for i in range(bins + 1):
            yield {models[0]: i / bins, models[1]: (bins - i) / bins}
    elif len(models) == 3:
        for i in range(bins + 1):
            for j in range(bins - i + 1):
                yield {models[0]: i / bins, models[1]: j / bins, models[2]: (bins - i - j) / bins}
    else:
        raise ValueError("simplex grid is bounded to at most three models; use declared priors for larger sets")


def analyze(matrix: Mapping[str, Mapping[str, float]], models: list[str], priors: Mapping[str, Mapping[str, float]], *, bins: int = 100, duplicate_groups: Mapping[str, list[str]] | None = None) -> dict:
    data = _validate_matrix(matrix, models)
    if bins < 1:
        raise ValueError("bins must be positive")
    normalized_priors = {name: _weights(weights, models) for name, weights in priors.items()}
    if not normalized_priors:
        raise ValueError("at least one declared prior is required")

    declared = {name: _scores(data, models, prior) for name, prior in normalized_priors.items()}
    grid = list(_simplex_grid(models, bins)) if len(models) <= 3 else []
    grid_rows = []
    for prior in grid:
        scores = _scores(data, models, prior)
        high = max(scores.values())
        grid_rows.append({"weights": prior, "scores": scores,
                          "best_candidates": sorted(c for c, v in scores.items() if math.isclose(v, high, rel_tol=1e-12, abs_tol=1e-10))})

    robust = {}
    for candidate in data:
        regrets = {model: max(data[other][model] for other in data) - data[candidate][model] for model in models}
        if not all(math.isfinite(value) for value in regrets.values()):
            raise ValueError(f"regret for {candidate!r} is outside the finite chip range")
        robust[candidate] = {"worst_case_ev_chips": min(data[candidate].values()),
                             "maximum_regret_chips": max(regrets.values()), "regret_by_model": regrets}
    min_regret = min(row["maximum_regret_chips"] for row in robust.values())
    minimax = sorted(c for c, row in robust.items() if math.isclose(row["maximum_regret_chips"], min_regret, rel_tol=1e-12, abs_tol=1e-10))

    groups = duplicate_groups or {}
    grouped_ids: set[str] = set()
    for group, ids in groups.items():
        if not ids or any(item not in models for item in ids):
            raise ValueError(f"duplicate group {group!r} contains unsupported model IDs")
        if len(set(ids)) != len(ids):
            raise ValueError(f"duplicate group {group!r} repeats model IDs")
        overlap = grouped_ids.intersection(ids)
        if overlap:
            raise ValueError(f"duplicate groups overlap on model IDs: {sorted(overlap)}")
        grouped_ids.update(ids)

    distinct_behavior_count = len(models) - len(grouped_ids) + len(groups)
    duplicate_sensitivity = {}
    for group, ids in groups.items():
        duplicate_sensitivity[group] = {"model_ids": sorted(ids),
                                        "declared_uniform_weight": len(ids) / len(models),
                                        "distinct_behavior_uniform_weight": 1.0 / distinct_behavior_count}
    return {"schema": "pe-multimodel-economic-regions/v1", "models": models,
            "candidate_ev_by_model_chips": data, "priors": normalized_priors,
            "prior_weighted_ev_chips": declared, "simplex_grid_bins": bins if grid else None,
            "simplex_grid": grid_rows, "minimax_regret": {"candidates": minimax,
                "regret_chips": min_regret, "candidate_details": robust},
            "duplicate_weight_sensitivity": duplicate_sensitivity,
            "limitations": ["Finite declared model family only; no universal-opponent guarantee.",
                            "Simplex regions for two/three models are sampled on a declared grid.",
                            "For more than three models, provide explicit priors; no high-dimensional grid is claimed."]}


def from_artifact(path: Path, models: list[str], priors: Mapping[str, Mapping[str, float]], *, bins: int = 100, duplicate_groups: Mapping[str, list[str]] | None = None) -> dict:
    payload = path.read_bytes()
    source = json.loads(payload)
    if source.get("schema") != "pe-finite-opponent-robustness/v1":
        raise ValueError("unsupported source artifact schema")
    result = analyze(source["candidate_ev_by_model_chips"], models, priors, bins=bins, duplicate_groups=duplicate_groups)
    result["source_artifact"] = {"path": str(path), "sha256": hashlib.sha256(payload).hexdigest()}
    return result


def build_fixture_report(path: Path) -> dict:
    source = json.loads(path.read_text(encoding="utf-8"))
    matrix = source["candidate_ev_by_model_chips"]
    models = sorted(next(iter(matrix.values())))
    duplicate = ["certified_transfer_seat0", "target_category_argmax_seat0"]
    if not set(duplicate).issubset(models) or len(models) != 8:
        raise ValueError("expected eight declared models and the known seat-zero duplicate group")
    declared = {model: 1 / len(models) for model in models}
    distinct = {model: (1 / 14 if model in duplicate else 1 / 7) for model in models}
    priors = {"uniform_declared_model_ids": declared, "uniform_distinct_behaviors": distinct}
    return from_artifact(path, models, priors, duplicate_groups={"seat0_duplicate_behavior": duplicate})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    report = build_fixture_report(args.artifact)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
