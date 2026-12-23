"""Exact bounded mixed-strategy minimax regret for finite EV matrices.

A complete candidate policy is sampled once before a hand. The selected policy
is fixed for that hand. Regret is measured against the best fixed candidate
for each declared opponent model.
"""

from __future__ import annotations

import argparse
import colorsys
import csv
import decimal
import hashlib
import html
import itertools
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

SCHEMA = "pe-mixed-minimax-regret/v2"
ABS_TOL = 1e-10
REL_TOL = 1e-12
MAX_ENUMERATION_SYSTEMS = 250_000


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a numeric value")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} must be finite numeric") from error
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite numeric")
    return result


def _artifact_reference(path: Path) -> dict[str, str]:
    """Return checkout-independent path provenance for a matrix input."""
    resolved = path.resolve()
    repository_root = Path(__file__).resolve().parents[2]
    try:
        relative = resolved.relative_to(repository_root)
    except ValueError:
        return {"path": path.name, "path_scope": "external"}
    return {"path": relative.as_posix(), "path_scope": "repository"}


def _solve_square(matrix: list[list[float]], rhs: list[float]) -> list[float] | None:
    n = len(rhs)
    augmented = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for row in augmented:
        row_scale = max((abs(value) for value in row[:-1]), default=0.0)
        if row_scale == 0.0 or not math.isfinite(row_scale):
            return None
        for index in range(n + 1):
            row[index] /= row_scale
    threshold = math.ulp(1.0) * max(1, n) * 32
    for column in range(n):
        pivot = max(range(column, n), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) <= threshold:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        for index in range(column, n + 1):
            augmented[column][index] /= divisor
        for row in range(n):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0:
                continue
            for index in range(column, n + 1):
                augmented[row][index] -= factor * augmented[column][index]
    return [augmented[row][n] for row in range(n)]


