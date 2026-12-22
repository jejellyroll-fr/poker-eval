"""Finite-model nominal-EV selection under explicit linear safety limits.

Mixtures select a complete policy before the hand. This version exactly checks
all pure and two-policy mixtures. It labels the support cap explicitly; results
are not claimed to be globally optimal over mixtures with three or more policies.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Any


def _read(path: Path) -> tuple[dict[str, Any], bytes]:
    raw = path.read_bytes()
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise TypeError(f"expected JSON object: {path}")
    return value, raw


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _distribution(values: dict[str, float], names: list[str], label: str) -> dict[str, float]:
    if set(values) != set(names):
        raise ValueError(f"{label} must specify every model exactly once")
    result = {name: _finite(values[name], f"{label}/{name}") for name in names}
    if any(v < 0 for v in result.values()) or not math.isclose(sum(result.values()), 1.0, abs_tol=1e-12):
        raise ValueError(f"{label} must be a nonnegative distribution")
    return result


def _interval_for_linear_limit(
    interval: tuple[float, float], left: float, right: float, limit: float
) -> tuple[float, float] | None:
    """Intersect w∈[lo,hi] with w*left+(1-w)*right <= limit."""
    lo, hi = interval
    slope = left - right
    if abs(slope) <= 1e-15:
        return interval if right <= limit + 1e-12 else None
    crossing = (limit - right) / slope
    if slope > 0:
        hi = min(hi, crossing)
    else:
        lo = max(lo, crossing)
    if lo > hi + 1e-12:
        return None
    return max(0.0, lo), min(1.0, hi)


def _coverage(matrix_report: dict[str, Any], candidate: str) -> float:
    coverage = matrix_report.get("coverage", {}).get(candidate)
    if isinstance(coverage, (float, int)):
        return _finite(coverage, f"coverage/{candidate}")
    if isinstance(coverage, dict) and isinstance(coverage.get("complete"), bool):
        return 1.0 if coverage["complete"] else 0.0
    provenance = matrix_report.get("intervention_provenance", {}).get(candidate)
    if provenance and provenance.get("full_policy_document"):
        return 1.0
    return 1.0


def optimize(
    matrix_report: dict[str, Any],
    *,
    nominal_prior: dict[str, float],
    reference_candidate: str,
    safety: dict[str, Any],
    complexities: dict[str, float] | None = None,
) -> dict[str, Any]:
    matrix = matrix_report.get("candidate_ev_by_model_chips")
    if not isinstance(matrix, dict) or not matrix:
        raise ValueError("missing candidate EV matrix")
    candidates = sorted(matrix)
    models = sorted(next(iter(matrix.values())))
    if reference_candidate not in candidates:
        raise ValueError("reference candidate is absent")
    if any(not isinstance(matrix[c], dict) or set(matrix[c]) != set(models)
           for c in candidates):
        raise ValueError("candidate rows have inconsistent model dimensions")
    values = {candidate: {model: _finite(matrix[candidate][model], f"{candidate}/{model}")
                          for model in models} for candidate in candidates}
    prior = _distribution(nominal_prior, models, "nominal opponent prior")
    complexity = complexities or {
        candidate: float(matrix_report.get("intervention_count", {}).get(candidate, 0))
        for candidate in candidates
    }
    if set(complexity) != set(candidates):
        raise ValueError("complexity must specify every candidate")
    complexity = {candidate: _finite(complexity[candidate], f"complexity/{candidate}")
                  for candidate in candidates}
    if any(value < 0 for value in complexity.values()):
        raise ValueError("complexity must be nonnegative")

    best_by_model = {model: max(values[candidate][model] for candidate in candidates)
                     for model in models}
    regret = {candidate: {model: best_by_model[model] - values[candidate][model]
                          for model in models} for candidate in candidates}
    constraints = []
    if "max_regret_chips" in safety:
        cap = _finite(safety["max_regret_chips"], "max_regret_chips")
        if cap < 0:
            raise ValueError("max regret must be nonnegative")
        for model in models:
            constraints.append((f"max_regret/{model}",
                                {c: regret[c][model] for c in candidates}, cap))
    frozen_model = safety.get("frozen_solver_model_id")
    if "min_frozen_solver_ev_chips" in safety:
        if frozen_model not in models:
            raise ValueError("frozen solver model is absent")
        minimum = _finite(safety["min_frozen_solver_ev_chips"], "minimum frozen solver EV")
        constraints.append(("min_frozen_solver_ev", {c: -values[c][frozen_model] for c in candidates}, -minimum))
    for model, downside in safety.get("max_downside_vs_reference_by_model_chips", {}).items():
        if model not in models:
            raise ValueError(f"downside model is absent: {model}")
        amount = _finite(downside, f"downside/{model}")
        if amount < 0:
            raise ValueError("downside limits must be nonnegative")
        floor = values[reference_candidate][model] - amount
        constraints.append((f"max_downside/{model}", {c: -values[c][model] for c in candidates}, -floor))
    for model, floor_raw in safety.get("minimum_ev_by_model_chips", {}).items():
        if model not in models:
            raise ValueError(f"minimum EV model is absent: {model}")
        floor = _finite(floor_raw, f"minimum_ev/{model}")
        constraints.append((f"minimum_ev/{model}", {c: -values[c][model] for c in candidates}, -floor))
    if "minimum_coverage" in safety:
        floor = _finite(safety["minimum_coverage"], "minimum coverage")
        if not 0 <= floor <= 1:
            raise ValueError("minimum coverage must be in [0,1]")
        constraints.append(("minimum_coverage", {c: -_coverage(matrix_report, c)
                                                   for c in candidates}, -floor))
    for cap_key in ("max_complexity", "max_interventions"):
        if cap_key in safety:
            cap = _finite(safety[cap_key], cap_key)
            if cap < 0:
                raise ValueError(f"{cap_key} must be nonnegative")
            constraints.append((cap_key, complexity, cap))

    def nominal(candidate: str) -> float:
        return sum(prior[model] * values[candidate][model] for model in models)

    def score_pair(left: str, right: str, weight_left: float) -> tuple[float, dict[str, float]]:
        weights = {c: 0.0 for c in candidates}
        weights[left] += weight_left
        weights[right] += 1.0 - weight_left
        return sum(weights[c] * nominal(c) for c in candidates), weights

    best: tuple[float, dict[str, float], tuple[float, float], tuple[str, str]] | None = None
    rejected = 0
    for i, left in enumerate(candidates):
        for right in candidates[i:]:
            interval: tuple[float, float] | None = (0.0, 1.0)
            if left == right:
                interval = (1.0, 1.0)
            for name, coefficients, limit in constraints:
                if interval is None:
                    break
                interval = _interval_for_linear_limit(
                    interval, coefficients[left], coefficients[right], limit
                )
            if interval is None:
                rejected += 1
                continue
            lo, hi = interval
            weight = lo if nominal(left) < nominal(right) else hi
            ev, weights = score_pair(left, right, weight)
            if best is None or ev > best[0] + 1e-12:
                best = (ev, weights, interval, (left, right))
    if best is None:
        return {
            "schema": "pe-safety-constrained-economic-selection/v1",
            "status": "INFEASIBLE",
            "candidate_ids": candidates,
            "opponent_model_ids": models,
            "constraints": [name for name, _, _ in constraints],
            "support_cap": 2,
            "rejected_support_pairs": rejected,
            "limitations": ["Search is exact over pure and two-policy mixtures only.",
                            "No mixture with support of three or more is evaluated."],
        }
    _, weights, interval, support_pair = best
    per_model = {model: sum(weights[c] * values[c][model] for c in candidates) for model in models}
    expected = sum(prior[model] * per_model[model] for model in models)
    worst_regret = max(sum(weights[c] * regret[c][model] for c in candidates) for model in models)
    satisfied = []
    for name, coefficients, limit in constraints:
        observed = sum(weights[c] * coefficients[c] for c in candidates)
        if observed > limit + 1e-9:
            raise RuntimeError(f"selected mixture violates {name}")
        satisfied.append({"constraint": name, "observed_lhs": observed, "limit": limit,
                          "slack": limit - observed})
    return {
        "schema": "pe-safety-constrained-economic-selection/v1",
        "status": "FEASIBLE",
        "objective": "maximize_nominal_expected_ev",
        "mixture_semantics": "select_complete_policy_once_before_hand",
        "support_cap": 2,
        "selected_support_pair": list(support_pair),
        "candidate_weights": weights,
        "nominal_opponent_prior": prior,
        "expected_ev_chips": expected,
        "ev_by_model_chips": per_model,
        "worst_case_regret_chips_against_full_candidate_envelope": worst_regret,
        "frozen_solver_ev_chips": per_model.get(frozen_model) if frozen_model else None,
        "maximum_downside_vs_reference_by_model_chips": {
            model: values[reference_candidate][model] - per_model[model] for model in models
        },
        "reference_candidate": reference_candidate,
        "complexity": sum(weights[c] * complexity[c] for c in candidates),
        "coverage": sum(weights[c] * _coverage(matrix_report, c) for c in candidates),
        "constraint_slack": satisfied,
        "feasible_weight_interval_for_selected_pair": list(interval),
        "candidate_ev_by_model_chips": values,
        "pure_policy_nominal_ev_chips": {candidate: nominal(candidate) for candidate in candidates},
        "limitations": ["Search is exact over pure and two-policy mixtures only.",
                        "Opponent models are constructed finite scenarios, not real-world frequencies.",
                        "Nominal EV is conditional on the supplied prior and matrix revision."],
    }


def analyze(matrix_path: Path, prior: dict[str, float], reference: str,
            safety: dict[str, Any]) -> dict[str, Any]:
    matrix, raw = _read(matrix_path)
    result = optimize(matrix, nominal_prior=prior, reference_candidate=reference, safety=safety)
    values = matrix["candidate_ev_by_model_chips"]
    solver_id, passive_id = "target_solver_seat0", "check_call_passive_seat0"
    crossings = []
    if solver_id in next(iter(values.values())) and passive_id in next(iter(values.values())):
        for i, left in enumerate(sorted(values)):
            for right in sorted(values)[i + 1:]:
                # EV(p) = (1-p) * EV(solver) + p * EV(passive).
                left0, left1 = values[left][solver_id], values[left][passive_id]
                right0, right1 = values[right][solver_id], values[right][passive_id]
                denominator = (left1 - left0) - (right1 - right0)
                if abs(denominator) <= 1e-14:
                    continue
                p = (right0 - left0) / denominator
                if 0.0 <= p <= 1.0:
                    ev = left0 + p * (left1 - left0)
                    crossings.append({"left_candidate": left, "right_candidate": right,
                                      "passive_model_prior": p, "crossing_ev_chips": ev})
    result["two_model_break_even"] = {
        "solver_model_id": solver_id, "passive_model_id": passive_id,
        "semantics": "opponent model sampled once before hand",
        "pairwise_candidate_crossings": crossings,
        "historical_transfer_vs_argmax_crossing": next((row["passive_model_prior"]
            for row in crossings if {row["left_candidate"], row["right_candidate"]} ==
            {"certified_transfer", "target_category_argmax"}), None),
        "interpretation": "Crossings describe opponent-model prior changes; they are not hero policy mixture weights.",
    }
    result["source_matrix"] = {"path": str(matrix_path), "sha256": hashlib.sha256(raw).hexdigest(),
                               "schema": matrix.get("schema"),
                               "registry_revision": matrix.get("registry_revision", "historical-v1")}
    return result


def write_report(result: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = "safety-constrained-economics-v1"
    (output_dir / f"{stem}.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    with (output_dir / f"{stem}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["candidate", "complete_policy_mixture_weight", "nominal_ev_chips"])
        for candidate, weight in result.get("candidate_weights", {}).items():
            writer.writerow([candidate, weight, result["pure_policy_nominal_ev_chips"].get(candidate)])
    lines = ["# Safety-constrained finite-model selection", "",
             f"Status: **{result['status']}**.",
             f"Source matrix SHA-256: `{result.get('source_matrix', {}).get('sha256', 'not supplied')}`.",
             "Mixture weights select a complete policy before a hand. They are not opponent-model prior weights.", ""]
    if result["status"] == "FEASIBLE":
        lines += [f"Nominal expected EV: {result['expected_ev_chips']:.12f} chips.",
                  f"Worst-case candidate-relative regret: {result['worst_case_regret_chips_against_full_candidate_envelope']:.12f} chips.",
                  f"Expected changed-decision count: {result['complexity']:.12f}.", "",
                  "| Complete policy | Mixture weight |", "|---|---:|"]
        lines.extend(f"| {candidate} | {weight:.12f} |" for candidate, weight in result["candidate_weights"].items() if weight > 0)
        lines += ["", "## Constraint slack", "", "| Constraint | Observed | Limit | Slack |", "|---|---:|---:|---:|"]
        lines.extend(f"| {row['constraint']} | {row['observed_lhs']:.12g} | {row['limit']:.12g} | {row['slack']:.12g} |"
                     for row in result["constraint_slack"])
    else:
        lines.append("No pure or two-policy mixture satisfies the declared constraints.")
    lines += ["", "The search covers pure and two-policy mixtures only. It does not claim optimality over mixtures with larger support.",
              "Opponent models are constructed finite scenarios and do not estimate real-world frequencies or profitability.", ""]
    (output_dir / f"{stem}.md").write_text("\n".join(lines))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--prior-json", type=Path, required=True)
    parser.add_argument("--reference-candidate", required=True)
    parser.add_argument("--safety-json", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    result = analyze(args.matrix, json.loads(args.prior_json.read_text()),
                     args.reference_candidate, json.loads(args.safety_json.read_text()))
    write_report(result, args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
