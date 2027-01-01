"""Pre-registered context split and leakage audit for bounded PLO4 transfer.

This module deliberately separates split design from candidate fitting. Existing
cross-context transfers are reported as diagnostics unless their target context
is assigned to the held-out partition and the candidate plus exact BR certificate
were persisted before the split was frozen.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import re
from datetime import datetime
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


def _board_identity(board: str) -> str:
    """Canonicalize physical cards under all suit permutations."""
    if not isinstance(board, str) or not re.fullmatch(r"(?:[2-9TJQKA][cdhs]){3,5}", board):
        raise ValueError("board_key must contain three to five physical cards")
    cards = [board[index:index + 2] for index in range(0, len(board), 2)]
    if len(set(cards)) != len(cards):
        raise ValueError("board_key contains duplicate physical cards")
    return min(
        "".join(sorted(card[0] + suits[card[1]] for card in cards))
        for permutation in itertools.permutations("cdhs")
        for suits in [dict(zip("cdhs", permutation))]
    )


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
                "fitted_strategy_hash": (item.get("fitted_profile") or {}).get("strategy_hash"),
                "split": SPLIT[item["profile_id"]],
                "checkpoint_identity": None,
                "checkpoint_identity_status": "not_persisted",
                "source_artifact": path.name,
            })
    return profiles


def validate_no_leakage(contexts: list[dict[str, Any]]) -> None:
    """Reject exact board/tree/range/strategy reuse across split partitions."""
    # Source and fitted policies share one identity namespace.
    keys = {"board_key": "board_key", "tree_hash": "tree_hash",
            "strategy_hash": "strategy_hash", "fitted_strategy_hash": "strategy_hash"}
    seen: dict[tuple[str, str], str] = {}
    for row in contexts:
        for key, namespace in keys.items():
            value = _board_identity(row.get(key)) if key == "board_key" else row.get(key)
            if not value:
                continue
            compound = (namespace, value)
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
        "schema", "protocol_id", "frozen_at_utc", "candidate_fit_started_at_utc", "freeze_commit",
        "split_seed", "candidate_generation", "features", "budgets",
        "acceptance", "contexts", "checkpoint_lineage",
    }
    missing = required - set(protocol)
    if missing:
        raise ValueError(f"prospective protocol missing fields: {sorted(missing)}")
    if protocol["schema"] != "pe-plo4-prospective-heldout/v1":
        raise ValueError("unsupported prospective held-out protocol schema")
    for key in ("protocol_id", "freeze_commit", "split_seed"):
        if not isinstance(protocol[key], str) or not protocol[key].strip():
            raise ValueError(f"{key} must be a non-empty immutable identifier")
    for key in ("candidate_generation", "features", "budgets", "acceptance"):
        if not isinstance(protocol[key], dict) or not protocol[key]:
            raise ValueError(f"{key} must be a non-empty frozen declaration")
    for key in ("candidate_generation", "features"):
        if any(not isinstance(value, str) or not value.strip()
               for value in protocol[key].values()):
            raise ValueError(f"{key} values must be non-empty declarations")
    for key, value in protocol["budgets"].items():
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value <= 0):
            raise ValueError(f"budgets.{key} must be a positive finite number")
    for key, value in protocol["acceptance"].items():
        if value is None or value == "" or value == {} or value == []:
            raise ValueError(f"acceptance.{key} must be a usable criterion")
    def timestamp(key: str) -> datetime:
        value = protocol[key]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a non-empty UTC timestamp")
        try:
            normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise ValueError(f"{key} must be an ISO-8601 timestamp") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError(f"{key} must include a timezone")
        return parsed
    frozen_at = timestamp("frozen_at_utc")
    fit_started_at = timestamp("candidate_fit_started_at_utc")
    # The timestamps decide; the optional claim can only agree with them.
    if not frozen_at < fit_started_at:
        raise ValueError("split must be frozen before candidate fitting")
    if protocol.get("split_frozen_before_candidate_fit", True) is not True:
        raise ValueError("split must be frozen before candidate fitting")
    if not isinstance(protocol["contexts"], list) or not protocol["contexts"]:
        raise ValueError("at least one prospectively assigned context is required")
    splits = {"training", "development", "validation", "held_out", "out_of_distribution"}
    seen: dict[tuple[str, str], str] = {}
    context_splits: dict[str, str] = {}
    for context in protocol["contexts"]:
        if not isinstance(context, dict):
            raise TypeError("context entries must be objects")
        for field in (
            "context_id", "split", "board_key", "tree_hash", "range_hashes",
            "family_key", "checkpoint_ids", "candidate_policy_hashes",
        ):
            if field not in context:
                raise ValueError(f"context missing {field}")
        context_id = context["context_id"]
        if not isinstance(context_id, str) or not context_id.strip():
            raise ValueError("context_id must be a non-empty string")
        if context["split"] not in splits:
            raise ValueError(f"invalid split for {context_id}")
        previous_split = context_splits.get(context_id)
        if previous_split is not None:
            if previous_split != context["split"]:
                raise ValueError(f"context {context_id} has conflicting split assignments")
            raise ValueError(f"duplicate context identity: {context_id}")
        context_splits[context_id] = context["split"]
        if not isinstance(context["range_hashes"], list) or not context["range_hashes"]:
            raise ValueError(f"context {context_id} range_hashes must be a non-empty list")
        checkpoint_ids = context.get("checkpoint_ids")
        if not isinstance(checkpoint_ids, list) or not checkpoint_ids or any(
            not isinstance(item, str) or not item for item in checkpoint_ids
        ):
            raise ValueError(f"context {context_id} needs explicit checkpoint_ids")
        if not context["tree_hash"] or not context["range_hashes"]:
            raise ValueError("tree and ordered range identities are required")
        keys = [("board", _board_identity(context["board_key"])), ("tree", context["tree_hash"]),
                ("family", context["family_key"])]
        keys.extend(("range", value) for value in context["range_hashes"])
        candidate_hashes = context["candidate_policy_hashes"]
        if not isinstance(candidate_hashes, list) or any(
            not isinstance(value, str) or not value for value in candidate_hashes
        ):
            raise ValueError(f"context {context_id} candidate_policy_hashes must be a list of hashes")
        keys.extend(("policy", value) for value in candidate_hashes)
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
    hash_splits: dict[str, str] = {}
    for item in lineage:
        if not isinstance(item, dict):
            raise TypeError("checkpoint lineage entries must be objects")
        for field in ("checkpoint_id", "sha256", "parent_checkpoint_ids", "split"):
            if field not in item:
                raise ValueError(f"checkpoint entry missing {field}")
        if item["split"] not in splits:
            raise ValueError("checkpoint has invalid split")
        checkpoint_id = item["checkpoint_id"]
        if not isinstance(checkpoint_id, str) or not checkpoint_id:
            raise ValueError("checkpoint ID must be a non-empty string")
        if not isinstance(item["sha256"], str) or not re.fullmatch(r"[0-9a-fA-F]{64}", item["sha256"]):
            raise ValueError("checkpoint SHA-256 must contain 64 hex characters")
        if not isinstance(item["parent_checkpoint_ids"], list) or any(
            not isinstance(parent_id, str) or not parent_id
            for parent_id in item["parent_checkpoint_ids"]
        ):
            raise ValueError("parent_checkpoint_ids must be a list of checkpoint IDs")
        if checkpoint_id in by_id:
            raise ValueError("duplicate checkpoint identity")
        digest = item["sha256"].lower()
        prior_split = hash_splits.get(digest)
        if prior_split is not None and prior_split != item["split"]:
            raise ValueError("checkpoint SHA-256 crosses frozen split partitions")
        hash_splits[digest] = item["split"]
        by_id[checkpoint_id] = item
    for context in protocol["contexts"]:
        for checkpoint_id in context["checkpoint_ids"]:
            checkpoint = by_id.get(checkpoint_id)
            if checkpoint is None:
                raise ValueError(f"unknown context checkpoint {checkpoint_id}")
            if checkpoint["split"] != context["split"]:
                raise ValueError("context checkpoint assignment crosses frozen split partitions")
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
            "leakage_keys": ["canonical board", "exact tree hash", "ordered range hashes", "source and fitted strategy hashes"],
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