def solve_mixed_minimax_regret(
    candidate_evs: Mapping[str, Mapping[str, float]],
    models: Sequence[str] | None = None,
    *,
    abs_tol: float = ABS_TOL,
    rel_tol: float = REL_TOL,
) -> dict[str, Any]:
    """Solve min_w max_m regret(w,m) by enumerating bounded LP vertices.

    `candidate_evs[candidate][model]` is a certified or otherwise declared
    fixed-policy EV. Exact vertex enumeration has a measured work budget;
    larger problems need a separate LP backend.
    """
    if not isinstance(candidate_evs, Mapping) or not candidate_evs:
        raise ValueError("candidate EV matrix must be a nonempty mapping")
    candidates = sorted(candidate_evs)
    model_ids = sorted(models if models is not None else next(iter(candidate_evs.values())))
    if not model_ids or len(set(model_ids)) != len(model_ids):
        raise ValueError("model IDs must be nonempty and unique")
    if len(candidates) > 12 or len(model_ids) > 12:
        raise ValueError("exact vertex enumeration is bounded to at most twelve candidates and models")
    if abs_tol < 0 or rel_tol < 0 or not math.isfinite(abs_tol + rel_tol):
        raise ValueError("tolerances must be finite and nonnegative")

    values: dict[str, dict[str, float]] = {}
    for candidate in candidates:
        row = candidate_evs[candidate]
        if not isinstance(row, Mapping) or set(row) != set(model_ids):
            raise ValueError(f"candidate {candidate!r} must have exactly the declared model values")
        values[candidate] = {model: _finite(row[model], f"{candidate}/{model}") for model in model_ids}

    oracle_decimal = {model: max(decimal.Decimal.from_float(values[candidate][model])
                                 for candidate in candidates) for model in model_ids}
    oracle = {model: float(oracle_decimal[model]) for model in model_ids}
    regret_decimal = {
        candidate: {model: oracle_decimal[model] - decimal.Decimal.from_float(values[candidate][model])
                    for model in model_ids}
        for candidate in candidates
    }
    objective_scale = max((value for row in regret_decimal.values() for value in row.values()),
                          default=decimal.Decimal(0))
    if objective_scale > 0:
        regret_normalized = {candidate: {model: float(value / objective_scale)
                                         for model, value in row.items()}
                             for candidate, row in regret_decimal.items()}
        scale_float = float(objective_scale)
        if not math.isfinite(scale_float):
            raise ValueError("a regret value is outside the finite chip range")
    else:
        regret_normalized = {candidate: dict.fromkeys(model_ids, 0.0) for candidate in candidates}
        scale_float = 0.0
    tolerance_abs_normalized = abs_tol / max(1.0, scale_float)
    regrets = regret_normalized
    candidates_list = list(candidates)
    models_list = list(model_ids)

    rows_by_values: dict[tuple[float, ...], list[str]] = {}
    for candidate in candidates_list:
        row_key = tuple(values[candidate][model] for model in models_list)
        rows_by_values.setdefault(row_key, []).append(candidate)
    equivalent_candidate_groups = [group for group in rows_by_values.values() if len(group) > 1]
    # Equal EV rows describe the same LP point. A stable, lexicographically
    # last representative preserves the previous deterministic tie-breaking.
    unique_candidates = [group[-1] for group in rows_by_values.values()]

    solver_candidates = [candidate for candidate in unique_candidates if not any(
        other != candidate
        and all(values[other][model] >= values[candidate][model] for model in models_list)
        and any(values[other][model] > values[candidate][model] for model in models_list)
        for other in unique_candidates
    )]

    maximum_support = min(len(solver_candidates), len(models_list))
    enumeration_systems = len(solver_candidates) + sum(
        math.comb(len(solver_candidates), support_size) * math.comb(len(models_list), support_size)
        for support_size in range(2, maximum_support + 1)
    )
    if enumeration_systems > MAX_ENUMERATION_SYSTEMS:
        raise ValueError(
            "exact vertex enumeration exceeds the measured work budget: "
            f"{enumeration_systems} support/model systems > {MAX_ENUMERATION_SYSTEMS}"
        )

    # Pure policies are vertices with singleton support. For support size k>1,
    # an LP optimum has an equivalent vertex with k active model constraints.
    best: tuple[float, tuple[float, ...], tuple[str, ...], tuple[str, ...]] | None = None
    for support_size in range(1, min(len(candidates_list), len(models_list)) + 1):
        for support in itertools.combinations(solver_candidates, support_size):
            if support_size == 1:
                weights = (1.0,)
                mix_regret = max(regrets[support[0]].values())
                active = tuple(model for model in models_list
                               if abs(regrets[support[0]][model] - mix_regret) <= tolerance_abs_normalized + rel_tol * max(1.0, mix_regret))
                key = (mix_regret, tuple(1.0 if name == support[0] else 0.0 for name in candidates_list), support, active)
                if best is None or key[0] < best[0] - (tolerance_abs_normalized + rel_tol * max(1.0, best[0])) or (math.isclose(key[0], best[0], rel_tol=rel_tol, abs_tol=tolerance_abs_normalized) and key[1] < best[1]):
                    best = key
                continue
            for active_models in itertools.combinations(models_list, support_size):
                # Unknowns are the support weights followed by worst-case t.
                equations = [[regrets[candidate][model] for candidate in support] + [-1.0]
                             for model in active_models]
                equations.append([1.0] * support_size + [0.0])
                solution = _solve_square(equations, [0.0] * support_size + [1.0])
                if solution is None:
                    continue
                raw_weights, t = solution[:-1], solution[-1]
                feasibility_tol = tolerance_abs_normalized + rel_tol * max(1.0, abs(t), *(abs(x) for x in raw_weights))
                if t < -feasibility_tol or any(weight < -feasibility_tol for weight in raw_weights):
                    continue
                clipped = [max(0.0, weight) for weight in raw_weights]
                total = sum(clipped)
                if total <= 0:
                    continue
                normalized = [weight / total for weight in clipped]
                actual_regrets = {model: sum(normalized[index] * regrets[candidate][model]
                                             for index, candidate in enumerate(support))
                                  for model in models_list}
                objective = max(actual_regrets.values())
                if any(value > objective + feasibility_tol for value in actual_regrets.values()):
                    continue
                full_weights = tuple(normalized[support.index(candidate)] if candidate in support else 0.0
                                     for candidate in candidates_list)
                active = tuple(model for model, value in actual_regrets.items()
                               if abs(value - objective) <= abs_tol + rel_tol * max(1.0, objective))
                key = (objective, full_weights, support, active)
                if best is None or objective < best[0] - (tolerance_abs_normalized + rel_tol * max(1.0, best[0])) or (math.isclose(objective, best[0], rel_tol=rel_tol, abs_tol=tolerance_abs_normalized) and full_weights < best[1]):
                    best = key

    if best is None:
        raise ValueError("no feasible minimax-regret vertex found")
    objective, full_weights, support, active_models = best
    weights = {candidate: full_weights[index] for index, candidate in enumerate(candidates_list)}
    per_model = {model: sum(weights[candidate] * regrets[candidate][model] for candidate in candidates_list)
                 for model in models_list}
    pure_regret = {candidate: max(regrets[candidate].values()) for candidate in candidates_list}
    best_pure = min(pure_regret.values())
    improvement = (best_pure - objective) / best_pure if best_pure > 0 else 0.0
    return {
        "schema": SCHEMA,
        "mixture_semantics": "sample_complete_policy_once_before_hand_then_keep_fixed",
        "candidate_ids": candidates_list,
        "opponent_model_ids": models_list,
        "equivalent_candidate_groups": equivalent_candidate_groups,
        "enumeration_systems": enumeration_systems,
        "enumeration_system_limit": MAX_ENUMERATION_SYSTEMS,
        "candidate_ev_by_model_chips": values,
        "per_model_best_candidate_ev_chips": oracle,
        "regret_by_pure_candidate_and_model_chips": {
            candidate: {model: value * scale_float for model, value in row.items()}
            for candidate, row in regrets.items()
        },
        "candidate_weights": weights,
        "support": list(support),
        "active_worst_case_models": list(active_models),
        "expected_regret_by_model_chips": {model: value * scale_float
                                           for model, value in per_model.items()},
        "worst_case_expected_regret_chips": objective * scale_float,
        "best_pure_candidate_regret_chips": best_pure * scale_float,
        "regret_improvement_vs_best_pure_fraction": improvement,
        "exact_vertex_enumeration": True,
        "tolerances": {"absolute": abs_tol, "relative": rel_tol},
        "limitations": ["Finite candidate and declared opponent-model family only.",
                        "Randomization selects a complete fixed policy before each hand.",
                        "No population or adaptive-opponent guarantee."],
    }


