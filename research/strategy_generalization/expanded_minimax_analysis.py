"""Recompute historical and hybrid candidate-set minimax envelopes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

from minimax_json import decode_json_object
from mixed_minimax_regret import (
    _artifact_reference,
    _finite,
    _write_svg,
    solve_mixed_minimax_regret,
)

HISTORICAL = ("target_solver", "target_category_argmax", "certified_transfer")


def _validate_registry_models(report: dict, models: list[str]) -> None:
    """Validate the versioned identities emitted by the registry producer."""
    fields = {"registry_revision", "registry_source_matrix_sha256", "opponent_registry_records"}
    schema = report["schema"]
    generations = {"pe-hybrid-policy-ev-matrix/v3": "hybrid-policy-discovery-v3",
                   "pe-hybrid-policy-ev-matrix/v4": "hybrid-policy-discovery-v4"}
    if schema in generations:
        canonical = generations[schema]
        generation = report.get("artifact_generation")
        if generation not in (canonical, canonical + "-registry-v2"):
            raise ValueError("matrix generation conflicts with schema")
        registry = generation == canonical + "-registry-v2"
    else:
        if "artifact_generation" in report:
            raise ValueError("unexpected matrix generation")
        registry = schema == "pe-hybrid-policy-ev-matrix/v2"
    if not registry:
        if fields & report.keys() or any("@" in model for model in models):
            raise ValueError("unexpected matrix registry metadata or versioned identity")
        return
    records, hashes = report.get("opponent_registry_records"), report.get("model_policy_hashes")
    if (report.get("registry_revision") != "v2" or not isinstance(records, dict)
            or not isinstance(hashes, dict) or set(records) != set(models) or set(hashes) != set(models)):
        raise ValueError("matrix registry identities differ")
    source_digest = report.get("registry_source_matrix_sha256")
    if not isinstance(source_digest, str) or re.fullmatch(r"[0-9a-f]{64}", source_digest) is None:
        raise ValueError("invalid matrix registry source digest")
    references = set()
    for model, record in records.items():
        if not isinstance(record, dict) or not record:
            raise ValueError("matrix registry model identity differs")
        identity, revision = record.get("model_id"), record.get("revision")
        if (not isinstance(identity, str) or re.fullmatch(r"[A-Za-z0-9_-]+", identity) is None
                or not isinstance(revision, str) or revision not in {"v1", "v2"}
                or record.get("registry_ref") != {"model_id": identity, "revision": revision}):
            raise ValueError("matrix registry record revision differs")
        reference = (identity, revision)
        if reference in references:
            raise ValueError("duplicate matrix registry reference")
        references.add(reference)
        digest = hashes[model]
        if record.get("full_policy_artifact_hash") != digest:
            raise ValueError("matrix registry policy binding differs")
        for value in (digest, record.get("behavioral_policy_hash"), record.get("record_hash")):
            if not isinstance(value, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", value) is None:
                raise ValueError("invalid matrix registry policy or record hash")
        if type(record.get("seat")) is not int or record["seat"] not in (0, 1):
            raise ValueError("invalid matrix registry seat")
    for model, record in records.items():
        identity, revision = record["model_id"], record["revision"]
        expected_key = identity if revision == "v1" else f"{identity}@{revision}"
        if model != expected_key:
            raise ValueError("matrix registry model key differs")


def _validate_native_bindings(path: Path, report: dict, matrix: dict, ledger: dict) -> None:
    """Check the v3/v4 source identity and each published native certificate.

    Older generations predate the current canonical source digest. Their bytes
    remain historical and are bound by the full matrix hash in the output.
    """
    if report["schema"] not in {"pe-hybrid-policy-ev-matrix/v3", "pe-hybrid-policy-ev-matrix/v4"}:
        return
    derived = {"native_certificates", "delta_vs_argmax_chips", "absolute_delta_vs_argmax_chips",
               "delta_semantics", "weak_dominance", "finite_model_ev_equivalence_classes",
               "report_correction"}
    source = {key: value for key, value in report.items() if key not in derived}
    canonical = json.dumps(source, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                           allow_nan=False).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != ledger.get("source_matrix_sha256"):
        raise ValueError(f"native certificate source matrix digest differs: {path}")
    combined = report.get("combined_policy_hashes", {})
    expected_candidates = {"none", "A", "B", "C", "AB", "AC", "BC", "ABC"}
    if (set(report["candidate_policy_hashes"]) != expected_candidates
            or not all(isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9_@-]+", model)
                       for model in report["model_set"])):
        raise ValueError(f"native certificate candidate or model identity differs: {path}")
    deltas = []
    for record in ledger["certificates"]:
        candidate, model = record["candidate"], record["model"]
        expected = matrix[candidate][model]
        if (record.get("policy_sha256") != combined.get(candidate, {}).get(model)
                or not record.get("policy_sha256")
                or record.get("python_ev_chips") != expected):
            raise ValueError(f"native certificate policy or EV binding differs: {candidate}/{model}")
        native = record.get("native_ev_chips")
        delta = record.get("abs_delta_chips")
        if (not isinstance(native, (int, float)) or not math.isfinite(native)
                or not isinstance(delta, (int, float)) or not math.isfinite(delta)
                or delta != abs(native - expected) or delta > 1e-9):
            raise ValueError(f"native certificate EV delta differs: {candidate}/{model}")
        expected_path = f"native-certificates/hybrid-{candidate}__vs__{model}.json"
        if record.get("certificate_path") != expected_path:
            raise ValueError(f"native certificate path differs: {candidate}/{model}")
        certificate_path = path.parent / expected_path
        if not certificate_path.is_file():
            raise ValueError(f"native certificate is missing: {candidate}/{model}")
        raw = certificate_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != record.get("certificate_sha256"):
            raise ValueError(f"native certificate digest differs: {candidate}/{model}")
        certificate = decode_json_object(raw)
        scope = certificate.get("exactness_scope", {})
        chips = certificate.get("policy_value", {}).get("chips", [])
        if (certificate.get("strategy_hash") != record["policy_sha256"]
                or certificate.get("verdict") != "certified"
                or certificate.get("converged") is not True
                or certificate.get("schema") != "pe-plo4-tree-certification/v1"
                or certificate.get("mode") != "exact" or certificate.get("guarantee") != "nash"
                or scope.get("br_mode") != "exact_best_response"
                or scope.get("all_legal_deviations") is not True
                or len(chips) != 2 or chips[1] != native):
            raise ValueError(f"native certificate contents differ: {candidate}/{model}")
        deltas.append(delta)
    if not deltas or max(deltas) != ledger.get("max_abs_python_vs_native_root_delta_chips"):
        raise ValueError(f"native certificate maximum delta differs: {path}")


def load_matrix(path: Path) -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    raw = path.read_bytes()
    report = decode_json_object(raw)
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
    _validate_registry_models(report, models)
    semantic_payload = {
        "candidate_ev_by_model_chips": {
            candidate: {model: _finite(matrix[candidate][model], f"{candidate}/{model}")
                        for model in sorted(models)}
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
    _validate_native_bindings(path, report, matrix, ledger)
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
