"""Summarize supported complete-transfer pairs across existing PLO4 contexts.

This offline adapter consumes native-certified, canonical complete-transfer
evidence. It does not create held-out splits or refit policies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

SCHEMA = "pe-plo4-multi-context-transfer/v1"


class MultiContextError(ValueError):
    pass


def _digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
        raise MultiContextError(f"{label} must be a SHA-256 identity")
    return value


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MultiContextError(f"{label} must be finite numeric")
    try:
        number = float(value)
    except OverflowError:
        raise MultiContextError(f"{label} must be finite numeric") from None
    if not math.isfinite(number):
        raise MultiContextError(f"{label} must be finite numeric")
    return number


def _nonnegative_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise MultiContextError(f"{label} must be a nonnegative integer")
    return value


def _range_hashes(profile: dict[str, Any], label: str) -> list[str]:
    ranges = profile.get("ranges")
    if not isinstance(ranges, list) or len(ranges) != 2:
        raise MultiContextError(f"{label} must declare two ordered ranges")
    hashes = [entry.get("hash") if isinstance(entry, dict) else None for entry in ranges]
    return [_digest(value, f"{label} range hash") for value in hashes]


def _validate_certificate(
    certificate: Any,
    *,
    profile: dict[str, Any],
    label: str,
) -> dict[str, Any]:
    if not isinstance(certificate, dict) or certificate.get("verdict") != "certified":
        raise MultiContextError(f"{label} is not certified")
    tree_hash = _digest(profile.get("tree_hash"), f"{label} tree hash")
    strategy_hash = _digest(profile.get("strategy_hash"), f"{label} strategy hash")
    if certificate.get("tree_hash") != tree_hash:
        raise MultiContextError(f"{label} tree provenance differs")
    if certificate.get("strategy_hash") != strategy_hash:
        raise MultiContextError(f"{label} policy provenance differs")
    if certificate.get("range_hashes") != _range_hashes(profile, f"{label} profile"):
        raise MultiContextError(f"{label} ordered range provenance differs")
    if certificate.get("converged") is not True:
        raise MultiContextError(f"{label} did not converge")
    scope = certificate.get("exactness_scope")
    if not isinstance(scope, dict) or scope.get("all_legal_deviations") is not True:
        raise MultiContextError(f"{label} lacks exact all-legal-deviation scope")
    if certificate.get("mode") != "exact":
        raise MultiContextError(f"{label} is not an exact certificate")
    nashconv = _finite(certificate.get("nashconv_chips"), f"{label} NashConv")
    exploitability = _finite(certificate.get("exploitability_chips"), f"{label} exploitability")
    gaps = certificate.get("br_gap_chips")
    if not isinstance(gaps, list) or len(gaps) != 2:
        raise MultiContextError(f"{label} must contain two BR gaps")
    br_gaps = [_finite(value, f"{label} BR gap") for value in gaps]
    if nashconv < 0.0 or exploitability < 0.0 or any(value < 0.0 for value in br_gaps):
        raise MultiContextError(f"{label} has negative BR/NashConv/exploitability values")
    if not math.isclose(sum(br_gaps), nashconv, rel_tol=1e-9, abs_tol=1e-8):
        raise MultiContextError(f"{label} NashConv disagrees with BR gaps")
    if not math.isclose(exploitability, nashconv / 2.0, rel_tol=1e-9, abs_tol=1e-8):
        raise MultiContextError(f"{label} exploitability disagrees with NashConv")
    return certificate


def summarize_transfer_report(report: dict[str, Any], source_sha256: str) -> dict[str, Any]:
    if not isinstance(report, dict):
        raise MultiContextError("transfer report must be an object")
    if report.get("schema") != "pe-strategy-generalization-complete-policy-transfer/v1":
        raise MultiContextError("unsupported complete-transfer report schema")
    experiments = report.get("experiments")
    if not isinstance(experiments, list) or not experiments:
        raise MultiContextError("transfer report has no experiments")
    pairs: list[dict[str, Any]] = []
    for experiment in experiments:
        if not isinstance(experiment, dict):
            raise MultiContextError("experiment entries must be objects")
        experiment_id = experiment.get("experiment_id")
        if not isinstance(experiment_id, str) or not experiment_id.strip():
            raise MultiContextError("experiment_id must be a non-empty string")
        source = experiment.get("source_profile")
        target = experiment.get("target_profile")
        transferred = experiment.get("transferred_profile")
        if not isinstance(source, dict) or not isinstance(target, dict):
            raise MultiContextError(f"{experiment_id} source and target profiles must be objects")
        if transferred is not None and not isinstance(transferred, dict):
            raise MultiContextError(f"{experiment_id} transferred profile must be an object")
        transferred = transferred or {}
        nodes = experiment.get("nodes", [])
        if not isinstance(nodes, list) or not all(isinstance(node, dict) for node in nodes):
            raise MultiContextError(f"{experiment_id} nodes must be a list of objects")
        status = experiment.get("status")
        if status not in {"supported", "unsupported"}:
            raise MultiContextError("pair status must be supported or unsupported")
        total = _nonnegative_int(experiment.get("total_combo_columns", 0), "total combo columns")
        changed = _nonnegative_int(experiment.get("changed_combo_columns", 0), "changed combo columns")
        uncovered_rows = _nonnegative_int(experiment.get("uncovered_rows", 0), "uncovered rows")
        if changed > total or uncovered_rows > total:
            raise MultiContextError("invalid changed/total combo coverage")
        uncovered_categories = experiment.get("uncovered_categories", [])
        if (not isinstance(uncovered_categories, list) or
                any(isinstance(value, bool) or not isinstance(value, int) or value < 0
                    for value in uncovered_categories)):
            raise MultiContextError("uncovered categories must be nonnegative integers")
        source_ranges = _range_hashes(source, "source profile")
        target_ranges = _range_hashes(target, "target profile")
        _digest(source.get("tree_hash"), "source tree hash")
        _digest(source.get("strategy_hash"), "source strategy hash")
        target_certificate = _validate_certificate(
            target.get("certificate"), profile=target, label="target certificate"
        )
        target_nashconv = _finite(
            target_certificate.get("nashconv_chips"), "target NashConv"
        )
        pair = {
            "experiment_id": experiment_id,
            "status": status,
            "unsupported_reason": experiment.get("unsupported_reason"),
            "source": {
                "profile_id": source.get("profile_id"),
                "board": source.get("board"),
                "tree_hash": source.get("tree_hash"),
                "tree_family": source.get("tree_family"),
                "strategy_hash": source.get("strategy_hash"),
                "nashconv_chips": _finite(
                    source.get("certificate_nashconv_chips"), "source NashConv"
                ),
                "range_hashes": source_ranges,
            },
            "target": {
                "profile_id": target.get("profile_id"),
                "board": target.get("board"),
                "tree_hash": target.get("tree_hash"),
                "tree_family": target.get("tree_family"),
                "strategy_hash": target.get("strategy_hash"),
                "nashconv_chips": target_nashconv,
                "range_hashes": target_ranges,
            },
            "candidate_family": "weighted-made-category-argmax-v1",
            "mapping_ids": sorted({
                str(node.get("mapping_id")) for node in nodes
                if node.get("mapping_id") is not None
            }),
            "mapped_node_count": len(nodes),
            "candidate_policy_hash": transferred.get("strategy_hash"),
            "candidate_nashconv_chips": None,
            "target_certificate": target_certificate,
            "candidate_certificate": None,
            "nashconv_baselines": {
                "source_solver_chips": _finite(
                    source.get("certificate_nashconv_chips"), "source NashConv"
                ),
                "target_solver_chips": target_nashconv,
                "candidate_transfer_chips": None,
                "transfer_delta_basis": "candidate_transfer_minus_target_solver",
                "source_solver_is_context_only": True,
            },
            "economic_values": {
                "target_policy_value_chips": target.get("certificate", {}).get("policy_value_chips"),
                "candidate_policy_value_chips": None,
                "source_policy_value_chips": None,
                "source_policy_value_unavailable_reason": (
                    "source summary stores NashConv but not the complete root value vector"
                ),
            },
            "delta_nashconv_transferred_minus_target_solver_chips": None,
            "coverage": {
                "changed_combo_columns": changed,
                "total_combo_columns": total,
                "uncovered_rows": uncovered_rows,
                "uncovered_categories": uncovered_categories,
            },
            "additional_families": {
                "target_mixed_fit": (
                    "available_for_target_context_only; not a matched source-pair arm"
                    if target.get("profile_id") == "plo4-solver-two-raise-1"
                    else "unsupported_for_this_pair: no persisted target-fit certificate"
                ),
                "target_category_argmax": (
                    "available_for_target_context_only; not a matched source-pair arm"
                    if target.get("profile_id") == "plo4-solver-two-raise-1"
                    else "unsupported_for_this_pair: no persisted target-fit certificate"
                ),
                "constant_action": "unsupported: no comparable persisted candidate",
                "dominance_or_ev_rule": "unsupported: no comparable persisted candidate",
                "integer_scorecard": "unsupported: no comparable persisted candidate",
            },
        }
        if status == "supported":
            # A complete policy covers every target combo, so it cannot report gaps.
            if total == 0 or uncovered_rows or uncovered_categories:
                raise MultiContextError("supported pair must cover every target combo")
            certificate = transferred.get("certificate")
            if transferred.get("strategy_hash") is None:
                raise MultiContextError("supported pair lacks a candidate policy hash")
            if target.get("board") is None or target.get("tree_family") is None:
                raise MultiContextError("supported pair lacks target game context")
            certificate = _validate_certificate(
                certificate, profile={
                    **target,
                    "strategy_hash": transferred.get("strategy_hash"),
                }, label="transfer certificate",
            )
            pair["candidate_nashconv_chips"] = _finite(
                certificate.get("nashconv_chips"), "candidate NashConv"
            )
            pair["nashconv_baselines"]["candidate_transfer_chips"] = pair[
                "candidate_nashconv_chips"
            ]
            pair["candidate_certificate"] = {
                "policy_value_chips": None,
                "best_response_value_chips": None,
                "best_response_gap_chips": certificate.get("br_gap_chips"),
                "nashconv_chips": pair["candidate_nashconv_chips"],
                "exploitability_chips": _finite(
                    certificate.get("exploitability_chips"), "candidate exploitability"
                ),
                "root_and_best_response_values_unavailable_reason": (
                    "canonical transfer certificate persists gaps and NashConv, not EV vectors"
                ),
            }
            delta = experiment.get("paired_delta_transferred_minus_source", {}).get(
                "nash_conv_chips"
            )
            expected_delta = pair["candidate_nashconv_chips"] - pair["target"]["nashconv_chips"]
            delta_value = _finite(delta, "paired NashConv delta")
            if not math.isclose(delta_value, expected_delta, rel_tol=0.0, abs_tol=1e-10):
                raise MultiContextError("paired delta does not match candidate minus target solver")
            pair["delta_nashconv_transferred_minus_target_solver_chips"] = _finite(
                expected_delta, "transferred minus target NashConv"
            )
        pairs.append(pair)
    if len({pair["experiment_id"] for pair in pairs}) != len(pairs):
        raise MultiContextError("transfer report repeats an experiment_id")
    if any(pair["source"]["nashconv_chips"] < 0.0 for pair in pairs):
        raise MultiContextError("source NashConv must be nonnegative")
    supported = [pair for pair in pairs if pair["status"] == "supported"]
    return {
        "schema": SCHEMA,
        "source_artifact": {
            "schema": report["schema"],
            "sha256": source_sha256,
            "path_label": "solver-complete-policy-transfer-canonical-v2.json",
        },
        "split_protocol": {
            "fit_validation_test": "not available in these persisted transfer experiments",
            "held_out_claim": False,
            "leakage_controls": "No split is inferred from rows or boards; source-target pairs are reported as finite cross-context transfers only.",
        },
        "uncertainty": "Finite descriptive counts only; no population estimate or confidence interval.",
        "summary": {
            "pair_count": len(pairs),
            "supported_count": len(supported),
            "unsupported_count": len(pairs) - len(supported),
            "source_context_count": len({p["source"]["profile_id"] for p in pairs}),
            "target_context_count": len({p["target"]["profile_id"] for p in pairs}),
            "mean_supported_delta_nashconv_transferred_minus_target_solver_chips": (
                sum(p["delta_nashconv_transferred_minus_target_solver_chips"] for p in supported)
                / len(supported) if supported else None
            ),
        },
        "pairs": pairs,
        "limitations": [
            "This summarizes existing certified source-to-target transfers; it does not refit candidates.",
            "Only the weighted made-category transfer has complete-policy evidence for these pairs.",
            "Target-fit and deterministic baseline arms are not matched across every pair.",
            "Results are finite declared-tree certificates, not held-out population generalization.",
        ],
    }


def run(input_path: Path) -> dict[str, Any]:
    raw = input_path.read_bytes()
    report = json.loads(raw)
    return summarize_transfer_report(report, hashlib.sha256(raw).hexdigest())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = run(args.input)
        payload = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    except (OSError, UnicodeError, json.JSONDecodeError, MultiContextError, TypeError) as error:
        print(f"multi-context-generalization: {error}", file=sys.stderr)
        return 2
    print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
