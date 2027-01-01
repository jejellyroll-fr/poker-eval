"""Frozen, development-only root-action evaluation utilities for PLO4 river.

This module provides construction and accounting primitives. Evaluation is
available only through ``evaluate_development_context`` and requires an
explicit frozen preregistration flag plus development-only context metadata.
It does not select policies or mixture weights.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

import fixed_opponent_profile_eval as fixed_eval
import solver_profile_rows as rows_export
import solver_profiles
from solver_profiles import _require, canonical_profile_hash


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_sha256(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return True


def _validate_action_mapping(value: Any) -> dict[str, str]:
    _require(isinstance(value, dict), "frozen action mapping must be an object")
    _require(value.get("check") == "check" and
             value.get("bet_50") == "bet:0.5",
             "frozen action mapping must include check and 0.5-pot bet")
    _require(len(value) >= 2 and
             all(isinstance(label, str) and label for label in value) and
             all(isinstance(action, str) and action for action in value.values()) and
             len(set(value.values())) == len(value),
             "frozen root action labels and ids must be unique nonempty strings")
    for label, action in value.items():
        if label in {"check", "bet_50"}:
            continue
        _require(action.startswith("bet:"),
                 f"additional root action must be a bet size: {label}")
        try:
            fraction = float(action.split(":", 1)[1])
        except (IndexError, ValueError):
            fraction = math.nan
        _require(math.isfinite(fraction) and fraction > 0.0,
                 f"additional bet action has an invalid fraction: {label}")
    return {str(label): str(action) for label, action in value.items()}


def _safe_component(value: Any, label: str) -> str:
    _require(isinstance(value, str) and value not in {".", ".."} and
             re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value) is not None,
             f"{label} must be a safe filename component")
    return value


def _legal_action_mapping(action_mapping: dict[str, str], root_action_ids: list[str]) -> dict[str, str]:
    legal = set(root_action_ids)
    required = {action_mapping["check"], action_mapping["bet_50"]}
    _require(required.issubset(legal), "a required frozen root action is not legal in this native tree")
    return {label: action_id for label, action_id in action_mapping.items()
            if action_id in legal}


def _action_row(profile: dict[str, Any], hero_seat: int) -> dict[str, Any]:
    root_rows = [row for row in profile.get("decisions", [])
                 if int(row.get("node", -1)) == 0]
    _require(len(root_rows) == 1, "profile must have exactly one root decision row")
    root = root_rows[0]
    _require(int(root.get("player", -1)) == hero_seat,
             "root actor does not match the declared hero seat")
    return root


def force_root_action_profile(
    target_profile: dict[str, Any], *, hero_seat: int, action_id: str
) -> dict[str, Any]:
    """Return a canonical profile that forces one legal hero root action."""
    _require(hero_seat in (0, 1), "hero seat must be 0 or 1")
    _require(target_profile.get("strategy_hash") == canonical_profile_hash(target_profile),
             "target profile canonical hash differs")
    root = _action_row(target_profile, hero_seat)
    _require(action_id in root.get("action_ids", []),
             f"root action is not legal: {action_id}")
    candidate = json.loads(json.dumps(target_profile))
    candidate_root = _action_row(candidate, hero_seat)
    width = int(candidate["combo_width"])
    action_count = len(candidate_root["action_ids"])
    candidate_root["probabilities"] = [
        [1.0 if action == action_id else 0.0 for _ in range(width)]
        for action in candidate_root["action_ids"]
    ]
    _require(len(candidate_root["probabilities"]) == action_count,
             "constructed root action matrix has the wrong width")
    candidate["averaging"] = "declared"
    candidate["strategy_hash"] = canonical_profile_hash(candidate)
    return candidate


def _profile_rows(profile: dict[str, Any]) -> dict[int, dict[str, Any]]:
    rows = {int(row["node"]): row for row in profile.get("decisions", [])}
    _require(len(rows) == len(profile.get("decisions", [])),
             "profile has duplicate decision node rows")
    return rows


def _board_cards(value: Any) -> list[str]:
    text = "".join(value) if isinstance(value, list) else str(value).replace(",", "")
    _require(len(text) == 10, "native board must contain exactly five cards")
    cards = [text[index:index + 2] for index in range(0, len(text), 2)]
    _require(len(set(cards)) == 5, "native board contains duplicate cards")
    return cards


def _validate_native_tree_settings(manifest: dict[str, Any], context: dict[str, Any]) -> None:
    context_id = context["context_id"]
    native_stacks = manifest.get("stacks")
    _require(isinstance(native_stacks, list) and len(native_stacks) == 2 and
             [float(value) for value in native_stacks] ==
             [float(context.get("stack")), float(context.get("stack"))],
             f"tree stacks differ from frozen fixture for {context_id}")
    _require(float(manifest.get("pot")) == float(context.get("pot")) and
             [float(value) for value in manifest.get("invested", [])] ==
             [float(value) for value in context.get("invested", [])] and
             int(manifest.get("first_to_act")) == int(context.get("first_to_act")) and
             float(manifest.get("big_blind")) == float(context.get("big_blind")),
             f"tree settings differ from frozen fixture for {context_id}")


def _validate_context_game(
    context: dict[str, Any],
    manifest: dict[str, Any],
    ranges: Any,
    action_mapping: dict[str, str],
) -> None:
    """Require the native tree and seat-ordered ranges to describe the fixture game."""
    context_id = context["context_id"]
    _require(sorted(_board_cards(manifest.get("board"))) ==
             sorted(_board_cards(context.get("board"))),
             f"manifest board differs from frozen fixture for {context_id}")
    _validate_native_tree_settings(manifest, context)
    _require(isinstance(ranges, (list, tuple)) and len(ranges) == 2,
             f"seat-ordered weighted ranges are missing for {context_id}")
    _require(list(ranges) == [context.get("range0"), context.get("range1")],
             f"seat-ordered ranges differ from frozen fixture for {context_id}")
    if "action_mapping" in context:
        _require(_validate_action_mapping(context["action_mapping"]) == action_mapping,
                 "context action mapping differs from the frozen protocol mapping")


def _canonical_json_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _preflight_context_output_dirs(output_dir: Path, context_ids: list[str]) -> dict[str, Path]:
    destinations = {_safe_component(context_id, "context identifier"): output_dir / context_id
                    for context_id in context_ids}
    _require(all(not path.is_symlink() and (not path.exists() or path.is_dir())
                 for path in destinations.values()),
             "per-context output destinations must be ordinary directories")
    return destinations


def _validate_frozen_contexts(
    *,
    contexts: list[dict[str, Any]],
    protocol_path: Path | None,
    fixture_path: Path | None,
    expected_protocol_sha256: str,
    expected_fixture_sha256: str,
    expected_native_lane_binary_sha256: str,
    expected_source_sha256: dict[str, str],
    expected_native_artifacts: dict[str, dict[str, Any]],
    action_mapping: dict[str, str],
    require_complete_development_split: bool = True,
) -> None:
    _require(protocol_path is not None and fixture_path is not None,
             "frozen protocol and fixture paths are required")
    protocol_bytes = protocol_path.read_bytes()
    fixture_bytes = fixture_path.read_bytes()
    _require(sha256_file(protocol_path) == expected_protocol_sha256,
             "protocol bytes differ from the frozen preregistration identity")
    _require(sha256_file(fixture_path) == expected_fixture_sha256,
             "fixture bytes differ from the frozen fixture identity")
    protocol = json.loads(protocol_bytes)
    fixture = json.loads(fixture_bytes)
    _require(protocol.get("schema") == "pe-555-prospective-economic-factorial-protocol/v3",
             "unsupported prospective factorial protocol schema")
    _require(protocol.get("execution_status") == "NOT EXECUTED",
             "candidate outcomes require an unexecuted frozen protocol")
    _require(protocol.get("fixture_sha256") == expected_fixture_sha256,
             "protocol does not bind the supplied fixture bytes")
    _require(protocol.get("native_lane_binary_sha256") ==
             expected_native_lane_binary_sha256,
             "protocol does not bind the native lane binary")
    _require(protocol.get("evaluation_source_sha256") == expected_source_sha256,
             "protocol does not bind the evaluation source and certifier hashes")
    protocol_artifacts = protocol.get("native_artifacts")
    _require(isinstance(protocol_artifacts, dict),
             "protocol does not bind native tree/profile artifacts")
    for context_id, artifact in expected_native_artifacts.items():
        expected = {
            "manifest_sha256": artifact.get("manifest_sha256"),
            "target_profile_sha256": artifact.get("target_profile_sha256"),
        }
        _require(protocol_artifacts.get(context_id) == expected,
                 f"protocol tree/profile hashes differ for {context_id}")
    _require(protocol.get("action_mapping") == action_mapping,
             "action mapping differs from the frozen protocol")
    fixture_contexts = fixture.get("contexts", [])
    split_design = protocol.get("split_design")
    _require(isinstance(split_design, dict),
             "protocol does not bind development/validation/final split manifests")
    for split in ("development", "validation", "final_test"):
        split_rows = [context for context in fixture_contexts
                      if context.get("split") == split]
        summary = split_design.get(split)
        _require(isinstance(summary, dict) and
                 summary.get("context_count") == len(split_rows) and
                 summary.get("positive_context_count") == sum(
                     context.get("coverage_expectation") == "positive"
                     for context in split_rows
                 ) and
                 summary.get("negative_control_count") == sum(
                     context.get("coverage_expectation") == "negative_control"
                     for context in split_rows
                 ) and
                 summary.get("independent_board_family_count") ==
                 len({context.get("family_id") for context in split_rows}) and
                 summary.get("context_manifest_sha256") ==
                 _canonical_json_sha256(split_rows),
                 f"{split} manifest differs from the frozen fixture")
    development_contexts = [context for context in fixture_contexts
                            if context.get("split") == "development"]
    if require_complete_development_split:
        _require(contexts == development_contexts,
                 "evaluation contexts differ from the frozen development fixture")
    else:
        development_by_id = {context.get("context_id"): context
                             for context in development_contexts}
        _require(len(contexts) == 1 and
                 development_by_id.get(contexts[0].get("context_id")) == contexts[0],
                 "evaluation context differs from the frozen development fixture")


def root_action_combo_ledger(
    manifest: dict[str, Any],
    profile: dict[str, Any],
    ranges_text: tuple[str, str],
    *,
    hero_seat: int,
    action_id: str,
) -> list[dict[str, Any]]:
    """Enumerate conditional EV and immediate opponent response mass per hero combo."""
    _require(hero_seat in (0, 1), "hero seat must be 0 or 1")
    opponent_seat = 1 - hero_seat
    nodes = {int(node["id"]): node for node in manifest.get("nodes", [])}
    _require(0 in nodes, "manifest has no root node")
    _require(profile.get("tree_hash") == manifest.get("tree_hash"),
             "profile tree hash differs from manifest")
    expected_ranges = [row.get("hash") for row in manifest.get("ranges", [])]
    _require(profile.get("range_hashes") == expected_ranges,
             "profile range hashes differ from manifest")
    _require(profile.get("strategy_hash") == canonical_profile_hash(profile),
             "profile canonical hash differs")
    root = _action_row(profile, hero_seat)
    _require(root["action_ids"] == [str(edge["id"]) for edge in nodes[0]["actions"]],
             "root action ids differ from the native tree manifest")
    _require(action_id in root["action_ids"], f"root action is not legal: {action_id}")
    _require(int(nodes[0]["player"]) == hero_seat,
             "native tree root actor differs from declared hero seat")
    action_index = root["action_ids"].index(action_id)
    root_edge = nodes[0]["actions"][action_index]
    first_node_id = int(root_edge["child"])
    first_node = nodes[first_node_id]

    ranges = [rows_export.parse_weighted_range(ranges_text[seat], f"range{seat}")
              for seat in (0, 1)]
    raw_board = manifest["board"]
    board_text = ("".join(raw_board) if isinstance(raw_board, list)
                  else str(raw_board).replace(",", ""))
    board = [board_text[index:index + 2] for index in range(0, len(board_text), 2)]
    ranks = [[rows_export.omaha_best_value(combo["cards"], board)
              for combo in ranges[seat]] for seat in (0, 1)]
    decisions = _profile_rows(profile)

    def path_value(node_id: int, combo0: int, combo1: int) -> float:
        node = nodes[node_id]
        if node.get("terminal") is True:
            if node.get("terminal_kind") == "fold":
                return float(node["payoff"][hero_seat])
            hero_combo = combo0 if hero_seat == 0 else combo1
            opponent_combo = combo1 if hero_seat == 0 else combo0
            hero_rank = ranks[hero_seat][hero_combo]
            opponent_rank = ranks[opponent_seat][opponent_combo]
            pot = float(node["pot"]) - float(node.get("rake", 0.0))
            invested = float(node["invested"][hero_seat])
            if hero_rank > opponent_rank:
                return pot - invested
            if hero_rank < opponent_rank:
                return -invested
            return pot * 0.5 - invested
        row = decisions.get(node_id)
        _require(row is not None, f"profile lacks decision node {node_id}")
        actor = int(node["player"])
        combo = combo0 if actor == 0 else combo1
        total = 0.0
        for index, edge in enumerate(node["actions"]):
            total += float(row["probabilities"][index][combo]) * path_value(
                int(edge["child"]), combo0, combo1
            )
        return total

    response_row = None
    response_ids: list[str] = []
    if not first_node.get("terminal"):
        _require(int(first_node["player"]) == opponent_seat,
                 "the root action does not lead directly to an opponent response")
        response_row = decisions.get(first_node_id)
        _require(response_row is not None, "profile lacks opponent response node")
        response_ids = [str(value) for value in response_row["action_ids"]]
        _require(response_ids == [str(edge["id"]) for edge in first_node["actions"]],
                 "opponent response action ids differ from the manifest")

    ledger: list[dict[str, Any]] = []
    for hero_combo, hero_hand in enumerate(ranges[hero_seat]):
        compatible: list[tuple[int, dict[str, Any]]] = []
        for opponent_combo, opponent_hand in enumerate(ranges[opponent_seat]):
            if hero_hand["mask"] & opponent_hand["mask"] == 0:
                compatible.append((opponent_combo, opponent_hand))
        raw_mass = sum(float(hand["weight"]) for _, hand in compatible)
        weighted_mass = float(hero_hand["weight"]) * raw_mass
        if raw_mass <= 0.0:
            ledger.append({
                "hero_combo_index": hero_combo,
                "hero_combo": "".join(hero_hand["cards"]),
                "hero_range_weight": float(hero_hand["weight"]),
                "compatible_opponent_combo_count": 0,
                "compatible_opponent_weight": 0.0,
                "joint_compatible_mass": 0.0,
                "action_id": action_id,
                "conditional_ev_chips": None,
                "opponent_response_probabilities": {},
            })
            continue
        value = 0.0
        response_mass = {action: 0.0 for action in response_ids}
        for opponent_combo, opponent_hand in compatible:
            combo0, combo1 = ((hero_combo, opponent_combo) if hero_seat == 0
                              else (opponent_combo, hero_combo))
            weight = float(opponent_hand["weight"])
            value += weight * path_value(first_node_id, combo0, combo1)
            if response_row is not None:
                for response_index, response in enumerate(response_ids):
                    response_mass[response] += weight * float(
                        response_row["probabilities"][response_index][opponent_combo]
                    )
        ledger.append({
            "hero_combo_index": hero_combo,
            "hero_combo": "".join(hero_hand["cards"]),
            "hero_range_weight": float(hero_hand["weight"]),
            "compatible_opponent_combo_count": len(compatible),
            "compatible_opponent_weight": raw_mass,
            "joint_compatible_mass": weighted_mass,
            "action_id": action_id,
            "conditional_ev_chips": value / raw_mass,
            "opponent_response_probabilities": {
                action: response_mass[action] / raw_mass for action in response_ids
            },
        })
    return ledger


def evaluate_development_context(
    *,
    context: dict[str, Any],
    manifest_path: Path,
    target_profile_path: Path,
    certify: Path,
    ranges: tuple[str, str],
    action_mapping: dict[str, str],
    output_dir: Path,
    preregistration_frozen: bool,
    preregistration_sha256: str,
    fixture_sha256: str,
    native_lane_binary_sha256: str,
    expected_source_sha256: dict[str, str],
    expected_manifest_sha256: str,
    expected_target_profile_sha256: str,
    frozen_protocol_path: Path | None = None,
    frozen_fixture_path: Path | None = None,
    native_lane_binary_path: Path | None = None,
) -> dict[str, Any]:
    """Evaluate frozen root actions for one explicitly development context.

    The function refuses to execute until the caller supplies a frozen
    preregistration identity. It has no candidate or mixture selection path.
    """
    _require(preregistration_frozen is True,
             "economic evaluation requires a frozen preregistration")
    _require(context.get("split") == "development",
             "only development contexts may be evaluated by this utility")
    _require(context.get("hero_seat") in (0, 1), "context hero seat is invalid")
    _require(context.get("opponent_seat") == 1 - context["hero_seat"],
             "context opponent seat is inconsistent")
    _require(_is_sha256(preregistration_sha256) and _is_sha256(fixture_sha256),
             "preregistration and fixture hashes must be SHA-256 hex strings")
    _require(_is_sha256(native_lane_binary_sha256),
             "native lane binary identity must be a SHA-256 hex string")
    _require(_is_sha256(expected_manifest_sha256) and
             _is_sha256(expected_target_profile_sha256),
             "tree and target profile identities must be SHA-256 hex strings")
    _require(sha256_file(manifest_path) == expected_manifest_sha256,
             "tree manifest byte hash differs from frozen identity")
    _require(sha256_file(target_profile_path) == expected_target_profile_sha256,
             "target profile byte hash differs from frozen identity")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target = json.loads(target_profile_path.read_text(encoding="utf-8"))
    _require(target.get("strategy_hash") == canonical_profile_hash(target),
             "target profile canonical hash differs")
    _require(manifest.get("tree_hash") == target.get("tree_hash"),
             "target profile is bound to another tree")
    hero_seat = int(context["hero_seat"])
    action_mapping = _validate_action_mapping(action_mapping)
    _validate_frozen_contexts(
        contexts=[context],
        protocol_path=frozen_protocol_path,
        fixture_path=frozen_fixture_path,
        expected_protocol_sha256=preregistration_sha256,
        expected_fixture_sha256=fixture_sha256,
        expected_native_lane_binary_sha256=native_lane_binary_sha256,
        expected_source_sha256=expected_source_sha256,
        expected_native_artifacts={context["context_id"]: {
            "manifest_sha256": expected_manifest_sha256,
            "target_profile_sha256": expected_target_profile_sha256,
        }},
        action_mapping=action_mapping,
        require_complete_development_split=False,
    )
    _validate_context_game(context, manifest, ranges, action_mapping)
    _require(native_lane_binary_path is not None and native_lane_binary_path.is_file(),
             "native lane binary path is required for provenance verification")
    _require(sha256_file(native_lane_binary_path) == native_lane_binary_sha256,
             "native lane binary differs from the frozen identity")
    root = _action_row(target, hero_seat)
    legal_action_mapping = _legal_action_mapping(action_mapping, root["action_ids"])

    actual_source_sha256 = {
        "certifier_binary": sha256_file(certify),
        "evaluator_source": sha256_file(Path(__file__)),
        "fixed_opponent_oracle_source": sha256_file(Path(fixed_eval.__file__)),
        "solver_profile_rows_source": sha256_file(Path(rows_export.__file__)),
        "solver_profile_contract_source": sha256_file(Path(solver_profiles.__file__)),
    }
    _require(set(expected_source_sha256) == set(actual_source_sha256) and
             all(_is_sha256(value) for value in expected_source_sha256.values()),
             "all frozen source and certifier hashes are required")
    _require(expected_source_sha256 == actual_source_sha256,
             "certifier or evaluator source hash differs from frozen identity")
    identity = {
        "preregistration_sha256": preregistration_sha256,
        "fixture_sha256": fixture_sha256,
        "native_lane_binary_sha256": native_lane_binary_sha256,
        "manifest_bytes_sha256": expected_manifest_sha256,
        "target_profile_bytes_sha256": expected_target_profile_sha256,
        "tree_hash": manifest["tree_hash"],
        "range_hashes": target["range_hashes"],
        "target_policy_hash": target["strategy_hash"],
        "source_sha256": actual_source_sha256,
    }
    actions: dict[str, Any] = {}
    context_output_dir = _preflight_context_output_dirs(
        output_dir, [context["context_id"]]
    )[context["context_id"]]
    output_dir = context_output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    for label, action_id in legal_action_mapping.items():
        _safe_component(label, "action label")
        candidate = force_root_action_profile(
            target, hero_seat=hero_seat, action_id=action_id
        )
        candidate_path = output_dir / f"{context['context_id']}-{label}-candidate.json"
        candidate_bytes = (json.dumps(candidate, indent=2, sort_keys=True) + "\n").encode()
        fixed_eval._publish_immutable(candidate_path, candidate_bytes)
        ledger = root_action_combo_ledger(
            manifest, candidate, ranges, hero_seat=hero_seat, action_id=action_id
        )
        solver_config = context.get("solver", {})
        max_iterations = int(solver_config.get("certify_max_iterations", 64))
        _require(max_iterations > 0, "frozen certificate iteration limit must be positive")
        certificate = fixed_eval.evaluate_candidate(
            certify=certify,
            manifest_path=manifest_path,
            target_profile_path=target_profile_path,
            candidate_profile_path=candidate_path,
            target_seat=hero_seat,
            ranges=ranges,
            max_iterations=max_iterations,
            output_dir=output_dir,
            label=f"{context['context_id']}-{label}",
        )
        actions[label] = {
            "action_id": action_id,
            "candidate_profile_sha256": sha256_file(candidate_path),
            "candidate_policy_hash": candidate["strategy_hash"],
            "exact_policy_value_chips": certificate["policy_value_chips"],
            "independent_oracle_max_abs_delta_chips": certificate[
                "exhaustive_oracle_max_abs_delta_chips"
            ],
            "br_gap_chips": certificate["br_gap_chips"],
            "nashconv_chips": certificate["nashconv_chips"],
            "combo_ledger": ledger,
        }
    hero_values = {label: row["exact_policy_value_chips"][hero_seat]
                   for label, row in actions.items()}
    _require({"check", "bet_50"}.issubset(hero_values),
             "both preregistered root actions must be evaluated")
    return {
        "schema": "pe-555-development-root-action-evaluation/v1",
        "context_id": context["context_id"],
        "split": context["split"],
        "hero_seat": hero_seat,
        "opponent_seat": 1 - hero_seat,
        "candidate_or_mixture_selection_performed": False,
        "heldout_outcome_artifacts_read_or_evaluated": False,
        "identities": identity,
        "actions": actions,
        "bet_minus_check_ev_chips": hero_values["bet_50"] - hero_values["check"],
    }


def evaluate_development_contexts(
    *,
    contexts: list[dict[str, Any]],
    native_artifacts: dict[str, dict[str, Any]],
    certify: Path,
    output_dir: Path,
    frozen_identity: dict[str, Any],
    frozen_protocol_path: Path | None = None,
    frozen_fixture_path: Path | None = None,
    native_lane_binary_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Preflight a development-only context list, then evaluate its frozen actions.

    Each artifact record contains manifest/profile paths and their byte hashes,
    plus the two weighted range strings. All contexts are checked before the
    first certifier invocation so a held-out row cannot be partly consumed.
    """
    _require(frozen_identity.get("preregistration_frozen") is True,
             "economic evaluation requires a frozen preregistration")
    preregistration_sha256 = frozen_identity.get("preregistration_sha256")
    fixture_sha256 = frozen_identity.get("fixture_sha256")
    native_lane_binary_sha256 = frozen_identity.get("native_lane_binary_sha256")
    _require(_is_sha256(preregistration_sha256) and _is_sha256(fixture_sha256),
             "frozen preregistration and fixture SHA-256 identities are required")
    _require(_is_sha256(native_lane_binary_sha256),
             "frozen native lane binary SHA-256 identity is required")
    _require(isinstance(contexts, list) and contexts,
             "at least one frozen development context is required")
    _require(all(context.get("split") == "development" for context in contexts),
             "only development contexts may be passed to this utility")
    context_ids = [context.get("context_id") for context in contexts]
    _require(all(isinstance(value, str) and value for value in context_ids) and
             len(set(context_ids)) == len(context_ids),
             "development context identifiers must be unique nonempty strings")
    _require(set(context_ids) == set(native_artifacts),
             "native artifact index must exactly cover the development contexts")
    action_mapping = _validate_action_mapping(frozen_identity.get("action_mapping"))
    expected_source_sha256 = frozen_identity.get("source_sha256", {})
    _validate_frozen_contexts(
        contexts=contexts,
        protocol_path=frozen_protocol_path,
        fixture_path=frozen_fixture_path,
        expected_protocol_sha256=preregistration_sha256,
        expected_fixture_sha256=fixture_sha256,
        expected_native_lane_binary_sha256=native_lane_binary_sha256,
        expected_source_sha256=expected_source_sha256,
        expected_native_artifacts=native_artifacts,
        action_mapping=action_mapping,
    )
    _require(native_lane_binary_path is not None and native_lane_binary_path.is_file(),
             "native lane binary path is required for provenance verification")
    _require(sha256_file(native_lane_binary_path) == native_lane_binary_sha256,
             "native lane binary differs from the frozen identity")
    output_dirs = _preflight_context_output_dirs(output_dir, context_ids)
    for context in contexts:
        _require(context.get("hero_seat") in (0, 1) and
                 context.get("opponent_seat") == 1 - context["hero_seat"],
                 "development context has inconsistent hero/opponent seats")
    actual_source_sha256 = {
        "certifier_binary": sha256_file(certify),
        "evaluator_source": sha256_file(Path(__file__)),
        "fixed_opponent_oracle_source": sha256_file(Path(fixed_eval.__file__)),
        "solver_profile_rows_source": sha256_file(Path(rows_export.__file__)),
        "solver_profile_contract_source": sha256_file(Path(solver_profiles.__file__)),
    }
    _require(expected_source_sha256 == actual_source_sha256,
             "certifier or evaluator source hash differs from frozen identity")
    for context in contexts:
        artifact = native_artifacts[context["context_id"]]
        manifest_path = Path(artifact["manifest_path"])
        profile_path = Path(artifact["target_profile_path"])
        _require(sha256_file(manifest_path) == artifact.get("manifest_sha256"),
                 f"manifest hash differs for {context['context_id']}")
        _require(sha256_file(profile_path) == artifact.get("target_profile_sha256"),
                 f"profile hash differs for {context['context_id']}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        _validate_context_game(context, manifest, artifact.get("ranges"), action_mapping)
        _require(manifest.get("tree_hash") == profile.get("tree_hash") and
                 profile.get("strategy_hash") == canonical_profile_hash(profile),
                 f"tree/profile identity differs for {context['context_id']}")
        root = _action_row(profile, int(context["hero_seat"]))
        _legal_action_mapping(action_mapping, root["action_ids"])

    results: list[dict[str, Any]] = []
    for context in contexts:
        artifact = native_artifacts[context["context_id"]]
        results.append(evaluate_development_context(
            context=context,
            manifest_path=Path(artifact["manifest_path"]),
            target_profile_path=Path(artifact["target_profile_path"]),
            certify=certify,
            ranges=tuple(artifact["ranges"]),
            action_mapping=action_mapping,
            output_dir=output_dirs[context["context_id"]],
            preregistration_frozen=True,
            preregistration_sha256=preregistration_sha256,
            fixture_sha256=fixture_sha256,
            native_lane_binary_sha256=native_lane_binary_sha256,
            expected_source_sha256=expected_source_sha256,
            expected_manifest_sha256=artifact["manifest_sha256"],
            expected_target_profile_sha256=artifact["target_profile_sha256"],
            frozen_protocol_path=frozen_protocol_path,
            frozen_fixture_path=frozen_fixture_path,
            native_lane_binary_path=native_lane_binary_path,
        ))
    return results