def load_historical_matrix(path: Path) -> tuple[dict[str, dict[str, float]], str]:
    payload = path.read_bytes()
    report = json.loads(payload)
    if report.get("schema") != "pe-finite-opponent-robustness/v1":
        raise ValueError("unsupported historical opponent-robustness schema")
    matrix = report.get("candidate_ev_by_model_chips")
    result = solve_mixed_minimax_regret(matrix)
    result["matrix_revision"] = "historical-opponent-robustness-v1"
    reversals = report.get("ranking_reversals", [])
    strict = [entry for entry in reversals if entry.get("comparison") == "STRICT_REVERSAL"]
    duplicated_model_id = "target_category_argmax_seat0"
    result["historical_ranking_diagnostics"] = {
        "strict_reversals_across_declared_model_ids": len(strict),
        "strict_reversals_after_excluding_duplicate_model_id": sum(
            duplicated_model_id not in entry.get("models", []) for entry in strict
        ),
        "duplicate_group": ["certified_transfer_seat0", duplicated_model_id],
        "provenance": "ranking_reversals from the same historical artifact",
    }
    result["source_artifact"] = {
        **_artifact_reference(path), "sha256": hashlib.sha256(payload).hexdigest()
    }
    return result, hashlib.sha256(payload).hexdigest()


