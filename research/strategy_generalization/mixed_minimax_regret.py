"""Exact bounded mixed-strategy minimax regret for finite EV matrices.

A complete candidate policy is sampled once before a hand. The selected policy
is fixed for that hand. Regret is measured against the best fixed candidate
for each declared opponent model.
"""

from __future__ import annotations

import argparse
import colorsys
import csv
import hashlib
import html
import itertools
import json
import math
from collections.abc import Mapping, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any

from minimax_json import decode_json_object

SCHEMA = "pe-mixed-minimax-regret/v2"
ABS_TOL = 1e-10
REL_TOL = 1e-12
MAX_ENUMERATION_SYSTEMS = 250_000
MAX_DIMENSION = 12
HISTORICAL_MATRIX_SHA256 = "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8"


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a numeric value")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} is outside the finite float range") from error
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite numeric")
    if isinstance(value, int) and int(result) != value:
        raise ValueError(f"{label} is not exactly representable as binary64")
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


def _solve_square(matrix: list[list[int]], rhs: list[int]) -> tuple[list[int], int] | None:
    """Solve an integer system exactly as ``numerators / determinant``.

    Fraction-free Gauss-Jordan elimination: every division below is exact, so no
    pivot threshold exists and a singular system is exactly singular. The
    returned determinant is positive.
    """
    n = len(rhs)
    augmented = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    previous = 1
    for column in range(n):
        pivot = next((row for row in range(column, n) if augmented[row][column]), None)
        if pivot is None:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        pivot_row = augmented[column]
        diagonal = pivot_row[column]
        for row in range(n):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [(diagonal * value - factor * pivot_value) // previous
                              for value, pivot_value in zip(augmented[row], pivot_row)]
        previous = diagonal
    sign = -1 if previous < 0 else 1
    return [sign * augmented[row][n] for row in range(n)], sign * previous


