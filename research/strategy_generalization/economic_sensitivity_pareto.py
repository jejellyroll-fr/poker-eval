"""Sensitivity and Pareto summaries from an explicit finite-model scenario."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path
from typing import Any

from economic_break_even import pairwise_threshold
from mixed_minimax_regret import solve_mixed_minimax_regret

# These IDs identify computed policies in sensitivity and safety reports. A
# pure policy using one of them would be indistinguishable in downstream
# reports. Keep the public IDs stable and reject such inputs explicitly.
_RESERVED_POLICY_IDS = frozenset({
    "historical_mixed_minimax_regret",
    "global_safety_optimum",
    "restricted_two_policy_optimum",
})


def _load_json(raw: bytes) -> Any:
    """Reject duplicate object keys before JSON decoding can discard an ID."""
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key {key!r}")
            result[key] = value
        return result

    def finite_constant(value: str) -> None:
        raise ValueError(f"JSON numeric constants must be finite, got {value}")

    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=finite_constant)


def _finite(value: Any, label: str) -> float:
    numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
    try:
        result = float(value) if numeric else math.nan
    except OverflowError as error:
        raise ValueError(f"{label} must be finite numeric") from error
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite numeric")
    return result


def _prior(values: Mapping[str, float], models: list[str], label: str) -> dict[str, float]:
    if set(values) != set(models):
        raise ValueError(f"{label} must define every supported model ID exactly once")
    result = {model: _finite(values[model], f"{label}/{model}") for model in models}
    if any(weight < 0 for weight in result.values()) or not math.isclose(sum(result.values()), 1.0, abs_tol=1e-12, rel_tol=0.0):
        raise ValueError(f"{label} weights must be nonnegative and sum to one")
    return result


def _mixture_vector(mixture: Mapping[str, float], matrix: Mapping[str, Mapping[str, float]],
                    models: list[str]) -> dict[str, Fraction]:
    """Exact per-model EV of a hero mixture.

    Normalizing by the exact weight sum keeps a convex combination of equal
    values equal to them, whatever the chip magnitude.
    """
    weights = {candidate: Fraction(weight) for candidate, weight in mixture.items()}
    total = sum(weights.values())
    return {model: sum(weight * Fraction(matrix[candidate][model])
                       for candidate, weight in weights.items()) / total
            for model in models}


def _markdown_cell(value: str) -> str:
    return html.escape(value, quote=False).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _source_reference(path: Path, content: bytes) -> dict[str, str]:
    """Record a reproducible identity without disclosing local checkout paths."""
    root = Path(__file__).resolve().parents[2]
    resolved = path.resolve()
    try:
        display = resolved.relative_to(root).as_posix()
        scope = "repository_relative"
    except ValueError:
        display = resolved.name
        scope = "external_filename_only"
    return {"path": display, "path_scope": scope, "sha256": hashlib.sha256(content).hexdigest()}


def analyze_sensitivity(matrix_artifact: Path, minimax_report: Path, scenario_path: Path) -> dict[str, Any]:
    matrix_bytes = matrix_artifact.read_bytes()
    matrix_doc = _load_json(matrix_bytes)
    if matrix_doc.get("schema") != "pe-finite-opponent-robustness/v1":
        raise ValueError("unsupported historical opponent model artifact")
    scenario_bytes = scenario_path.read_bytes()
    scenario = _load_json(scenario_bytes)
    if scenario.get("schema") != "pe-economic-sensitivity-scenarios/v1":
        raise ValueError("unsupported scenario schema")
    raw_matrix = matrix_doc.get("candidate_ev_by_model_chips")
    if not isinstance(raw_matrix, dict) or not raw_matrix:
        raise ValueError("historical opponent matrix must contain candidates")
    first_row = next(iter(raw_matrix.values()))
    if not isinstance(first_row, dict) or not first_row:
        raise ValueError("historical opponent matrix rows must contain model IDs")
    model_ids = sorted(first_row)
    candidate_ids = sorted(raw_matrix)
    if any(not identifier.strip() for identifier in candidate_ids + model_ids):
        raise ValueError("candidate and model IDs must be nonempty")
    collisions = sorted(set(candidate_ids) & _RESERVED_POLICY_IDS)
    if collisions:
        raise ValueError(f"candidate IDs collide with reserved derived policy IDs: {collisions}")
    matrix = {}
    for candidate, row in raw_matrix.items():
        if not isinstance(row, dict) or set(row) != set(model_ids):
            raise ValueError(f"candidate {candidate!r} must define the exact supported model IDs")
        matrix[candidate] = {model: _finite(row[model], f"{candidate}/{model}") for model in model_ids}

    mini_bytes = minimax_report.read_bytes()
    mini = _load_json(mini_bytes)
    if (mini.get("schema") != "pe-mixed-minimax-regret/v1"
            or mini.get("source_artifact", {}).get("sha256") != hashlib.sha256(matrix_bytes).hexdigest()):
        raise ValueError("minimax report is not bound to this exact historical matrix")
    if (len(mini.get("candidate_ids", [])) != len(candidate_ids)
            or len(mini.get("opponent_model_ids", [])) != len(model_ids)
            or set(mini.get("candidate_ids", [])) != set(candidate_ids)
            or set(mini.get("opponent_model_ids", [])) != set(model_ids)):
        raise ValueError("minimax report candidate/model sets do not match the historical matrix")
    reported_matrix = mini.get("candidate_ev_by_model_chips")
    if not isinstance(reported_matrix, dict) or set(reported_matrix) != set(candidate_ids):
        raise ValueError("minimax report is missing its exact candidate matrix")
    for candidate in candidate_ids:
        if not isinstance(reported_matrix[candidate], dict) or set(reported_matrix[candidate]) != set(model_ids):
            raise ValueError("minimax report model IDs do not match the historical matrix")
        for model in model_ids:
            if not math.isclose(_finite(reported_matrix[candidate][model], "minimax matrix EV"),
                                matrix[candidate][model], rel_tol=0.0, abs_tol=1e-12):
                raise ValueError("minimax report EV matrix differs from the historical matrix")
    minimax_mix = _prior(mini.get("candidate_weights", {}), candidate_ids, "minimax candidate weights")
    best_by_model = {model: max(matrix[candidate][model] for candidate in candidate_ids) for model in model_ids}
    minimax_vector = _mixture_vector(minimax_mix, matrix, model_ids)
    actual_regrets = {model: float(Fraction(best_by_model[model]) - minimax_vector[model])
                      for model in model_ids}
    declared_regrets = mini.get("expected_regret_by_model_chips")
    declared_worst = _finite(mini.get("worst_case_expected_regret_chips"), "minimax worst-case regret")
    if (not isinstance(declared_regrets, dict) or set(declared_regrets) != set(model_ids)
            or any(not math.isclose(_finite(declared_regrets[m], "minimax model regret"), actual_regrets[m],
                                    rel_tol=1e-10, abs_tol=1e-9) for m in model_ids)
            or not math.isclose(declared_worst, max(actual_regrets.values()), rel_tol=1e-10, abs_tol=1e-9)):
        raise ValueError("minimax candidate weights do not match the report's regret certificate")
    # A self-consistent report can still describe a suboptimal mixture.
    optimum = solve_mixed_minimax_regret(matrix)["worst_case_expected_regret_chips"]
    if not math.isclose(max(actual_regrets.values()), optimum, rel_tol=1e-10, abs_tol=1e-9):
        raise ValueError("reported candidate weights are not a minimax-regret optimum of this matrix")
    candidate_mixtures: dict[str, dict[str, float]] = {
        candidate: {name: float(name == candidate) for name in candidate_ids}
        for candidate in candidate_ids
    }
    candidate_mixtures["historical_mixed_minimax_regret"] = minimax_mix
    for mix_id, mix in candidate_mixtures.items():
        if set(mix) != set(candidate_ids) or any(not math.isfinite(float(w)) or float(w) < 0 for w in mix.values()) or not math.isclose(sum(mix.values()), 1.0, abs_tol=1e-12, rel_tol=0.0):
            raise ValueError(f"hero policy mixture {mix_id!r} is invalid")

    if any(not name.strip() for name in scenario["opponent_priors"]):
        raise ValueError("opponent prior IDs must be nonempty")
    priors = {name: _prior(scenario["opponent_priors"][name], model_ids, name)
              for name in sorted(scenario["opponent_priors"])}
    points = sorted(_finite(point, "passive-model weight") for point in scenario["two_model_passive_weights"])
    if not points or any(point < 0 or point > 1 for point in points):
        raise ValueError("two-model weights must be a nonempty sequence in [0,1]")
    solver_id = scenario["solver_model_id"]
    passive_id = scenario["passive_model_id"]
    if solver_id not in model_ids or passive_id not in model_ids or solver_id == passive_id:
        raise ValueError("two-model sensitivity IDs must be distinct supported models")
    two_model_prior_ids = []
    declared_priors = frozenset(priors)
    for p in points:
        base_name = f"solver_passive_p_{p:.12g}"
        prior_name = base_name
        suffix = 2
        while prior_name in priors:
            if prior_name in declared_priors:
                raise ValueError(f"opponent prior {prior_name!r} collides with a generated two-model prior")
            prior_name = f"{base_name}__{suffix}"
            suffix += 1
        two_model_prior_ids.append(prior_name)
        priors[prior_name] = {model: (1 - p if model == solver_id else p if model == passive_id else 0.0)
                              for model in model_ids}

    # Use the same normalized, exact policy vectors for scores and Pareto
    # comparisons. This avoids disagreement caused by rounded mixture weights.
    exact_vectors = {name: _mixture_vector(mixture, matrix, model_ids)
                     for name, mixture in candidate_mixtures.items()}

    def chip_value(value: Fraction) -> float:
        try:
            return float(value)
        except OverflowError as error:
            raise ValueError("economic result is outside the finite chip range") from error

    scores = {}
    ranking = {}
    for prior_name, prior in priors.items():
        weights = {model: Fraction(prior[model]) for model in model_ids}
        total = sum(weights.values())
        exact_scores = {name: sum(weights[model] * vector[model] for model in model_ids) / total
                        for name, vector in exact_vectors.items()}
        best = max(exact_scores.values())
        scores[prior_name] = {name: chip_value(value) for name, value in exact_scores.items()}
        ranking[prior_name] = {
            "best_mixtures": sorted(name for name, value in exact_scores.items() if value == best),
            "best_ev_chips": chip_value(best),
            "regret_from_best_by_mixture_chips": {
                name: chip_value(best - value) for name, value in exact_scores.items()
            },
        }

    vectors = {name: {model: float(value) for model, value in vector.items()}
               for name, vector in exact_vectors.items()}
    pareto = []
    dominated_by = {}
    for candidate, vector in exact_vectors.items():
        dominators = [other for other, challenger in exact_vectors.items() if other != candidate
                      and all(challenger[model] >= vector[model] for model in model_ids)
                      and any(challenger[model] > vector[model] for model in model_ids)]
        if not dominators:
            pareto.append(candidate)
        else:
            dominated_by[candidate] = dominators

    transfer = "certified_transfer"
    argmax = "target_category_argmax"
    if transfer not in matrix or argmax not in matrix:
        raise ValueError("historical matrix must contain the break-even reference policies")
    crossing = pairwise_threshold(matrix[transfer][solver_id], matrix[transfer][passive_id],
                                  matrix[argmax][solver_id], matrix[argmax][passive_id])
    p_star_from_matrix = crossing["feasible_probability_crossing"]
    reported_p_star = _finite(scenario["break_even_reference"]["passive_weight"], "break-even reference")
    if (not 0 <= reported_p_star <= 1 or p_star_from_matrix is None
            or crossing["status"] not in {"UNIQUE_CROSSING", "ENDPOINT_TIE"}
            or not math.isclose(p_star_from_matrix, reported_p_star, rel_tol=1e-12, abs_tol=1e-12)):
        raise ValueError("historical matrix feasible crossing differs from the declared #713 reference")

    return {"schema": "pe-economic-sensitivity-pareto/v1",
            "matrix_revision": "historical-opponent-robustness-v1",
            "source_artifacts": {
                "opponent_matrix": _source_reference(matrix_artifact, matrix_bytes),
                "mixed_minimax_report": _source_reference(minimax_report, mini_bytes),
                "scenario_file": _source_reference(scenario_path, scenario_bytes),
            "break_even_report_sha256_declared_unverified": scenario["break_even_reference"]["report_sha256"],
            },
            "candidate_policy_mixtures": candidate_mixtures,
            "opponent_model_priors": priors,
            "two_model_sensitivity_prior_ids": two_model_prior_ids,
            "expected_ev_chips_by_prior_and_policy_mixture": scores,
            "best_mixtures_and_regret_by_prior": ranking,
            "per_model_ev_vectors_chips": vectors,
            "pareto_frontier_mixtures": sorted(pareto),
            "dominated_by": dominated_by,
            "two_model_crossing": {"solver_model_id": solver_id, "passive_model_id": passive_id,
                                   "passive_weight": p_star_from_matrix,
                                   "algebraic_crossing": crossing["algebraic_crossing"],
                                   "feasible_probability_crossing": p_star_from_matrix,
                                   "crossing_status": crossing["crossing_status"],
                                   "semantics": "opponent type sampled once before hand"},
            "weight_semantics": {"hero_policy_mixture": "probability of selecting a complete candidate policy before the hand",
                                 "opponent_model_prior": "probability mass over fixed opponent model IDs before the hand",
                                 "these_weights_are_not_interchangeable": True},
            "limitations": ["Historical eight-model matrix only; registry-v2 is a separate revision.",
                            "Finite model family only; no population inference or adaptive opponent model."]}


def write_report(result: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = "economic-sensitivity-pareto-v1"
    (out_dir / f"{stem}.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (out_dir / f"{stem}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["opponent_prior", "hero_policy_mixture", "hero_policy_weights_json", "expected_ev_chips", "regret_from_best_chips"])
        for prior, values in result["expected_ev_chips_by_prior_and_policy_mixture"].items():
            regrets = result["best_mixtures_and_regret_by_prior"][prior]["regret_from_best_by_mixture_chips"]
            for mixture, ev in values.items():
                writer.writerow([prior, mixture,
                                 json.dumps(result["candidate_policy_mixtures"][mixture], sort_keys=True),
                                 ev, regrets[mixture]])
    lines = ["# Historical economic sensitivity and Pareto report", "",
             f"Historical matrix SHA-256: `{result['source_artifacts']['opponent_matrix']['sha256']}`.",
             f"#717 mixed-minimax report SHA-256: `{result['source_artifacts']['mixed_minimax_report']['sha256']}`.",
             f"#713 break-even report SHA-256 (scenario declaration; not verified against a report artifact): `{result['source_artifacts']['break_even_report_sha256_declared_unverified']}`.", "",
             "Hero mixture weights select a complete policy before the hand. Opponent prior weights select a fixed opponent model before the hand. They are separate quantities.", "",
             f"Pareto frontier: {', '.join(map(_markdown_cell, result['pareto_frontier_mixtures']))}.",
             f"The historical solver/passive crossing recomputes to p={result['two_model_crossing']['passive_weight']:.12f}.", "",
             "## Prior sensitivity", "", "| Opponent prior | Best policy mixture | Best EV (chips) |", "|---|---|---:|"]
    for prior, info in result["best_mixtures_and_regret_by_prior"].items():
        best_names = ", ".join(map(_markdown_cell, info["best_mixtures"]))
        lines.append(f"| {_markdown_cell(prior)} | {best_names} | {info['best_ev_chips']:.12f} |")
    lines += ["", "See the SVG for EV across the explicit solver/passive model-weight scenarios.", ""]
    (out_dir / f"{stem}.md").write_text("\n".join(lines), encoding="utf-8")
    _write_svg(result, out_dir / f"{stem}.svg")


def _write_svg(result: dict[str, Any], path: Path) -> None:
    passive = result["two_model_crossing"]["passive_model_id"]
    p_names = result["two_model_sensitivity_prior_ids"]
    p_names = sorted(p_names, key=lambda name: result["opponent_model_priors"][name][passive])
    values = result["expected_ev_chips_by_prior_and_policy_mixture"]
    policies = list(result["candidate_policy_mixtures"])
    width, height, margin, legend_width = 900, 520, 65, 245
    plot_right = width - margin - legend_width
    observed = [values[p][s] for p in p_names for s in policies]
    low, high = min(observed), max(observed)
    pad = max(1.0, (high - low) * 0.1)
    low, high = low - pad, high + pad
    colors = ["#1769aa", "#e17c05", "#2d8a57", "#8e5bb7"]
    def point_x(probability: float) -> float:
        return margin + probability * (plot_right - margin)
    def point_y(value: float) -> float:
        return height - margin - (value - low) / (high - low) * (height - 2 * margin)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             '<text x="450" y="28" text-anchor="middle" font-family="sans-serif" font-size="17">Policy EV under explicit solver/passive opponent priors</text>',
             f'<path d="M {margin} 50 V {height-margin} H {plot_right}" fill="none" stroke="#333"/>']
    for tick in (0.0, 0.25, 0.5, 0.75, 1.0):
        x = point_x(tick)
        parts.append(f'<path d="M {x:.2f} {height-margin} v 4" stroke="#333"/>')
        parts.append(f'<text x="{x:.2f}" y="{height-margin+17}" text-anchor="middle" font-family="sans-serif" font-size="9">p={tick:.2f}</text>')
    for policy_index, policy in enumerate(policies):
        color = colors[policy_index % len(colors)]
        coords = " ".join(f"{point_x(result['opponent_model_priors'][name][passive]):.2f},{point_y(values[name][policy]):.2f}" for name in p_names)
        parts.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="2.5"/>')
        parts.append(f'<text x="{plot_right+18}" y="{65+policy_index*20}" font-family="sans-serif" font-size="11" fill="{color}">— {html.escape(policy)}</text>')
    for name in p_names:
        p = result["opponent_model_priors"][name][passive]
        parts.append(f'<circle cx="{point_x(p):.2f}" cy="{point_y(values[name][policies[0]]):.2f}" r="2.5" fill="#333"/>')
    parts.append('</svg>')
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--minimax", type=Path, required=True)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    result = analyze_sensitivity(args.matrix, args.minimax, args.scenarios)
    write_report(result, args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
