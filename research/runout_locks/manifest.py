"""Compact, deterministic audit records for offline ordered-river selections.

Receipts describe writes to detached storage only. They are not evidence of
live CFR propagation. The full resolved rows remain available to the caller.
"""
from __future__ import annotations

import re
from collections import Counter

from research.strategic_constraints.analysis_contract import canonical_digest, stable_infoset_key

SCHEMA = "pe-ordered-river-audit/v1"


def audit_manifest(resolution: dict, receipt: dict | None = None, *, policy_digest: str | None = None) -> dict:
    """Validate a resolution and optionally bind a matching transaction receipt."""
    if resolution.get("schema") != "pe-ordered-river-selection/v1" or resolution.get("mode") != "dry_run":
        raise ValueError("unsupported selection schema or mode")
    if canonical_digest(resolution["rows"]) != resolution["resolved_digest"]:
        raise ValueError("resolved rows do not match their digest")
    # A slot may appear at several public decisions, but each occurrence must
    # be unique and must retain the same native identity and private cards.
    occurrences, slot_cards = set(), {}
    for row in resolution["rows"]:
        slot = (row["infoset"], row["combo"])
        occurrence = (row["turn"], row["river"], row["actor"],
                      canonical_digest(row["history"]), *slot)
        cards = tuple(sorted(row["cards"]))
        if (occurrence in occurrences or row["infoset_key"] != stable_infoset_key(slot[0]) or
                (slot in slot_cards and slot_cards[slot] != cards)):
            raise ValueError("inconsistent or duplicate resolved occurrence")
        occurrences.add(occurrence)
        slot_cards[slot] = cards
    counts = dict(resolution["counts"])
    pairs = {(row["infoset"], row["combo"]) for row in resolution["rows"]}
    if counts["infosets"] != len({name for name, _ in pairs}) or counts["combos"] != len(pairs) \
            or counts["proposed_locks"] != len(pairs):
        raise ValueError("resolution counts do not match rows")
    if counts["applied_locks"] != 0:
        raise ValueError("a dry-run resolution cannot report applied locks")
    applied = None
    if receipt is not None:
        if receipt.get("schema") != "pe-runout-lock-transaction/v1":
            raise ValueError("unsupported transaction schema")
        for field in ("request_digest", "resolved_digest"):
            if receipt.get(field) != resolution[field]:
                raise ValueError(f"transaction {field} does not match resolution")
        if ("projection_weights_digest" in receipt and
                receipt["projection_weights_digest"] != resolution["projection_weights_digest"]):
            raise ValueError("transaction projection_weights_digest does not match resolution")
        n = receipt.get("applied_combos")
        infosets = receipt.get("applied_infosets")
        if type(n) is not int or not 0 <= n <= counts["proposed_locks"]:
            raise ValueError("invalid applied combo count")
        if type(infosets) is not int or not 0 <= infosets <= counts["infosets"]:
            raise ValueError("invalid applied infoset count")
        if bool(n) != bool(infosets) or infosets > n:
            raise ValueError("inconsistent applied counts")
        capacity = {}
        for name, _ in pairs:
            capacity[name] = capacity.get(name, 0) + 1
        if n > sum(sorted(capacity.values(), reverse=True)[:infosets]):
            raise ValueError("applied counts exceed selected infoset capacity")
        if n and not resolution["detached_native_preview"]["eligible"]:
            raise ValueError("transaction cannot apply an ineligible native selection")
        digest, identity, revision = (receipt.get(k) for k in ("policy_digest", "policy_identity", "revision"))
        if (not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                or not isinstance(identity, str) or not identity
                or type(revision) is not int or revision < 0 or (n and revision == 0)
                or receipt.get("backend") != "pe-storage-f64-detached/v1"):
            raise ValueError("transaction identity is missing")
        if policy_digest is not None and digest != policy_digest:
            raise ValueError("transaction policy digest differs from expected policy")
        if receipt.get("live_cfr") is not False:
            raise ValueError("unsupported live solver receipt")
        counts["applied_locks"] = n
        applied = {field: receipt[field] for field in (
            "schema", "backend", "policy_identity", "policy_digest", "revision",
            "applied_infosets", "applied_combos", "live_cfr",
        )}
    elif policy_digest is not None:
        raise ValueError("expected policy digest requires a transaction receipt")
    result = {
        "schema": SCHEMA,
        "selection_schema": resolution["schema"],
        "selector_version": resolution["selector_version"],
        "request_digest": resolution["request_digest"],
        "resolved_digest": resolution["resolved_digest"],
        "projection_weights_digest": resolution["projection_weights_digest"],
        "tree_digest": resolution["tree_digest"],
        "strategy_digest": resolution["strategy_digest"],
        "baseline_digest": resolution["baseline_digest"],
        "generation": resolution["generation"],
        "texture_provider": resolution["texture_provider"],
        "size_convention": resolution["size_convention"],
        "weight_definition": resolution["weight_definition"],
        "capabilities": dict(resolution["capabilities"]),
        "counts": counts,
        "coverage": resolution.get("coverage"),
        "mass": dict(resolution["mass"]),
        "mass_scope": resolution["mass_scope"],
        "conditional_exposure": resolution.get("conditional_exposure"),
        "excluded_reasons": dict(resolution["excluded_reasons"]),
        "unmatched_combo_ids": list(resolution.get("unmatched_combo_ids", [])),
        "bucket_collisions": list(resolution["bucket_collisions"]),
        "bucket_collision_details": list(resolution["bucket_collision_details"]),
        "detached_native_preview": dict(resolution["detached_native_preview"]),
        "abstention_reasons": list(resolution["abstention_reasons"]),
        "transaction": applied,
    }
    return {**result, "manifest_digest": canonical_digest(result)}