def solve_mixed_minimax_regret(
    candidate_evs: Mapping[str, Mapping[str, float]],
    models: Sequence[str] | None = None,
    *,
    abs_tol: float = ABS_TOL,
    rel_tol: float = REL_TOL,
) -> dict[str, Any]:
    """Solve min_w max_m regret(w,m) by enumerating bounded LP vertices.

    `candidate_evs[candidate][model]` is a certified or otherwise declared
    fixed-policy EV. The declared binary64 values are solved in exact rational
    arithmetic, so no payoff, however large, can change the numerical treatment
    of the others; values are rounded to floats only in the report. `abs_tol`
    (chips) and `rel_tol` only decide which models are listed as binding.
    The matrix is limited to twelve candidates and models, and enumeration to
    a measured number of vertex systems; larger problems need a separate LP
    backend.
    """
    if not isinstance(candidate_evs, Mapping) or not candidate_evs:
        raise ValueError("candidate EV matrix must be a nonempty mapping")
    candidates = sorted(candidate_evs)
    model_ids = sorted(models if models is not None else next(iter(candidate_evs.values())))
    if not model_ids or len(set(model_ids)) != len(model_ids):
        raise ValueError("model IDs must be nonempty and unique")
    if len(candidates) > MAX_DIMENSION or len(model_ids) > MAX_DIMENSION:
        raise ValueError("exact vertex enumeration is bounded to at most twelve candidates and models")
    if abs_tol < 0 or rel_tol < 0 or not math.isfinite(abs_tol + rel_tol):
        raise ValueError("tolerances must be finite and nonnegative")

    values: dict[str, dict[str, float]] = {}
    for candidate in candidates:
        row = candidate_evs[candidate]
        if not isinstance(row, Mapping) or set(row) != set(model_ids):
            raise ValueError(f"candidate {candidate!r} must have exactly the declared model values")
        values[candidate] = {model: _finite(row[model], f"{candidate}/{model}") for model in model_ids}
    oracle = {model: max(values[candidate][model] for candidate in candidates)
              for model in model_ids}
    regrets = {
        candidate: {model: Fraction(oracle[model]) - Fraction(values[candidate][model])
                    for model in model_ids}
        for candidate in candidates
    }

    def chips(value: Fraction, label: str) -> float:
        try:
            return float(value)
        except OverflowError as error:
            raise ValueError(f"{label} is outside the finite chip range") from error

    # Fail on unreportable regrets before doing any enumeration.
    regret_chips = {
        candidate: {model: chips(value, "pure-policy regret") for model, value in row.items()}
        for candidate, row in regrets.items()
    }

    # Equal EV rows are one LP point: use the last name of each group for a
    # deterministic representative. A weakly
    # dominated policy can be replaced without worsening any model's regret.
    rows_by_values: dict[tuple[float, ...], list[str]] = {}
    for candidate in candidates:
        rows_by_values.setdefault(tuple(values[candidate][model] for model in model_ids), []).append(candidate)
    equivalence_classes = [members for members in rows_by_values.values() if len(members) > 1]
    weakly_dominated = {candidate for candidate in candidates if any(
        all(values[other][model] >= values[candidate][model] for model in model_ids)
        and any(values[other][model] > values[candidate][model] for model in model_ids)
        for other in candidates
    )}
    strictly_dominated = {candidate for candidate in candidates if any(
        all(values[other][model] > values[candidate][model] for model in model_ids)
        for other in candidates
    )}
    active_candidates = [members[-1] for members in rows_by_values.values()
                         if members[-1] not in weakly_dominated]
    max_support = min(len(active_candidates), len(model_ids))
    vertex_systems = len(active_candidates) + sum(
        math.comb(len(active_candidates), support_size)
        * math.comb(len(model_ids), support_size)
        for support_size in range(2, max_support + 1)
    )
    if vertex_systems > MAX_ENUMERATION_SYSTEMS:
        raise ValueError(
            "exact vertex enumeration exceeds the measured work budget: "
            f"{vertex_systems} support/model systems > {MAX_ENUMERATION_SYSTEMS}"
        )
    candidates_list = list(candidates)
    models_list = list(model_ids)

    # One common denominator turns every system into integers.
    unit = math.lcm(*(value.denominator for row in regrets.values() for value in row.values()))
    scaled = {candidate: {model: value.numerator * (unit // value.denominator)
                          for model, value in row.items()}
              for candidate, row in regrets.items()}

    # For support size k, an LP optimum has a vertex with k active model
    # constraints (size one is a pure policy). Objectives compare exactly;
    # exact ties take the lexicographically smallest weight vector.
    best: tuple[Fraction, tuple[Fraction, ...]] | None = None

    def consider(support: tuple[str, ...], numerators: list[int], determinant: int) -> None:
        nonlocal best
        total = max(sum(weight * scaled[candidate][model]
                        for weight, candidate in zip(numerators, support))
                    for model in models_list)
        objective = Fraction(total, determinant * unit)
        if best is not None and objective > best[0]:
            return
        share = {candidate: Fraction(weight, determinant)
                 for weight, candidate in zip(numerators, support)}
        full_weights = tuple(share.get(candidate, Fraction(0)) for candidate in candidates_list)
        if best is None or (objective, full_weights) < best:
            best = (objective, full_weights)

    for candidate in active_candidates:
        consider((candidate,), [1], 1)
    for support_size in range(2, max_support + 1):
        for support in itertools.combinations(active_candidates, support_size):
            for active_models in itertools.combinations(models_list, support_size):
                # The active models share the worst-case regret, so their
                # differences vanish; with sum(w) = 1 this fixes the weights.
                first = active_models[0]
                equations = [[scaled[candidate][model] - scaled[candidate][first] for candidate in support]
                             for model in active_models[1:]]
                equations.append([1] * support_size)
                solution = _solve_square(equations, [0] * (support_size - 1) + [1])
                if solution is None:
                    continue
                numerators, determinant = solution
                if any(weight < 0 for weight in numerators):
                    continue
                consider(support, numerators, determinant)

    if best is None:
        raise ValueError("no feasible minimax-regret vertex found")
    objective, exact_weights = best
    mixture = dict(zip(candidates_list, exact_weights))
    weights = {candidate: float(value) for candidate, value in mixture.items()}
    per_model = {model: sum(mixture[candidate] * regrets[candidate][model] for candidate in candidates_list)
                 for model in models_list}
    # A model is listed as binding when its slack is within the tolerance. Both
    # terms shrink with the objective, so the list does not depend on the chip unit
    # for small games, and no unrelated payoff can widen it.
    active_gap = Fraction(abs_tol) * min(Fraction(1), objective) + Fraction(rel_tol) * objective
    active_models = [model for model in models_list if objective - per_model[model] <= active_gap]
    pure_regret = {candidate: max(regrets[candidate].values()) for candidate in candidates_list}
    best_pure = min(pure_regret.values())
    improvement = float((best_pure - objective) / best_pure) if best_pure > 0 else 0.0
    return {
        "schema": SCHEMA,
        "mixture_semantics": "sample_complete_policy_once_before_hand_then_keep_fixed",
        "candidate_ids": candidates_list,
        "opponent_model_ids": models_list,
        "candidate_ev_by_model_chips": values,
        "per_model_best_candidate_ev_chips": oracle,
        "regret_by_pure_candidate_and_model_chips": regret_chips,
        "candidate_weights": weights,
        "support": [candidate for candidate in candidates_list if weights[candidate] > 0.0],
        "active_worst_case_models": active_models,
        "expected_regret_by_model_chips": {
            model: chips(value, "mixture regret") for model, value in per_model.items()
        },
        "worst_case_expected_regret_chips": chips(objective, "worst-case regret"),
        "best_pure_candidate_regret_chips": chips(best_pure, "best pure-candidate regret"),
        "regret_improvement_vs_best_pure_fraction": improvement,
        "exact_vertex_enumeration": True,
        "arithmetic": "exact_rational_over_declared_binary64_evs",
        "tolerances": {
            "absolute_chips": abs_tol,
            "relative": rel_tol,
            "active_model_gap_chips": chips(active_gap, "active-model tolerance"),
        },
        "enumerated_vertex_systems": vertex_systems,
        "enumeration_systems": vertex_systems,
        "enumeration_system_limit": MAX_ENUMERATION_SYSTEMS,
        "strictly_dominated_candidates_excluded": sorted(strictly_dominated),
        "weakly_dominated_candidates_excluded": sorted(weakly_dominated),
        "finite_ev_equivalence_classes": equivalence_classes,
        "equivalent_candidate_groups": equivalence_classes,
        "limitations": ["Finite candidate and declared opponent-model family only.",
                        "Randomization selects a complete fixed policy before each hand.",
                        "No population or adaptive-opponent guarantee."],
    }


def load_historical_matrix(path: Path) -> tuple[dict[str, dict[str, float]], str]:
    payload = path.read_bytes()
    source_sha = hashlib.sha256(payload).hexdigest()
    if source_sha != HISTORICAL_MATRIX_SHA256:
        raise ValueError("historical opponent-robustness artifact SHA-256 mismatch")
    report = decode_json_object(payload)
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
    result["source_artifact"] = {**_artifact_reference(path), "sha256": source_sha}
    return result, source_sha


def _markdown_cell(value: str) -> str:
    return html.escape(value, quote=False).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def write_outputs(result: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = "mixed-minimax-regret-v2"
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
        lines.append(f"| {_markdown_cell(candidate)} | {weight:.12f} | {max(pure.values()):.12f} |")
    lines.extend(["", "## Expected regret by opponent model", "", "| Model | Regret (chips) |", "|---|---:|"])
    for model, regret in result["expected_regret_by_model_chips"].items():
        lines.append(f"| {_markdown_cell(model)} | {regret:.12f} |")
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
    legend_rows = math.ceil((len(candidates) + 1) / 2)
    width, height, margin = 1050, 620 + 18 * legend_rows, 80
    chart_bottom = height - 80 - 18 * legend_rows
    chart_height = chart_bottom - 100
    group_width = (width - 2 * margin) / max(1, len(models))
    bar_width = min(22.0, group_width / (len(candidates) + 2))
    palette = []
    for index in range(len(candidates)):
        red, green, blue = colorsys.hsv_to_rgb(index / max(1, len(candidates)), 0.72, 0.72)
        palette.append(f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}")
    elements = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                '<rect width="100%" height="100%" fill="white"/>',
                '<text x="525" y="32" text-anchor="middle" font-family="sans-serif" font-size="18">Per-model regret: pure candidates and mixed policy</text>',
                f'<path d="M {margin} 60 V {chart_bottom} H {width-margin}" fill="none" stroke="#333"/>']
    for model_index, model in enumerate(models):
        center = margin + group_width * (model_index + 0.5)
        entries = [(candidate, regret[candidate][model]) for candidate in candidates] + [("mixed", mixed[model])]
        start = center - len(entries) * bar_width / 2
        for item_index, (name, value) in enumerate(entries):
            bar_height = chart_height * value / maximum
            color = "#222222" if name == "mixed" else palette[candidates.index(name)]
            x = start + item_index * bar_width
            y = chart_bottom - bar_height
            elements.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{bar_width-2:.2f}" height="{bar_height:.2f}" fill="{color}"/>')
        label = html.escape(model.replace("_seat0", ""), quote=True)
        elements.append(f'<text x="{center:.2f}" y="{chart_bottom+18}" text-anchor="middle" font-family="sans-serif" font-size="8">{label}</text>')
    legend_items = [(candidate, palette[index]) for index, candidate in enumerate(candidates)] + [("mixed policy", "#222222")]
    legend_y = chart_bottom + 48
    for index, (label, color) in enumerate(legend_items):
        column, row = divmod(index, legend_rows)
        x = margin + column * ((width - 2 * margin) / 2)
        y = legend_y + row * 18
        elements.append(f'<rect x="{x:.2f}" y="{y-10:.2f}" width="10" height="10" fill="{color}"/>')
        elements.append(f'<text x="{x+15:.2f}" y="{y:.2f}" font-family="sans-serif" font-size="11">{html.escape(label, quote=True)}</text>')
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
