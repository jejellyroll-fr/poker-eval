"""Pre-registered context split and leakage audit for bounded PLO4 transfer.

This module deliberately separates split design from candidate fitting. Existing
cross-context transfers are reported as diagnostics unless their target context
is assigned to the held-out partition and the candidate plus exact BR certificate
were persisted before the split was frozen.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "research/strategy_generalization/results"
SPLIT = {
    "plo4-solver-mixed-sizes-0": "development",
    "plo4-solver-multi-size-0": "development",
    "plo4-solver-mixed-sizes-1": "validation",
    "plo4-solver-multi-size-1": "validation",
    "plo4-solver-mixed-sizes-2": "held_out",
    "plo4-solver-two-raise-1": "held_out",
    "plo4-solver-two-raise-0": "out_of_distribution",
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _contexts() -> list[dict[str, Any]]:
    profiles = []
    for version in ("v1", "v2", "v3"):
        path = RESULTS / f"solver-policy-certification-plo4-{version}.json"
        report = json.loads(path.read_text())
        for item in report.get("profiles", []):
            tree = item.get("tree", {})
            profiles.append({
                "profile_id": item["profile_id"],
                "board": item.get("board"),
                "board_key": "".join(sorted(
                    item.get("board", "")[offset:offset + 2]
                    for offset in range(0, len(item.get("board", "")), 2)
                )),
                "tree_hash": tree.get("hash"),
                "range_hashes": [r.get("hash") for r in item.get("ranges", [])],
                "tree_family": item.get("tree_family"),
                "strategy_hash": (item.get("source_profile") or {}).get("strategy_hash"),
                "split": SPLIT[item["profile_id"]],
                "checkpoint_identity": None,
                "checkpoint_identity_status": "not_persisted",
                "source_artifact": path.name,
            })
    return profiles


def validate_no_leakage(contexts: list[dict[str, Any]]) -> None:
    """Reject exact board/tree/range/strategy reuse across split partitions."""
    keys = ("board_key", "tree_hash", "strategy_hash")
    seen: dict[tuple[str, str], str] = {}
    for row in contexts:
        for key in keys:
            value = row.get(key)
            if not value:
                continue
            compound = (key, value)
            prior = seen.get(compound)
            if prior is not None and prior != row["split"]:
                raise ValueError(f"leakage: {key} {value} crosses {prior}/{row['split']}")
            seen[compound] = row["split"]
    range_owner: dict[str, str] = {}
    for row in contexts:
        for value in row.get("range_hashes", []):
            prior = range_owner.get(value)
            if prior is not None and prior != row["split"]:
                raise ValueError(f"leakage: range {value} crosses {prior}/{row['split']}")
            range_owner[value] = row["split"]


def validate_prospective_protocol(protocol: dict[str, Any]) -> None:
    """Validate a genuinely prospective frozen plan before any candidate fit.

    The historical v1 manifest cannot pass this validator: its split and
    candidate exploration predate the manifest and checkpoint hashes are
    absent. A future campaign must supply a new, immutable protocol document.
    """
    required = {
        "schema", "protocol_id", "frozen_at_utc", "freeze_commit",
        "split_seed", "candidate_generation", "features", "budgets",
        "acceptance", "contexts", "checkpoint_lineage",
    }
    missing = required - set(protocol)
    if missing:
        raise ValueError(f"prospective protocol missing fields: {sorted(missing)}")
    if protocol["schema"] != "pe-plo4-prospective-heldout/v1":
        raise ValueError("unsupported prospective held-out protocol schema")
    if protocol.get("split_frozen_before_candidate_fit") is not True:
        raise ValueError("split must be frozen before candidate fitting")
    for key in ("freeze_commit", "split_seed"):
        if not isinstance(protocol[key], str) or not protocol[key].strip():
            raise ValueError(f"{key} must be a non-empty immutable identifier")
    if not isinstance(protocol["contexts"], list) or not protocol["contexts"]:
        raise ValueError("at least one prospectively assigned context is required")
    splits = {"training", "development", "validation", "held_out", "out_of_distribution"}
    seen: dict[tuple[str, str], str] = {}
    for context in protocol["contexts"]:
        for field in ("context_id", "split", "board_key", "tree_hash", "range_hashes", "family_key"):
            if field not in context:
                raise ValueError(f"context missing {field}")
        if context["split"] not in splits:
            raise ValueError(f"invalid split for {context['context_id']}")
        if not context["tree_hash"] or not context["range_hashes"]:
            raise ValueError("tree and ordered range identities are required")
        keys = [("board", context["board_key"]), ("tree", context["tree_hash"]),
                ("family", context["family_key"])]
        keys.extend(("range", value) for value in context["range_hashes"])
        for key, value in keys:
            if not isinstance(value, str) or not value:
                raise ValueError(f"invalid {key} identity")
            prior = seen.get((key, value))
            if prior is not None and prior != context["split"]:
                raise ValueError(f"prospective leakage: {key} crosses {prior}/{context['split']}")
            seen[(key, value)] = context["split"]
    lineage = protocol["checkpoint_lineage"]
    if not isinstance(lineage, list) or not lineage:
        raise ValueError("checkpoint lineage must be explicitly persisted")
    by_id: dict[str, dict[str, Any]] = {}
    for item in lineage:
        for field in ("checkpoint_id", "sha256", "parent_checkpoint_ids", "split"):
            if field not in item:
                raise ValueError(f"checkpoint entry missing {field}")
        if item["split"] not in splits:
            raise ValueError("checkpoint has invalid split")
        if not isinstance(item["sha256"], str) or len(item["sha256"]) != 64:
            raise ValueError("checkpoint SHA-256 must contain 64 hex characters")
        try:
            int(item["sha256"], 16)
        except ValueError as exc:
            raise ValueError("checkpoint SHA-256 must be hexadecimal") from exc
        if item["checkpoint_id"] in by_id:
            raise ValueError("duplicate checkpoint identity")
        by_id[item["checkpoint_id"]] = item
    for item in lineage:
        for parent_id in item["parent_checkpoint_ids"]:
            parent = by_id.get(parent_id)
            if parent is None:
                raise ValueError(f"unknown checkpoint parent {parent_id}")
            if parent["split"] != item["split"]:
                raise ValueError("checkpoint ancestry crosses frozen split partitions")
    # Reject cycles and malformed ancestry instead of treating them as a DAG.
    visiting: set[str] = set()
    visited: set[str] = set()
    def visit(checkpoint_id: str) -> None:
        if checkpoint_id in visiting:
            raise ValueError("checkpoint lineage contains a cycle")
        if checkpoint_id in visited:
            return
        visiting.add(checkpoint_id)
        for parent_id in by_id[checkpoint_id]["parent_checkpoint_ids"]:
            visit(parent_id)
        visiting.remove(checkpoint_id)
        visited.add(checkpoint_id)
    for checkpoint_id in by_id:
        visit(checkpoint_id)


def build_manifest() -> dict[str, Any]:
    contexts = _contexts()
    validate_no_leakage(contexts)
    transfer_path = RESULTS / "solver-complete-policy-transfer-canonical-v2.json"
    transfer = json.loads(transfer_path.read_text())
    transfer_pairs = []
    for pair in transfer.get("experiments", []):
        target = pair.get("target_profile", {})
        target_id = target.get("profile_id")
        transfer_pairs.append({
            "experiment_id": pair.get("experiment_id"),
            "status": pair.get("status"),
            "target_profile_id": target_id,
            "target_split": SPLIT.get(target_id),
            "candidate_policy_hash": (pair.get("transferred_profile") or {}).get("strategy_hash"),
            "candidate_certificate_persisted": bool(
                (pair.get("transferred_profile") or {}).get("certificate")
            ),
            "held_out_score_status": "unsupported_reused_pair_not_preregistered_heldout",
        })
    return {
        "schema": "pe-plo4-heldout-split/v1",
        "split_frozen_before_candidate_fit": False,
        "split_status": "frozen_for_future_fits_only_after_prior_exploration",
        "split_protocol": {
            "development": "fit candidates and debug metrics",
            "validation": "select hyperparameters once; no final claims",
            "held_out": "one final evaluation after candidate and rules are frozen",
            "out_of_distribution": "stress only; never pooled into held-out average",
            "leakage_keys": ["canonical board", "exact tree hash", "ordered range hashes", "strategy hash"],
            "checkpoint_hashes": "not persisted in source artifacts; checkpoint leakage cannot be ruled out",
        },
        "contexts": contexts,
        "existing_transfer_pairs": transfer_pairs,
        "existing_evidence_limit": "This split is specified after prior candidate fitting and cannot retroactively create held-out evidence. Existing transfer pairs reuse target contexts and are descriptive cross-context diagnostics only.",
        "candidate_families": {
            "constant_action": "unsupported_no_persisted_candidate_and_certificate",
            "dominance_rule": "unsupported_no_persisted_candidate_and_certificate",
            "ev_rule": "unsupported_no_persisted_candidate_and_certificate",
            "integer_scorecard": "unsupported_no_persisted_candidate_and_certificate",
            "mixed_fit": "unsupported_for_held_out_contexts",
            "weighted_category_argmax": "in_sample_diagnostic_only_on_two_raise_1",
        },
        "opponent_models": {
            "status": "finite_model_set_only",
            "eighth_check_call_passive": "not present in prior persisted robustness artifact; pending separate counterexample certification",
            "ranking_reversal": "must be re-evaluated after eighth model is certified",
        },
        "sources": {
            "transfer_report_sha256": _sha(transfer_path),
            "profile_reports": {
                version: _sha(RESULTS / f"solver-policy-certification-plo4-{version}.json")
                for version in ("v1", "v2", "v3")
            },
        },
        "summary": {
            "profile_contexts": len(contexts),
            "held_out_contexts": sum(row["split"] == "held_out" for row in contexts),
            "verified_held_out_scores": 0,
            "checkpoint_leakage_check": "inconclusive_missing_checkpoint_identity",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=RESULTS / "heldout-generalization-manifest-v1.json")
    args = parser.parse_args()
    payload = build_manifest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
