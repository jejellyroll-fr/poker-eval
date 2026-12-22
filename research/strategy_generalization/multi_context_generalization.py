"""Summarize supported complete-transfer pairs across existing PLO4 contexts.

This offline adapter consumes native-certified, canonical complete-transfer
evidence. It does not create held-out splits or refit policies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

SCHEMA = "pe-plo4-multi-context-transfer/v1"


class MultiContextError(ValueError):
    pass


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise MultiContextError(f"{label} must be finite numeric")
    return float(value)


def summarize_transfer_report(report: dict[str, Any], source_sha256: str) -> dict[str, Any]:
    if report.get("schema") != "pe-strategy-generalization-complete-policy-transfer/v1":
        raise MultiContextError("unsupported complete-transfer report schema")
    experiments = report.get("experiments")
    if not isinstance(experiments, list) or not experiments:
        raise MultiContextError("transfer report has no experiments")
    pairs: list[dict[str, Any]] = []
    for experiment in experiments:
        source = experiment.get("source_profile", {})
        target = experiment.get("target_profile", {})
        transferred = experiment.get("transferred_profile") or {}
        status = experiment.get("status")
        if status not in {"supported", "unsupported"}:
            raise MultiContextError("pair status must be supported or unsupported")
        total = int(experiment.get("total_combo_columns", 0))
        changed = int(experiment.get("changed_combo_columns", 0))
        if total < 0 or changed < 0 or changed > total:
            raise MultiContextError("invalid changed/total combo coverage")
        pair = {
            "experiment_id": experiment["experiment_id"],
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
                "range_hashes": [entry.get("hash") for entry in source.get("ranges", [])],
            },
            "target": {
                "profile_id": target.get("profile_id"),
                "board": target.get("board"),
                "tree_hash": target.get("tree_hash"),
                "tree_family": target.get("tree_family"),
                "strategy_hash": target.get("strategy_hash"),
                "nashconv_chips": _finite(
                    target.get("certificate_nashconv_chips"), "target NashConv"
                ),
                "range_hashes": [entry.get("hash") for entry in target.get("ranges", [])],
            },
            "candidate_family": "weighted-made-category-argmax-v1",
            "mapping_ids": sorted({
                str(node.get("mapping_id")) for node in experiment.get("nodes", [])
                if node.get("mapping_id") is not None
            }),
            "mapped_node_count": len(experiment.get("nodes", [])),
            "candidate_policy_hash": transferred.get("strategy_hash"),
            "candidate_nashconv_chips": None,
            "target_certificate": target.get("certificate"),
            "candidate_certificate": None,
            "economic_values": {
                "target_policy_value_chips": target.get("certificate", {}).get("policy_value_chips"),
                "candidate_policy_value_chips": None,
                "source_policy_value_chips": None,
                "source_policy_value_unavailable_reason": (
                    "source summary stores NashConv but not the complete root value vector"
                ),
            },
            "delta_nashconv_transferred_minus_source_chips": None,
            "coverage": {
                "changed_combo_columns": changed,
                "total_combo_columns": total,
                "uncovered_rows": int(experiment.get("uncovered_rows", 0)),
                "uncovered_categories": experiment.get("uncovered_categories", []),
            },
            "additional_families": {
                "target_mixed_fit": "unsupported_for_this_pair: no persisted matched certificate",
                "target_category_argmax": "unsupported_for_this_pair: no persisted matched certificate",
                "constant_action": "unsupported: no comparable persisted candidate",
                "dominance_or_ev_rule": "unsupported: no comparable persisted candidate",
                "integer_scorecard": "unsupported: no comparable persisted candidate",
            },
        }
        if status == "supported":
            certificate = transferred.get("certificate")
            if not isinstance(certificate, dict) or certificate.get("verdict") != "certified":
                raise MultiContextError("supported pair lacks a certified transfer policy")
            if target.get("tree_hash") != certificate.get("tree_hash"):
                raise MultiContextError("transfer certificate target tree provenance differs")
            pair["candidate_nashconv_chips"] = _finite(
                certificate.get("nashconv_chips"), "candidate NashConv"
            )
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
            pair["delta_nashconv_transferred_minus_source_chips"] = _finite(
                delta, "paired NashConv delta"
            )
            pair["additional_families"]["target_mixed_fit"] = (
                "available_for_target_context_only; not a matched source-pair arm"
                if target.get("profile_id") == "plo4-solver-two-raise-1"
                else "unsupported_for_this_pair: no persisted target-fit certificate"
            )
            pair["additional_families"]["target_category_argmax"] = (
                "available_for_target_context_only; not a matched source-pair arm"
                if target.get("profile_id") == "plo4-solver-two-raise-1"
                else "unsupported_for_this_pair: no persisted target-fit certificate"
            )
        pairs.append(pair)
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
            "mean_supported_delta_nashconv_chips": (
                sum(p["delta_nashconv_transferred_minus_source_chips"] for p in supported)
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
