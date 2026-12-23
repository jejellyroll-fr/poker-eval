"""Recompute historical and hybrid candidate-set minimax envelopes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from mixed_minimax_regret import (
    _artifact_reference,
    _write_svg,
    solve_mixed_minimax_regret,
)

HISTORICAL = ("target_solver", "target_category_argmax", "certified_transfer")


def load_matrix(path: Path) -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    raw = path.read_bytes()
    report = json.loads(raw)
    if report.get("schema") not in {
        "pe-hybrid-policy-ev-matrix/v1",
        "pe-hybrid-policy-ev-matrix/v2",
        "pe-hybrid-policy-ev-matrix/v3",
        "pe-hybrid-policy-ev-matrix/v4",
    }:
        raise ValueError(f"unsupported hybrid matrix schema: {path}")
    matrix = report.get("candidate_ev_by_model_chips")
    models = report.get("model_set")
    if not isinstance(matrix, dict) or not matrix or not isinstance(models, list) or not models:
        raise ValueError(f"hybrid matrix candidates or models are missing: {path}")
    if len(set(models)) != len(models) or any(set(row) != set(models) for row in matrix.values()):
        raise ValueError(f"hybrid matrix dimensions differ from its declared models: {path}")
    semantic_payload = {
        "candidate_ev_by_model_chips": {
            candidate: {model: float(matrix[candidate][model]) for model in sorted(models)}
            for candidate in sorted(matrix)
        },
        "model_set": sorted(models),
    }
    semantic_hash = hashlib.sha256(json.dumps(
        semantic_payload, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()
    ledger = report.get("native_certificates", {})
    hybrid_hashes = dict(report.get("candidate_policy_hashes", {}))
    source_hashes = dict(report.get("source_policy_hashes", {}))
    hybrid_candidates = set(hybrid_hashes)
    source_candidates = set(source_hashes)
    matrix_candidates = set(matrix)
    if (not hybrid_candidates or hybrid_candidates & source_candidates
            or hybrid_candidates | source_candidates != matrix_candidates):
        raise ValueError(f"policy hashes do not cover matrix candidates exactly: {path}")
    certificates = ledger.get("certificates", [])
    expected = len(hybrid_candidates) * len(models)
    certified_pairs = {
        (record.get("candidate"), record.get("model"))
        for record in certificates
        if isinstance(record, dict) and record.get("verdict") == "certified"
    }
    expected_pairs = {(candidate, model) for candidate in hybrid_candidates for model in models}
    if (not ledger.get("all_certified")
            or ledger.get("native_certificate_count") != expected
            or len(certificates) != expected or certified_pairs != expected_pairs):
        raise ValueError(f"hybrid matrix native certification incomplete: {path}")
    candidate_hashes = {**hybrid_hashes, **source_hashes}
    return matrix, {
        **_artifact_reference(path), "sha256": hashlib.sha256(raw).hexdigest(),
        "semantic_sha256": semantic_hash,
        "schema": report["schema"], "native_count": expected,
        "native_certificate_scope": sorted(hybrid_candidates),
        "source_policy_rows": sorted(source_candidates),
        "max_native_python_delta_chips": ledger[
            "max_abs_python_vs_native_root_delta_chips"],
        "candidate_policy_hashes": candidate_hashes,
        "model_policy_hashes": report.get("model_policy_hashes", {}),
    }


def _expanded_regrets(matrix: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    models = sorted(next(iter(matrix.values())))
    maxima = {model: max(row[model] for row in matrix.values()) for model in models}
    return {candidate: {model: maxima[model] - row[model] for model in models}
            for candidate, row in matrix.items()}


def analyze(matrix_path: Path, output_dir: Path, revision: str) -> dict[str, Any]:
    matrix, provenance = load_matrix(matrix_path)
    if not set(HISTORICAL) <= set(matrix):
        raise ValueError("historical candidates missing from expanded matrix")
    historical_matrix = {candidate: matrix[candidate] for candidate in HISTORICAL}
    old = solve_mixed_minimax_regret(historical_matrix)
    expanded = solve_mixed_minimax_regret(matrix)
    expanded_regrets = _expanded_regrets(matrix)
    old_under_expanded = {
        model: sum(old["candidate_weights"][candidate] * expanded_regrets[candidate][model]
                   for candidate in HISTORICAL)
        for model in expanded["opponent_model_ids"]
    }
    old_expanded_worst = max(old_under_expanded.values())
    nominal = {candidate: sum(row.values()) / len(row) for candidate, row in matrix.items()}
    expanded["matrix_revision"] = revision
    expanded["matrix_artifact"] = provenance
    expanded["expanded_candidate_relative_regret"] = True
    expanded["historical_three_candidate_solution"] = old
    expanded["historical_mixture_under_expanded_reference"] = {
        "weights": old["candidate_weights"],
        "expected_regret_by_model_chips": old_under_expanded,
        "worst_case_regret_chips": old_expanded_worst,
        "uses_expanded_best_candidate_reference": True,
    }
    expanded["nominal_uniform_declared_id_ev_chips"] = nominal
    expanded["uniform_declared_id_expected_ev_of_mix_chips"] = {
        candidate: expanded["candidate_weights"][candidate] * nominal[candidate]
        for candidate in matrix
    }
    expanded["uniform_declared_id_expected_ev_chips"] = sum(
        expanded["candidate_weights"][candidate] * nominal[candidate]
        for candidate in matrix
    )
    expanded["limitations"].append(
        "Finite constructed opponent models are not real-world frequencies or profitability evidence."
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"mixed-minimax-{revision}"
    (output_dir / f"{stem}.json").write_text(
        json.dumps(expanded, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    with (output_dir / f"{stem}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["candidate", "mixture_weight", "pure_worst_case_regret_chips",
                         "nominal_uniform_id_ev_chips", "policy_hash"])
        for candidate in sorted(matrix):
            pure = max(expanded["regret_by_pure_candidate_and_model_chips"][candidate].values())
            writer.writerow([candidate, expanded["candidate_weights"][candidate], pure,
                             nominal[candidate],
                             provenance["candidate_policy_hashes"].get(candidate, "")])
    lines = [f"# Expanded mixed minimax ({revision})", "",
             f"Source matrix SHA-256: `{provenance['sha256']}`.",
             f"Native hybrid certificates: {provenance['native_count']}.",
             "Each randomized draw selects one complete policy before the hand.", "",
             f"Expanded worst-case regret: **{expanded['worst_case_expected_regret_chips']:.12f} chips**.",
             f"Best pure regret: {expanded['best_pure_candidate_regret_chips']:.12f} chips.",
             f"Uniform declared-ID expected EV: {expanded['uniform_declared_id_expected_ev_chips']:.12f} chips.",
             f"Old three-candidate mixture under expanded reference: {old_expanded_worst:.12f} chips.", "",
             "| Candidate | Weight | Pure max regret | Uniform-ID EV |", "|---|---:|---:|---:|"]
    for candidate in sorted(matrix):
        pure = max(expanded["regret_by_pure_candidate_and_model_chips"][candidate].values())
        lines.append(f"| {candidate} | {expanded['candidate_weights'][candidate]:.12f} | {pure:.12f} | {nominal[candidate]:.12f} |")
    lines.extend(["", "Regret reference is recomputed from the candidate family in this report.",
                  "Model IDs are a constructed finite set; no population-frequency claim is implied.", ""])
    (output_dir / f"{stem}.md").write_text("\n".join(lines), encoding="utf-8")
    _write_svg(expanded, output_dir / f"{stem}.svg")
    return expanded


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix-v4", type=Path, default=root / "research/strategy_generalization/results/hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json")
    parser.add_argument("--matrix-v4-registry", type=Path, default=root / "research/strategy_generalization/results/hybrid-policy-discovery-v4-registry-v2/hybrid-policy-ev-matrix-v4.json")
    parser.add_argument("--output-root", type=Path, default=root / "research/strategy_generalization/results")
    parser.add_argument("--generation", default="v4", help="new output generation; v1/v2 are preserved historical outputs")
    args = parser.parse_args()
    if args.generation in {"v1", "v2"}:
        parser.error("v1 and v2 are immutable historical output generations")
    generation_dir = args.output_root / f"expanded-minimax-{args.generation}"
    analyze(args.matrix_v4, generation_dir / "canonical", "v4")
    analyze(args.matrix_v4_registry, generation_dir / "registry-v2", "v4-registry-v2")


if __name__ == "__main__":
    main()