def write_outputs(result: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = "mixed-minimax-regret-v1"
    (out_dir / f"{stem}.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (out_dir / f"{stem}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["candidate", "mixture_weight", "pure_worst_case_regret_chips"])
        for candidate, weight in result["candidate_weights"].items():
            pure = max(result["regret_by_pure_candidate_and_model_chips"][candidate].values())
            writer.writerow([candidate, weight, pure])
    lines = ["# Mixed minimax-regret analysis", "",
             f"Matrix revision: `{result.get('matrix_revision', 'caller-supplied')}`.",
             f"Source SHA-256: `{result.get('source_artifact', {}).get('sha256', 'not supplied')}`.",
             "The complete policy is sampled once before a hand and held fixed.", "",
             f"Worst-case expected regret: **{result['worst_case_expected_regret_chips']:.12f} chips**.",
             f"Best pure-candidate regret: {result['best_pure_candidate_regret_chips']:.12f} chips.",
             f"Improvement versus best pure candidate: {result['regret_improvement_vs_best_pure_fraction']:.8%}.", "",
             "| Candidate | Mixture weight | Pure worst-case regret (chips) |", "|---|---:|---:|"]
    for candidate, weight in result["candidate_weights"].items():
        pure = result["regret_by_pure_candidate_and_model_chips"][candidate]
        lines.append(f"| {candidate} | {weight:.12f} | {max(pure.values()):.12f} |")
    lines.extend(["", "## Expected regret by opponent model", "", "| Model | Regret (chips) |", "|---|---:|"])
    for model, regret in result["expected_regret_by_model_chips"].items():
        lines.append(f"| {model} | {regret:.12f} |")
    lines += ["", "See the SVG for per-model regret. All conclusions apply only to this finite declared model set.", ""]
    (out_dir / f"{stem}.md").write_text("\n".join(lines), encoding="utf-8")
    _write_svg(result, out_dir / f"{stem}.svg")


def _write_svg(result: dict[str, Any], path: Path) -> None:
    models = result["opponent_model_ids"]
    candidates = result["candidate_ids"]
    regret = result["regret_by_pure_candidate_and_model_chips"]
    mixed = result["expected_regret_by_model_chips"]
    values = [mixed[m] for m in models] + [regret[c][m] for c in candidates for m in models]
    maximum = max(values, default=1.0) or 1.0
    width, height, margin = 1050, 760, 80
    group_width = (width - 2 * margin) / max(1, len(models))
    bar_width = min(22.0, group_width / (len(candidates) + 2))
    palette = {}
    for index, candidate in enumerate(candidates):
        red, green, blue = (
            round(channel * 255)
            for channel in colorsys.hsv_to_rgb(index / max(1, len(candidates)), 0.68, 0.76)
        )
        palette[candidate] = f"#{red:02X}{green:02X}{blue:02X}"
    plot_bottom = height - 190
    plot_height = plot_bottom - 60
    elements = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                '<rect width="100%" height="100%" fill="white"/>',
                '<text x="525" y="32" text-anchor="middle" font-family="sans-serif" font-size="18">Per-model regret: pure candidates and mixed policy</text>',
                f'<path d="M {margin} 60 V {plot_bottom} H {width-margin}" fill="none" stroke="#333"/>']
    for model_index, model in enumerate(models):
        center = margin + group_width * (model_index + 0.5)
        entries = [(candidate, regret[candidate][model]) for candidate in candidates] + [("mixed", mixed[model])]
        start = center - len(entries) * bar_width / 2
        for item_index, (name, value) in enumerate(entries):
            bar_height = plot_height * value / maximum
            color = "#222222" if name == "mixed" else palette[name]
            x = start + item_index * bar_width
            y = plot_bottom - bar_height
            elements.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{bar_width-2:.2f}" height="{bar_height:.2f}" fill="{color}"/>')
        label = html.escape(model.replace("_seat0", ""))
        elements.append(f'<text x="{center:.2f}" y="{plot_bottom+18}" text-anchor="middle" font-family="sans-serif" font-size="8">{label}</text>')
    legend_items = [(candidate, palette[candidate]) for candidate in candidates] + [("mixed policy", "#222222")]
    rows_per_column = (len(legend_items) + 1) // 2
    legend_top = height - 150
    for index, (name, color) in enumerate(legend_items):
        column, row = divmod(index, rows_per_column)
        x = margin + column * ((width - 2 * margin) / 2)
        y = legend_top + row * 22
        elements.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="10" height="10" fill="{color}"/>')
        elements.append(f'<text x="{x+16:.2f}" y="{y+9:.2f}" font-family="sans-serif" font-size="10">{html.escape(name)}</text>')
    elements.append('</svg>')
    path.write_text("\n".join(elements) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    result, _ = load_historical_matrix(args.artifact)
    write_outputs(result, args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
