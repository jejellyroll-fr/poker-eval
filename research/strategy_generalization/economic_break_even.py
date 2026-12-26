"""Offline fixed-candidate economics for a once-sampled two-model mixture.

The opponent type is sampled once before the hand and then held fixed. This
module does not model node-wise policy mixing, Bayesian type updates, or
adaptive opponents.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import itertools
import json
import math
import shlex
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path
from typing import Any

SCHEMA = "pe-economic-break-even/v1"
ABS_TOL = 1e-12
REL_TOL = 1e-12


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a finite number")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} must be a finite number") from error
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    return result


def _tol(*values: float, abs_tol: float, rel_tol: float) -> float:
    return abs_tol + rel_tol * max((abs(value) for value in values), default=0.0)


def _validated_domain_and_tolerances(
    domain: tuple[float, float], abs_tol: float, rel_tol: float
) -> tuple[float, float, float, float]:
    if not isinstance(domain, (tuple, list)) or len(domain) != 2:
        raise ValueError("probability domain must contain exactly two bounds")
    lo, hi = (_finite(domain[0], "domain lower bound"), _finite(domain[1], "domain upper bound"))
    if not (0 <= lo <= hi <= 1):
        raise ValueError("probability domain must satisfy 0 <= lower <= upper <= 1")
    abs_tol = _finite(abs_tol, "absolute tolerance")
    rel_tol = _finite(rel_tol, "relative tolerance")
    if abs_tol < 0 or rel_tol < 0:
        raise ValueError("tolerances must be nonnegative")
    return lo, hi, abs_tol, rel_tol


def pairwise_threshold(
    ev_at_model_a: float | None,
    ev_at_model_b: float | None,
    other_a: float | None,
    other_b: float | None,
    *,
    domain: tuple[float, float] = (0.0, 1.0),
    abs_tol: float = ABS_TOL,
    rel_tol: float = REL_TOL,
) -> dict[str, Any]:
    """Classify a linear EV crossing without projecting it into the domain.

    The algebraic root is diagnostic only. The feasible root is present only
    within the requested probability interval. Tolerances are retained for
    reporting and envelope ranking, and never move a root onto a boundary.
    """
    lo, hi, abs_tol, rel_tol = _validated_domain_and_tolerances(domain, abs_tol, rel_tol)
    raw = (ev_at_model_a, ev_at_model_b, other_a, other_b)
    values = tuple(None if v is None else _finite(v, "EV") for v in raw)
    common = {
        "domain": [lo, hi],
        "abs_tolerance": abs_tol,
        "rel_tolerance": rel_tol,
        "mixture_semantics": "opponent_type_sampled_once_before_hand",
    }
    if any(v is None for v in values):
        return {
            **common, "status": "UNSUPPORTED", "crossing_status": "UNSUPPORTED",
            "difference_at_model_a_chips": None, "difference_at_model_b_chips": None,
            "crossing_probability_model_b": None, "algebraic_crossing": None,
            "feasible_probability_crossing": None,
            "reason": "one or more candidate/model EV endpoints are unsupported",
        }
    a0, a1, b0, b1 = values
    d0, d1 = a0 - b0, a1 - b1
    if not all(math.isfinite(v) for v in (d0, d1, d1 - d0)):
        raise ValueError("EV differences are outside the finite chip range")

    # Subtract the represented endpoints exactly before computing the root.
    # This avoids rounding the differences before the rational calculation.
    x0, x1 = Fraction(a0) - Fraction(b0), Fraction(a1) - Fraction(b1)
    algebraic = feasible = None
    # Apply tolerance to differences, independently of a common EV offset.
    equivalent = (abs(d0) <= _tol(d0, abs_tol=abs_tol, rel_tol=rel_tol)
                  and abs(d1) <= _tol(d1, abs_tol=abs_tol, rel_tol=rel_tol))
    if equivalent and (x0 != 0 or x1 != 0):
        location, status = "EQUIVALENT_WITHIN_TOLERANCE", "EQUIVALENT"
    elif x0 == x1:
        location = "IDENTICAL" if x0 == 0 else "PARALLEL"
        status = "EQUIVALENT" if x0 == 0 else (
            "ALWAYS_A_BETTER" if x0 > 0 else "ALWAYS_B_BETTER"
        )
    else:
        root = x0 / (x0 - x1)
        try:
            algebraic = float(root)
        except OverflowError:
            algebraic = None
        if algebraic is not None and (not math.isfinite(algebraic)
                                      or (algebraic == 0 and root != 0)):
            algebraic = None
        if root < 0 or root > 1:
            location = "OUTSIDE_PROBABILITY_DOMAIN"
        elif root < Fraction(lo) or root > Fraction(hi):
            location = "OUTSIDE_REQUESTED_DOMAIN"
        elif (algebraic is None or
              (algebraic in (lo, hi) and root not in (Fraction(lo), Fraction(hi)))):
            # An interior root can round onto any requested boundary.
            # Do not publish that boundary as a crossing.
            location = "NUMERICALLY_UNRESOLVED"
        else:
            feasible = algebraic
            if root == 0:
                location = "AT_ZERO"
            elif root == 1:
                location = "AT_ONE"
            elif root in (Fraction(lo), Fraction(hi)):
                location = "AT_DOMAIN_BOUNDARY"
            else:
                location = "INTERIOR"
        if feasible is not None:
            status = "UNIQUE_CROSSING" if location == "INTERIOR" else "ENDPOINT_TIE"
        elif location == "NUMERICALLY_UNRESOLVED":
            status = "INCONCLUSIVE"
        else:
            midpoint = (Fraction(lo) + Fraction(hi)) / 2
            difference = (1 - midpoint) * x0 + midpoint * x1
            status = "ALWAYS_A_BETTER" if difference > 0 else "ALWAYS_B_BETTER"

    return {
        **common, "status": status, "crossing_status": location,
        "difference_at_model_a_chips": d0, "difference_at_model_b_chips": d1,
        "crossing_probability_model_b": feasible,
        "algebraic_crossing": algebraic,
        "feasible_probability_crossing": feasible,
    }


def analyze_two_model_envelope(
    candidate_evs: Mapping[str, Mapping[str, float]],
    model_a: str,
    model_b: str,
    *,
    domain: tuple[float, float] = (0.0, 1.0),
    abs_tol: float = ABS_TOL,
    rel_tol: float = REL_TOL,
) -> dict[str, Any]:
    if len(candidate_evs) < 1:
        raise ValueError("at least one candidate is required")
    if not model_a or not model_b or model_a == model_b:
        raise ValueError("two distinct non-empty model identifiers are required")
    domain_lo, domain_hi, abs_tol, rel_tol = _validated_domain_and_tolerances(domain, abs_tol, rel_tol)
    domain = (domain_lo, domain_hi)
    candidates = sorted(candidate_evs)
    points: dict[str, tuple[float, float]] = {}
    for candidate in candidates:
        row = candidate_evs[candidate]
        if model_a not in row or model_b not in row:
            raise ValueError(f"candidate {candidate!r} is missing a supported endpoint")
        points[candidate] = (_finite(row[model_a], f"{candidate}/{model_a}"),
                             _finite(row[model_b], f"{candidate}/{model_b}"))

    pairwise: list[dict[str, Any]] = []
    boundaries = {domain[0], domain[1]}
    for index, left in enumerate(candidates):
        for right in candidates[index + 1:]:
            outcome = pairwise_threshold(*points[left], *points[right], domain=domain,
                                         abs_tol=abs_tol, rel_tol=rel_tol)
            pair = {"candidate_a": left, "candidate_b": right, **outcome}
            pairwise.append(pair)
            crossing = outcome["crossing_probability_model_b"]
            if crossing is not None:
                boundaries.add(crossing)
    ordered = sorted(boundaries)

    def ev(candidate: str, p: float) -> float:
        a, b = points[candidate]
        return (1.0 - p) * a + p * b

    def winners_at(p: float) -> list[str]:
        probability = Fraction(p)
        scores = {name: (1 - probability) * Fraction(a) + probability * Fraction(b)
                  for name, (a, b) in points.items()}
        best = max(scores.values())
        return sorted(name for name, value in scores.items()
                      if best - value <= Fraction(abs_tol) + Fraction(rel_tol) * (best - value))

    envelope: list[dict[str, Any]] = []
    for left, right in itertools.pairwise(ordered):
        midpoint = (left + right) / 2
        scores = {candidate: ev(candidate, midpoint) for candidate in candidates}
        winners = winners_at(midpoint)
        envelope.append({"p_interval": [left, right], "best_candidates": winners,
                         "midpoint_ev_chips": {name: scores[name] for name in winners}})
    if domain[0] == domain[1]:
        scores = {candidate: ev(candidate, domain[0]) for candidate in candidates}
        winners = winners_at(domain[0])
        envelope.append({"p_interval": [domain[0], domain[1]], "best_candidates": winners,
                         "midpoint_ev_chips": {name: scores[name] for name in winners}})
    merged_envelope: list[dict[str, Any]] = []
    for region in envelope:
        if (merged_envelope and merged_envelope[-1]["best_candidates"] == region["best_candidates"]
                and merged_envelope[-1]["p_interval"][1] == region["p_interval"][0]):
            merged_envelope[-1]["p_interval"][1] = region["p_interval"][1]
        else:
            merged_envelope.append(region)
    for region in merged_envelope:
        midpoint = sum(region["p_interval"]) / 2
        region["midpoint_ev_chips"] = {
            candidate: ev(candidate, midpoint) for candidate in region["best_candidates"]
        }

    if any(pair["crossing_status"] == "NUMERICALLY_UNRESOLVED" for pair in pairwise):
        # A missing representable boundary can change the winner inside any
        # reported interval. Conservatively withhold the envelope certificate.
        merged_envelope = [{
            "p_interval": [domain_lo, domain_hi],
            "status": "NUMERICALLY_UNRESOLVED",
            "best_candidates": [],
            "possible_best_candidates": candidates,
            "midpoint_ev_chips": {},
        }]

    boundary_winners = []
    for probability in ordered:
        winners = winners_at(probability)
        boundary_winners.append({"p_model_b": probability, "best_candidates": winners})

    candidate_summary: dict[str, Any] = {}
    for candidate in candidates:
        regret_values = []
        for p in ordered:
            values = [ev(other, p) for other in candidates]
            regret_values.append(max(values) - ev(candidate, p))
        candidate_summary[candidate] = {
            "ev_model_a_chips": points[candidate][0],
            "ev_model_b_chips": points[candidate][1],
            "worst_case_ev_chips": min(ev(candidate, domain_lo), ev(candidate, domain_hi)),
            "maximum_regret_chips": max(regret_values),
        }
    sample_points = {domain[0], domain[1]}
    sample_points.update(domain[0] + (domain[1] - domain[0]) * fraction
                         for fraction in (0.25, 0.5, 0.75))
    sample_points.update(value for value in boundaries if domain[0] <= value <= domain[1])
    sampled_curve = [
        {"p_model_b": p, "candidate_ev_chips": {candidate: ev(candidate, p)
                                                   for candidate in candidates}}
        for p in sorted(sample_points)
    ]
    sampled_pairwise = [
        {"p_model_b": sample["p_model_b"],
         "candidate_a": pair["candidate_a"],
         "candidate_b": pair["candidate_b"],
         "difference_chips": (sample["candidate_ev_chips"][pair["candidate_a"]]
                              - sample["candidate_ev_chips"][pair["candidate_b"]])}
        for sample in sampled_curve for pair in pairwise
    ]
    return {
        "schema": SCHEMA,
        "model_a": model_a,
        "model_b": model_b,
        "domain": [domain[0], domain[1]],
        "mixture_semantics": "opponent_type_sampled_once_before_hand",
        "candidate_summary": candidate_summary,
        "sampled_curve": sampled_curve,
        "sampled_pairwise_differences": sampled_pairwise,
        "pairwise": pairwise,
        "optimal_candidate_envelope": merged_envelope,
        "boundary_best_candidates": boundary_winners,
        "tolerances": {"absolute": abs_tol, "relative": rel_tol},
        "limitations": [
            "Finite fixed candidate and opponent model sets only.",
            "The two-model linear mixture assumes the model is sampled once before the hand.",
            "Not a VPIP, PFR, fold-to-bet, call-frequency, or population estimate.",
            "No statistical uncertainty bounds were supplied by the source certificates.",
        ],
    }


def load_robustness_artifact(path: Path, model_a: str, model_b: str) -> tuple[dict[str, dict[str, float]], str]:
    if not model_a or not model_b or model_a == model_b:
        raise ValueError("two distinct non-empty model identifiers are required")
    raw = path.read_bytes()
    document = json.loads(raw)
    if document.get("schema") != "pe-finite-opponent-robustness/v1":
        raise ValueError("unsupported or stale opponent robustness artifact schema")
    ev_matrix = document.get("candidate_ev_by_model_chips")
    if not isinstance(ev_matrix, dict) or not ev_matrix:
        raise ValueError("source artifact has no candidate EV matrix")
    candidates: dict[str, dict[str, float]] = {}
    for name, values in ev_matrix.items():
        if not isinstance(values, dict) or model_a not in values or model_b not in values:
            raise ValueError(f"candidate {name!r} is missing one of the requested model endpoints")
        candidates[name] = {model_a: _finite(values[model_a], f"{name}/{model_a}"),
                            model_b: _finite(values[model_b], f"{name}/{model_b}")}
    if not candidates:
        raise ValueError("source artifact has no candidate with both requested models")
    return candidates, hashlib.sha256(raw).hexdigest()


def _write_svg(path: Path, matrix: Mapping[str, Mapping[str, float]], model_a: str,
               model_b: str, domain: tuple[float, float]) -> None:
    width, height, margin = 900, 520, 70
    values = [float(v) for row in matrix.values() for v in (row[model_a], row[model_b])]
    low, high = min(values), max(values)
    pad = max((high - low) * 0.1, 1.0)
    low, high = low - pad, high + pad
    colors = ["#1664a0", "#c04b27", "#33834b", "#8a58a2", "#ad8119"]
    def x(p: float) -> float:
        return margin + (p - domain[0]) / (domain[1] - domain[0] or 1.0) * (width - 2 * margin)
    def y(v: float) -> float:
        return height - margin - (v - low) / (high - low) * (height - 2 * margin)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<path d="M {margin} {margin} V {height-margin} H {width-margin}" fill="none" stroke="#333"/>',
             '<text x="450" y="30" text-anchor="middle" font-family="sans-serif" font-size="18">Fixed-policy EV across opponent model weight</text>',
             f'<text x="450" y="{height-18}" text-anchor="middle" font-family="sans-serif" font-size="13">Weight of {html.escape(str(model_b), quote=True)}</text>',
             '<text x="18" y="260" transform="rotate(-90 18 260)" text-anchor="middle" font-family="sans-serif" font-size="13">Expected value (chips)</text>']
    for tick in range(6):
        p = domain[0] + (domain[1] - domain[0]) * tick / 5
        parts.append(f'<path d="M {x(p):.2f} {height-margin} v 5" stroke="#333"/><text x="{x(p):.2f}" y="{height-margin+22}" text-anchor="middle" font-family="sans-serif" font-size="11">{p:.2f}</text>')
    for index, (candidate, row) in enumerate(sorted(matrix.items())):
        color = colors[index % len(colors)]
        p1, p2 = domain
        parts.append(f'<path d="M {x(p1):.2f} {y((1-p1)*row[model_a]+p1*row[model_b]):.2f} L {x(p2):.2f} {y((1-p2)*row[model_a]+p2*row[model_b]):.2f}" fill="none" stroke="{color}" stroke-width="3"/>')
        parts.append(f'<text x="{width-220}" y="{70+index*22}" font-family="sans-serif" font-size="12" fill="{color}">— {html.escape(str(candidate), quote=True)}</text>')
    parts.append('</svg>')
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def write_report(result: dict[str, Any], matrix: Mapping[str, Mapping[str, float]],
                 output_dir: Path, source_path: Path, source_sha256: str) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[2]
    resolved = source_path.resolve()
    try:
        display_path = resolved.relative_to(root).as_posix()
        path_scope = "repository_relative"
    except ValueError:
        display_path = resolved.name
        path_scope = "external_filename_only"
    result["source_artifact"] = {"path": display_path, "path_scope": path_scope, "sha256": source_sha256}
    (output_dir / "economic-break-even-v1.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with (output_dir / "economic-break-even-v1.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["p_model_b", "candidate", "ev_chips"])
        for sample in result["sampled_curve"]:
            for candidate, value in sample["candidate_ev_chips"].items():
                writer.writerow([sample["p_model_b"], candidate, value])
    with (output_dir / "economic-break-even-pairwise-v1.csv").open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(["p_model_b", "candidate_a", "candidate_b", "difference_chips"])
        for row in result["sampled_pairwise_differences"]:
            writer.writerow([row["p_model_b"], row["candidate_a"], row["candidate_b"],
                             row["difference_chips"]])
    context = result.get("source_context", {})
    def markdown_cell(value: Any) -> str:
        return html.escape(str(value), quote=False).replace("|", "&#124;").replace("\r", " ").replace("\n", " ")
    lines = ["# Two-model fixed-policy break-even analysis", "",
             f"Source: `{display_path}` (SHA-256 `{source_sha256}`).", "",
             f"Fixture: `{context.get('profile_id', 'unspecified')}`, board `{''.join(context.get('board', []))}`, hero seat `{context.get('hero_seat', 'unspecified')}`.",
             f"Tree: `{context.get('tree_hash', 'unspecified')}`; compatible private-hand pairs: `{context.get('compatible_private_hand_pairs', 'unspecified')}`; joint weighted mass: `{context.get('joint_weighted_mass', 'unspecified')}`.", "",
             "Model type is sampled once before the hand and remains fixed. This is not a population frequency estimate.", "",
             "## Candidate endpoint values", "",
             f"| Candidate | {markdown_cell(result['model_a'])} (chips) | {markdown_cell(result['model_b'])} (chips) | Worst endpoint (chips) | Maximum regret (chips) |",
             "|---|---:|---:|---:|---:|"]
    for candidate, row in result["candidate_summary"].items():
        lines.append(f"| {markdown_cell(candidate)} | {row['ev_model_a_chips']:.12f} | {row['ev_model_b_chips']:.12f} | {row['worst_case_ev_chips']:.12f} | {row['maximum_regret_chips']:.12f} |")
    lines += ["", "## Sampled EV curve", "", "| Model B weight p | Candidate | EV (chips) |", "|---:|---|---:|"]
    for sample in result["sampled_curve"]:
        for candidate, value in sample["candidate_ev_chips"].items():
            lines.append(f"| {sample['p_model_b']:.12%} | {markdown_cell(candidate)} | {value:.12f} |")
    lines += ["", "## Sampled pairwise differences", "", "| Model B weight p | Candidate A − Candidate B | Δ (chips) |", "|---:|---|---:|"]
    for row in result["sampled_pairwise_differences"]:
        lines.append(f"| {row['p_model_b']:.12%} | {markdown_cell(row['candidate_a'])} − {markdown_cell(row['candidate_b'])} | {row['difference_chips']:.12f} |")
    lines += ["", "## Pairwise results", "", "| Candidate A | Candidate B | Status | Model B weight at crossing | Δ at model A | Δ at model B |", "|---|---|---|---:|---:|---:|"]
    for pair in result["pairwise"]:
        crossing = pair["crossing_probability_model_b"]
        crossing_text = "—" if crossing is None else f"{crossing:.12%}"
        lines.append(f"| {markdown_cell(pair['candidate_a'])} | {markdown_cell(pair['candidate_b'])} | {markdown_cell(pair['status'])} | {crossing_text} | {pair['difference_at_model_a_chips']:.12f} | {pair['difference_at_model_b_chips']:.12f} |")
    lines += ["", "## Optimal candidate regions", ""]
    for region in result["optimal_candidate_envelope"]:
        if region.get("status") == "NUMERICALLY_UNRESOLVED":
            lines.append("- Envelope unresolved at floating-point precision.")
        else:
            lines.append(f"- p ∈ [{region['p_interval'][0]:.12g}, {region['p_interval'][1]:.12g}]: {', '.join(markdown_cell(name) for name in region['best_candidates'])}")
    lines += [
        "",
        "See `economic-break-even-v1.svg` for the EV plot.",
        "",
        "Reproduce this report from the repository root. For external inputs, place the named file there first:",
        "",
        "```sh",
        "python3 research/strategy_generalization/economic_break_even.py \\",
        f"  --input-json {shlex.quote(display_path)} \\",
        f"  --model-a {shlex.quote(result['model_a'])} \\",
        f"  --model-b {shlex.quote(result['model_b'])} \\",
        f"  --p-min {result['domain'][0]!r} --p-max {result['domain'][1]!r} \\",
        "  --output-dir economic-break-even-reproduction",
        "```",
        "",
    ]
    (output_dir / "economic-break-even-v1.md").write_text("\n".join(lines), encoding="utf-8")
    _write_svg(output_dir / "economic-break-even-v1.svg", matrix, result["model_a"],
               result["model_b"], tuple(result["domain"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-json", type=Path, required=True)
    parser.add_argument("--model-a", required=True)
    parser.add_argument("--model-b", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--p-min", type=float, default=0.0)
    parser.add_argument("--p-max", type=float, default=1.0)
    args = parser.parse_args(argv)
    matrix, digest = load_robustness_artifact(args.input_json, args.model_a, args.model_b)
    result = analyze_two_model_envelope(matrix, args.model_a, args.model_b,
                                        domain=(args.p_min, args.p_max))
    source_document = json.loads(args.input_json.read_text(encoding="utf-8"))
    context = dict(source_document.get("target_context", {}))
    context["hero_seat"] = source_document.get("hero_seat")
    result["source_context"] = context
    write_report(result, matrix, args.output_dir, args.input_json, digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