def verify_manifest(manifest: dict) -> bool:
    """Verify integrity of a compact manifest without requiring native storage."""
    payload = {key: value for key, value in manifest.items() if key != "manifest_digest"}
    return (manifest.get("schema") in (SCHEMA, "pe-ordered-river-batch-audit/v1") and
            canonical_digest(payload) == manifest.get("manifest_digest"))


def audit_batch(resolutions, receipt: dict, *, expected_entries=None) -> dict:
    """Audit a detached batch against all of its original dry runs.

    Applied counts describe unique destination slots, so overlapping requests
    are counted once. An optional independently pinned entry list also checks
    policy identities and digests.
    """
    resolutions = list(resolutions)
    if not resolutions or receipt.get("schema") != "pe-runout-lock-batch/v1":
        raise ValueError("unsupported or empty batch")
    manifests = [audit_manifest(r) for r in resolutions]
    identity_fields = ("tree_digest", "strategy_digest", "baseline_digest", "generation",
                       "projection_weights_digest")
    if any(len({r[field] for r in resolutions}) != 1 for field in identity_fields):
        raise ValueError("batch resolutions have different source identities")
    fields = ("request_digest", "resolved_digest", "projection_weights_digest")
    entries = receipt.get("entries")
    if not isinstance(entries, list) or not entries or any(not isinstance(e, dict) for e in entries):
        raise ValueError("invalid batch entries")
    if any(set(e) != {*fields, "policy_identity", "policy_digest"} or
           any(not isinstance(e[f], str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", e[f])
               for f in fields) or
           not isinstance(e["policy_identity"], str) or not e["policy_identity"] or
           not isinstance(e["policy_digest"], str) or
           not re.fullmatch(r"sha256:[0-9a-f]{64}", e["policy_digest"]) for e in entries):
        raise ValueError("invalid batch policy identity")
    if Counter(tuple(e[f] for f in fields) for e in entries) != Counter(
            tuple(r[f] for f in fields) for r in resolutions):
        raise ValueError("batch entries do not match resolutions")
    if entries != sorted(entries, key=canonical_digest) or receipt.get("batch_digest") != canonical_digest(entries):
        raise ValueError("batch digest or entry order differs")
    if expected_entries is not None and sorted(expected_entries, key=canonical_digest) != entries:
        raise ValueError("batch policies differ from expected entries")
    n, infosets, revision = (receipt.get(k) for k in ("applied_combos", "applied_infosets", "revision"))
    slots = {(row["infoset"], row["combo"]) for r in resolutions for row in r["rows"]}
    capacity = Counter(name for name, _ in slots)
    if (type(n) is not int or type(infosets) is not int or type(revision) is not int or
            not 0 <= infosets <= len(capacity) or not 0 <= n <= len(slots) or revision < 0 or
            bool(n) != bool(infosets) or infosets > n or (n and not revision) or
            n > sum(sorted(capacity.values(), reverse=True)[:infosets])):
        raise ValueError("invalid batch applied counts")
    if any(r["abstention_reasons"] for r in resolutions):
        raise ValueError("batch cannot contain abstaining requests")
    # An unrepresentable shared slot is rejected by the compiler before
    # publication, including when a receipt claims an idempotent replay.
    if any(not r["detached_native_preview"]["eligible"] for r in resolutions):
        raise ValueError("batch cannot apply an ineligible selection")
    if receipt.get("backend") != "pe-storage-f64-detached/v1" or receipt.get("live_cfr") is not False:
        raise ValueError("unsupported batch backend")
    result = {"schema": "pe-ordered-river-batch-audit/v1",
              "sources": {field: resolutions[0][field] for field in identity_fields},
              "manifests": sorted(manifests, key=canonical_digest),
              "entries": entries, "batch_digest": receipt["batch_digest"],
              "transaction": {k: receipt[k] for k in
                              ("backend", "revision", "applied_infosets", "applied_combos", "live_cfr")}}
    return {**result, "manifest_digest": canonical_digest(result)}
