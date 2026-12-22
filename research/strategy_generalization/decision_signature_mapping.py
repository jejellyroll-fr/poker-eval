"""Resolve identity and certified decision-signature source-node strategies.

Node IDs are local to one solved profile.  This module keeps the diagnostic
identity join separate from the complete-policy mapping and returns enough
evidence to audit each resolved or rejected pair.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any


class MappingResolutionError(ValueError):
    pass


_SHA = re.compile(r"^sha256:[0-9a-f]{64}$")
_TREE_FIELDS = (
    "schema", "family", "action_kinds", "bet_fractions", "raise_fractions",
    "min_raise", "pot_limit", "max_actions", "nodes", "decisions",
    "terminals",
)


def _fail(reason: str) -> None:
    raise MappingResolutionError(reason)


def _valid_hash(value: Any) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _mapping_digest(mapping: dict[str, int]) -> str:
    payload = json.dumps(mapping, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def action_signature(node: dict[str, Any]) -> tuple[int, tuple[str, ...]]:
    seat = node.get("player")
    actions = node.get("action_ids")
    if not isinstance(seat, int) or isinstance(seat, bool) or seat not in (0, 1):
        _fail("invalid_acting_seat")
    if (not isinstance(actions, list) or not actions or
            any(not isinstance(a, str) or not a for a in actions) or
            len(actions) != len(set(actions)) or
            node.get("action_count") != len(actions)):
        _fail("invalid_or_reordered_actions")
    return seat, tuple(actions)


def validate_certified_node_pair(
    source_node: dict[str, Any], target_node: dict[str, Any], *,
    source_action_ids: list[str], target_action_ids: list[str],
    action_mapping: dict[str, int],
) -> str | None:
    """Validate the common seat/action contract used by both transfer paths.

    Contexts may differ across profiles, so public history is returned as
    evidence by callers rather than treated as an identity requirement.
    """
    try:
        source_seat, source_actions = action_signature(source_node)
        target_seat, target_actions = action_signature(target_node)
    except MappingResolutionError as exc:
        return str(exc)
    if source_seat != target_seat:
        return "acting_seat_mismatch"
    if source_actions != tuple(source_action_ids):
        return "source_action_order_mismatch"
    if target_actions != tuple(target_action_ids):
        return "target_action_order_mismatch"
    expected_keys = {str(i) for i in range(len(source_actions))}
    if set(action_mapping) != expected_keys:
        return "action_mapping_incomplete"
    if any(not isinstance(action_mapping[key], int) or
           isinstance(action_mapping[key], bool) or
           not 0 <= action_mapping[key] < len(target_actions)
           for key in expected_keys):
        return "action_mapping_illegal_target"
    return None


def resolve_certified_source_node(
    source_nodes: dict[int, dict[str, Any]], target_node: dict[str, Any],
    mapping: dict[str, Any],
) -> tuple[int | None, dict[str, Any] | None, str | None]:
    """Resolve one source ID by target seat and ordered decision signature."""
    try:
        seat, target_actions = action_signature(target_node)
    except MappingResolutionError as exc:
        return None, None, str(exc)
    if tuple(mapping.get("target_action_ids", [])) != target_actions:
        return None, None, "target_action_signature_mapping_mismatch"
    action_map = mapping.get("action_mapping")
    if not isinstance(action_map, dict) or not _valid_hash(mapping.get("action_mapping_hash")):
        return None, None, "certified_mapping_hash_missing_or_invalid"
    if _mapping_digest(action_map) != mapping["action_mapping_hash"]:
        return None, None, "certified_mapping_hash_mismatch"
    seat_nodes = mapping.get("source_node_by_seat")
    if not isinstance(seat_nodes, dict) or str(seat) not in seat_nodes:
        return None, None, "certified_source_node_seat_missing"
    source_id = seat_nodes[str(seat)]
    if not isinstance(source_id, int) or isinstance(source_id, bool):
        return None, None, "certified_source_node_id_invalid"
    source_node = source_nodes.get(source_id)
    if source_node is None:
        return source_id, None, "certified_source_node_missing"
    reason = validate_certified_node_pair(
        source_node, target_node,
        source_action_ids=mapping.get("source_action_ids", []),
        target_action_ids=mapping.get("target_action_ids", []),
        action_mapping=action_map,
    )
    return source_id, source_node, reason


def _validate_profile(profile: dict[str, Any], label: str) -> None:
    tree = profile.get("tree")
    if not isinstance(tree, dict) or not _valid_hash(tree.get("hash")):
        _fail(f"{label}_tree_hash_missing_or_invalid")
    ranges = profile.get("ranges")
    if (not isinstance(ranges, list) or len(ranges) != 2 or
            any(not _valid_hash(r.get("hash")) for r in ranges)):
        _fail(f"{label}_range_hash_missing_or_invalid")
    if not isinstance(profile.get("board"), str) or not profile["board"]:
        _fail(f"{label}_board_missing")
    context = profile.get("game_context")
    if not isinstance(context, dict):
        _fail(f"{label}_game_context_missing")
    for field in ("pot", "stack", "big_blind", "min_raise"):
        value = context.get(field)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            _fail(f"{label}_{field}_invalid")
    invested = context.get("invested")
    if (not isinstance(invested, (int, float)) or isinstance(invested, bool) or
            invested < 0 or context["stack"] <= invested):
        _fail(f"{label}_stack_or_invested_invalid")
    for field in ("bet_fractions", "raise_fractions"):
        values = context.get(field)
        if (not isinstance(values, list) or not values or
                any(not isinstance(value, (int, float)) or isinstance(value, bool) or
                    value <= 0 for value in values)):
            _fail(f"{label}_{field}_invalid")
    if (context["min_raise"] != tree.get("min_raise") or
            context["bet_fractions"] != tree.get("bet_fractions") or
            context["raise_fractions"] != tree.get("raise_fractions")):
        _fail(f"{label}_game_sizing_differs_from_tree")
    if not all(isinstance(context.get(field), str) and context[field]
               for field in ("range0", "range1")):
        _fail(f"{label}_raw_ranges_missing")
    nodes = profile.get("nodes")
    if not isinstance(nodes, list):
        _fail(f"{label}_nodes_missing")
    seen: set[int] = set()
    for node in nodes:
        node_id = node.get("node")
        if not isinstance(node_id, int) or isinstance(node_id, bool) or node_id < 0:
            _fail(f"{label}_invalid_node_id")
        if node_id in seen:
            _fail(f"{label}_duplicate_node_id")
        seen.add(node_id)
        action_signature(node)
        if not isinstance(node.get("path"), str) or not node["path"].startswith("r"):
            _fail(f"{label}_public_history_missing")
        for field in ("decision_context_hash", "context_csv_sha256",
                      "rows_csv_sha256", "conditional_ev_provenance"):
            if not _valid_hash(node.get(field)):
                _fail(f"{label}_{field}_missing_or_invalid")
        rows = node.get("rows")
        if not isinstance(rows, list) or not rows:
            _fail(f"{label}_rows_missing")
        if any(not isinstance(row.get("made_category"), int) or
               not isinstance(row.get("hand"), str) for row in rows):
            _fail(f"{label}_row_support_invalid")


def _tree_shape(profile: dict[str, Any]) -> dict[str, Any]:
    return {key: profile["tree"].get(key) for key in _TREE_FIELDS}


def resolve_node_mapping(
    source: dict[str, Any], target: dict[str, Any], *, strategy: str,
    certified_mappings: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve nodes for one source/target profile pair with audit evidence.

    ``identity-node-id`` reproduces the former diagnostic's numeric join.
    ``certified-decision-signature`` uses the complete-policy mapping selected
    by the target's ordered legal-action signature and acting seat.
    """
    if strategy not in {"identity-node-id", "certified-decision-signature"}:
        _fail("unknown_mapping_strategy")
    _validate_profile(source, "source")
    _validate_profile(target, "target")
    if source["tree_family"] != target["tree_family"]:
        _fail("tree_family_mismatch")
    if _tree_shape(source) != _tree_shape(target):
        _fail("tree_sizing_or_structure_mismatch")
    source_nodes = {int(n["node"]): n for n in source["nodes"]}
    source_by_sig: dict[tuple[int, tuple[str, ...]], list[dict[str, Any]]] = {}
    for node in source["nodes"]:
        source_by_sig.setdefault(action_signature(node), []).append(node)
    declared = {tuple(m["target_action_ids"]): m for m in (certified_mappings or [])}
    for mapping in (certified_mappings or []):
        amap = mapping.get("action_mapping")
        if not isinstance(amap, dict) or not _valid_hash(mapping.get("action_mapping_hash")):
            _fail("certified_mapping_hash_missing_or_invalid")
        if _mapping_digest(amap) != mapping["action_mapping_hash"]:
            _fail("certified_mapping_hash_mismatch")
    resolved: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    reasons: Counter[str] = Counter()
    for target_node in sorted(target["nodes"], key=lambda n: int(n["node"])):
        target_id = int(target_node["node"])
        seat, actions = action_signature(target_node)
        if strategy == "identity-node-id":
            source_node = source_nodes.get(target_id)
            if source_node is None:
                reason = "identity_source_node_missing"
            else:
                try:
                    source_seat, source_actions = action_signature(source_node)
                    reason = (None if source_seat == seat and source_actions == actions
                              else "identity_seat_or_ordered_actions_mismatch")
                except MappingResolutionError as exc:
                    reason = str(exc)
        else:
            mapping = declared.get(actions)
            if mapping is None:
                source_node, reason = None, "no_certified_action_signature_mapping"
            else:
                _, source_node, reason = resolve_certified_source_node(
                    source_nodes, target_node, mapping
                )
                if reason is not None:
                    reason = f"certified_{reason}"
        if reason is not None:
            rejected.append({"target_node": target_id, "reason": reason})
            reasons[reason] += 1
            continue
        if source_node is None:
            _fail("resolved_source_node_missing")
        resolved.append({
            "target_node": target_id,
            "source_node": int(source_node["node"]),
            "acting_seat": seat,
            "action_ids": list(actions),
            "source_public_history": source_node["path"],
            "target_public_history": target_node["path"],
            "public_history_exact_match": source_node["path"] == target_node["path"],
            "source_decision_context_hash": source_node["decision_context_hash"],
            "target_decision_context_hash": target_node["decision_context_hash"],
            "source_rows_hash": source_node["rows_csv_sha256"],
            "target_rows_hash": target_node["rows_csv_sha256"],
            "source_supported_categories": sorted({int(r["made_category"]) for r in source_node["rows"]}),
            "target_supported_categories": sorted({int(r["made_category"]) for r in target_node["rows"]}),
        })
    return {
        "strategy": strategy,
        "source_tree_hash": source["tree"]["hash"],
        "target_tree_hash": target["tree"]["hash"],
        "source_range_hashes": [r["hash"] for r in source["ranges"]],
        "target_range_hashes": [r["hash"] for r in target["ranges"]],
        "source_board": source["board"],
        "target_board": target["board"],
        "source_game_context": source["game_context"],
        "target_game_context": target["game_context"],
        "source_node_count": len(source["nodes"]),
        "target_node_count": len(target["nodes"]),
        "resolved_count": len(resolved),
        "rejected_count": len(rejected),
        "rejection_reasons": dict(sorted(reasons.items())),
        "resolved": resolved,
        "rejected": rejected,
    }
