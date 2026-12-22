"""Pure domain model for composed multi-street strategy protocols (#610).

This module is an offline research adapter. It references existing typed rule
bundles by canonical digest and never replaces the solver traversal or rule
engine. It provides deterministic protocol resolution, an exact two-street
oracle with reach diagnostics, and explicit unsupported statuses for PLO4
two-street root evaluation.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

PROTOCOL_SCHEMA = "pe-strategy-protocol/v1"
EVALUATION_SCHEMA = "pe-strategy-protocol-evaluation/v1"
PARETO_SCHEMA = "pe-strategy-protocol-pareto/v1"
RULE_BUNDLE_SCHEMA = "pe-strategy-rules/v1"
TWO_STREET_ORACLE_SCHEMA = "pe-two-street-oracle/v1"
SOURCE_POLICY_SCHEMA = "pe-two-street-oracle-policy/v1"

SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
ACTION_RE = re.compile(
    r"^(fold|check|call|all_in_call|pot|all_in)$|"
    r"^(bet|raise_to):[0-9]+(?:\.[0-9]+)?(?:bb|chips|chip|pot|%pot)$"
)
OPERATORS = ("eq", "lt", "le", "gt", "ge")
SUPPORTED_VARIANTS = {0: "holdem_or_abstract", 4: "plo4"}
ALLOWED_FEATURES = frozenset({
    "public.street",
    "public.acting_seat",
    "public.pot_bb",
    "public.history_length",
    "public.board_card_count",
    "private.rank_bucket",
    "private.suit_count",
    "private.is_pair",
    "private.kicker_bucket",
})
FORBIDDEN_FEATURE_PARTS = (
    "opponent", "hidden", "future", "other", "remaining", "next_card",
    "deck_remaining", "hole_cards",
)
ORACLE_DEALS = tuple((left, right) for left in range(3) for right in range(3)
                     if left != right)


class ProtocolError(ValueError):
    """A protocol artifact, policy, or oracle evaluation is invalid."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ProtocolError(message)


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProtocolError(f"{label} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ProtocolError(f"{label} must be a finite number")
    return number


def _require_hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise ProtocolError(f"{label} must be a full sha256 reference")
    return value


def canonical_bytes(value: Mapping[str, Any]) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ProtocolError("value is outside canonical JSON") from error


def canonical_sha256(value: Mapping[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(value)).hexdigest()


def seal_protocol(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deep-copied protocol sealed with its canonical digest."""
    if not isinstance(raw, Mapping):
        raise ProtocolError("protocol root must be an object")
    sealed = json.loads(json.dumps(raw))
    sealed["protocol_sha256"] = None
    sealed["protocol_sha256"] = canonical_sha256(sealed)
    return sealed


def _validate_feature_name(name: Any, label: str) -> str:
    _require(isinstance(name, str) and name.strip(), f"{label} must be a non-empty string")
    lower = name.lower()
    for token in FORBIDDEN_FEATURE_PARTS:
        if token in lower:
            raise ProtocolError(f"{label} exposes forbidden hidden/future information: {name}")
    if name not in ALLOWED_FEATURES:
        raise ProtocolError(f"{label} is not in the permitted feature vocabulary: {name}")
    return name


def _match_operator(value: float, operator: str, threshold: float) -> bool:
    if operator == "eq":
        return value == threshold
    if operator == "lt":
        return value < threshold
    if operator == "le":
        return value <= threshold
    if operator == "gt":
        return value > threshold
    if operator == "ge":
        return value >= threshold
    raise ProtocolError(f"unsupported operator: {operator}")


@dataclass(frozen=True)
class Rule:
    precedence: int
    feature: str
    operator: str
    threshold: float
    action: str


@dataclass(frozen=True)
class Stage:
    stage_id: str
    context: Mapping[str, Any]
    allowed_features: frozenset[str]
    rule_bundle_id: str
    rule_bundle_sha256: str
    action_map: Mapping[str, str]
    transitions: Mapping[str, str | None]
    rules: tuple[Rule, ...]
    fallback: Mapping[str, Any]
    legal_actions: tuple[str, ...]
    action_count: int
    feature_dimensions: int


@dataclass(frozen=True)
class VerifiedProtocol:
    raw: Mapping[str, Any]
    protocol_sha256: str
    protocol_id: str
    initial_stage: str
    stages: Mapping[str, Stage]


@dataclass(frozen=True)
class Resolution:
    stage_id: str
    decision: str
    action: str | None
    rule_precedence: int | None
    matched_rule: Rule | None


def verify_protocol(raw: Any) -> VerifiedProtocol:
    """Validate a sealed protocol artifact and all context/rule references."""
    _require(isinstance(raw, Mapping), "protocol root must be an object")
    required_top = {
        "schema", "protocol_id", "provenance", "initial_stage",
        "feature_schema_revision", "rule_bundles", "stages", "protocol_sha256",
    }
    _require(set(raw) == required_top, "protocol has missing or unsupported fields")
    _require(raw.get("schema") == PROTOCOL_SCHEMA,
             f"protocol schema must be {PROTOCOL_SCHEMA}")
    protocol_id = raw.get("protocol_id")
    _require(isinstance(protocol_id, str) and protocol_id.strip(),
             "protocol_id must be a non-empty string")
    _require(isinstance(raw.get("feature_schema_revision"), str) and
             raw["feature_schema_revision"].strip(),
             "feature_schema_revision must be explicit")
    provenance = raw.get("provenance")
    _require(isinstance(provenance, Mapping), "provenance must be an object")
    _require(set(provenance) == {
        "source_manifest_sha256", "compatibility_policy", "cognitive_or_learning_claims",
    }, "provenance has missing or unsupported fields")
    _require_hash(provenance.get("source_manifest_sha256"), "source_manifest_sha256")
    _require(provenance.get("compatibility_policy") == "exact_context_and_tree_match",
             "compatibility_policy must require exact context and tree matches")
    _require(provenance.get("cognitive_or_learning_claims") == "not_evaluated",
             "protocol provenance must not claim cognitive or learning effectiveness")

    raw_bundles = raw.get("rule_bundles")
    _require(isinstance(raw_bundles, Mapping) and raw_bundles,
             "rule_bundles must be a non-empty object")
    bundles: dict[str, Mapping[str, Any]] = {}
    for bundle_id, entry in raw_bundles.items():
        _require(isinstance(bundle_id, str) and bundle_id.strip(),
                 "rule bundle IDs must be non-empty strings")
        _require(isinstance(entry, Mapping), "rule bundle entry must be an object")
        _require(set(entry) == {"schema", "sha256", "content"},
                 "rule bundle entry has missing or unsupported fields")
        _require(entry.get("schema") == RULE_BUNDLE_SCHEMA,
                 f"rule bundle schema must be {RULE_BUNDLE_SCHEMA}")
        expected = _require_hash(entry.get("sha256"), f"rule bundle {bundle_id} sha256")
        content = entry.get("content")
        _require(isinstance(content, Mapping), "rule bundle content must be an object")
        _require(canonical_sha256(content) == expected,
                 f"rule bundle {bundle_id} digest mismatch: stale or modified rules")
        required_content = {
            "decision_context_hash", "game_tree_hash", "frozen_policy_hash",
            "status", "action_count", "feature_dimensions", "rules",
            "exceptions", "fallback",
        }
        _require(set(content) == required_content,
                 f"rule bundle {bundle_id} content has missing or unsupported fields")
        _require(content.get("status") == "complete",
                 f"rule bundle {bundle_id} must have complete validated status")
        _require(isinstance(content.get("action_count"), int) and
                 not isinstance(content.get("action_count"), bool) and
                 content["action_count"] > 0,
                 f"rule bundle {bundle_id} action_count must be positive")
        _require(isinstance(content.get("feature_dimensions"), int) and
                 not isinstance(content.get("feature_dimensions"), bool) and
                 content["feature_dimensions"] > 0,
                 f"rule bundle {bundle_id} feature_dimensions must be positive")
        _require(isinstance(content.get("exceptions"), list) and
                 not content["exceptions"],
                 f"rule bundle {bundle_id} exceptions are not supported in v1")
        _require(isinstance(content.get("rules"), list) and
                 len(content["rules"]) <= 256,
                 f"rule bundle {bundle_id} rules must be a bounded list")
        fallback = content.get("fallback")
        _require(isinstance(fallback, Mapping), "rule bundle fallback must be an object")
        for key in ("decision_context_hash", "game_tree_hash", "frozen_policy_hash"):
            _require_hash(content.get(key), f"rule bundle {bundle_id} {key}")
        bundles[bundle_id] = entry

    raw_stages = raw.get("stages")
    _require(isinstance(raw_stages, list) and raw_stages,
             "stages must be a non-empty list")
    _require(raw.get("initial_stage") in {
        stage.get("stage_id") for stage in raw_stages if isinstance(stage, Mapping)
    }, "initial_stage is not declared")
    stages: dict[str, Stage] = {}
    context_hashes: set[str] = set()
    tree_hash: str | None = None
    policy_hash: str | None = None
    variant_id: int | None = None
    deck_card_count: int | None = None
    seat_count: int | None = None
    range_hash: str | None = None
    chance_hash: str | None = None

    for raw_stage in raw_stages:
        _require(isinstance(raw_stage, Mapping), "stage must be an object")
        _require(set(raw_stage) == {
            "stage_id", "context", "allowed_features", "rule_bundle_id",
            "action_map", "transitions",
        }, "stage has missing or unsupported fields")
        stage_id = raw_stage.get("stage_id")
        _require(isinstance(stage_id, str) and stage_id.strip(),
                 "stage_id must be a non-empty string")
        _require(stage_id not in stages, "stage_id must be unique")
        context = raw_stage.get("context")
        _require(isinstance(context, Mapping), f"stage {stage_id} context must be an object")
        _require(set(context) == {
            "decision_context_hash", "game_tree_hash", "frozen_policy_hash",
            "ordered_history_hash", "range_provenance_hash", "chance_provenance_hash",
            "variant_id", "deck_card_count", "street_id", "acting_seat",
            "seat_count", "board_card_count", "board_mask", "legal_actions",
            "public_history",
        }, f"stage {stage_id} context has missing or unsupported fields")
        for key in ("decision_context_hash", "game_tree_hash", "frozen_policy_hash",
                    "ordered_history_hash", "range_provenance_hash",
                    "chance_provenance_hash"):
            _require_hash(context.get(key), f"stage {stage_id} context {key}")
        decision_hash = context["decision_context_hash"]
        _require(decision_hash not in context_hashes,
                 f"stage {stage_id} duplicates a decision context hash")
        context_hashes.add(decision_hash)
        stage_variant = context.get("variant_id")
        _require(isinstance(stage_variant, int) and not isinstance(stage_variant, bool) and
                 stage_variant in SUPPORTED_VARIANTS,
                 f"stage {stage_id} variant is unsupported; PLO5/PLO6 remain gated")
        stage_deck = context.get("deck_card_count")
        _require(isinstance(stage_deck, int) and not isinstance(stage_deck, bool) and
                 1 <= stage_deck <= 64,
                 f"stage {stage_id} deck_card_count must be in 1..64")
        stage_seats = context.get("seat_count")
        _require(isinstance(stage_seats, int) and not isinstance(stage_seats, bool) and
                 stage_seats == 2,
                 f"stage {stage_id} must be a heads-up two-player context")
        stage_actor = context.get("acting_seat")
        _require(isinstance(stage_actor, int) and not isinstance(stage_actor, bool) and
                 0 <= stage_actor < stage_seats,
                 f"stage {stage_id} acting_seat is invalid")
        stage_street = context.get("street_id")
        _require(isinstance(stage_street, int) and not isinstance(stage_street, bool) and
                 stage_street >= 0, f"stage {stage_id} street_id must be nonnegative")
        board_count = context.get("board_card_count")
        _require(isinstance(board_count, int) and not isinstance(board_count, bool) and
                 0 <= board_count <= stage_deck,
                 f"stage {stage_id} board_card_count is invalid")
        board_raw = context.get("board_mask")
        try:
            board_mask = (int(board_raw, 0) if isinstance(board_raw, str)
                          else int(board_raw))
        except (TypeError, ValueError) as error:
            raise ProtocolError(f"stage {stage_id} board_mask is malformed") from error
        if isinstance(board_raw, bool):
            raise ProtocolError(f"stage {stage_id} board_mask is malformed")
        _require(0 <= board_mask and board_mask.bit_count() == board_count and
                 (stage_deck == 64 or board_mask >> stage_deck == 0),
                 f"stage {stage_id} board mask does not match deck/card count")
        legal_raw = context.get("legal_actions")
        _require(isinstance(legal_raw, list) and legal_raw and
                 all(isinstance(action, str) and ACTION_RE.fullmatch(action)
                     for action in legal_raw),
                 f"stage {stage_id} legal_actions are invalid")
        _require(len(legal_raw) == len(set(legal_raw)),
                 f"stage {stage_id} legal_actions must be unique")
        legal_actions = tuple(legal_raw)
        history_raw = context.get("public_history")
        _require(isinstance(history_raw, list) and
                 all(isinstance(action, str) and ACTION_RE.fullmatch(action)
                     for action in history_raw),
                 f"stage {stage_id} public_history must be a list of canonical actions")
        if stage_id == raw.get("initial_stage"):
            _require(history_raw == [],
                     "initial_stage public_history must be empty")
        if tree_hash is None:
            tree_hash = context["game_tree_hash"]
            policy_hash = context["frozen_policy_hash"]
            variant_id = stage_variant
            deck_card_count = stage_deck
            seat_count = stage_seats
            range_hash = context["range_provenance_hash"]
            chance_hash = context["chance_provenance_hash"]
        else:
            _require(context["game_tree_hash"] == tree_hash,
                     f"stage {stage_id} mismatched game tree hash")
            _require(context["frozen_policy_hash"] == policy_hash,
                     f"stage {stage_id} mismatched frozen policy hash")
            _require(stage_variant == variant_id, f"stage {stage_id} mismatched variant")
            _require(stage_deck == deck_card_count,
                     f"stage {stage_id} mismatched deck_card_count")
            _require(stage_seats == seat_count,
                     f"stage {stage_id} mismatched seat_count")
            _require(context["range_provenance_hash"] == range_hash,
                     f"stage {stage_id} mismatched range provenance")
            _require(context["chance_provenance_hash"] == chance_hash,
                     f"stage {stage_id} mismatched chance provenance")

        allowed_raw = raw_stage.get("allowed_features")
        _require(isinstance(allowed_raw, list) and allowed_raw,
                 f"stage {stage_id} allowed_features must be a non-empty list")
        allowed = frozenset(
            _validate_feature_name(name, f"stage {stage_id} allowed feature")
            for name in allowed_raw
        )
        _require(len(allowed) == len(allowed_raw),
                 f"stage {stage_id} allowed_features must be unique")

        bundle_id = raw_stage.get("rule_bundle_id")
        _require(isinstance(bundle_id, str) and bundle_id in bundles,
                 f"stage {stage_id} references an unknown rule bundle")
        bundle_entry = bundles[bundle_id]
        bundle_content = bundle_entry["content"]
        _require(bundle_content["decision_context_hash"] == decision_hash and
                 bundle_content["game_tree_hash"] == context["game_tree_hash"] and
                 bundle_content["frozen_policy_hash"] == context["frozen_policy_hash"],
                 f"stage {stage_id} rule bundle context/tree mismatch: stale rules")
        _require(bundle_content["action_count"] == len(legal_actions),
                 f"stage {stage_id} rule bundle action_count mismatch")

        action_map_raw = raw_stage.get("action_map")
        _require(isinstance(action_map_raw, Mapping) and action_map_raw,
                 f"stage {stage_id} action_map must be a non-empty object")
        action_map: dict[str, str] = {}
        for key, descriptor in action_map_raw.items():
            _require(isinstance(key, str) and key.strip(),
                     f"stage {stage_id} action_map keys must be non-empty strings")
            _require(isinstance(descriptor, str) and ACTION_RE.fullmatch(descriptor) and
                     descriptor in legal_actions,
                     f"stage {stage_id} action_map maps to an illegal action descriptor")
            action_map[key] = descriptor
        _require(len(set(action_map.values())) == len(action_map),
                 f"stage {stage_id} action_map must not map two keys to one action")

        rules: list[Rule] = []
        seen_predicates: set[tuple[str, str, float]] = set()
        precedences: set[int] = set()
        for index, raw_rule in enumerate(bundle_content["rules"]):
            _require(isinstance(raw_rule, Mapping) and set(raw_rule) == {
                "precedence", "feature", "operator", "threshold", "action",
            }, f"stage {stage_id} rule {index} has missing or unsupported fields")
            precedence = raw_rule.get("precedence")
            _require(isinstance(precedence, int) and not isinstance(precedence, bool) and
                     precedence >= 0, f"stage {stage_id} rule precedence must be nonnegative")
            _require(precedence not in precedences,
                     f"stage {stage_id} rule precedences must be unique")
            precedences.add(precedence)
            feature = _validate_feature_name(raw_rule.get("feature"),
                                             f"stage {stage_id} rule feature")
            _require(feature in allowed,
                     f"stage {stage_id} rule uses a feature outside allowed_features")
            operator = raw_rule.get("operator")
            _require(operator in OPERATORS,
                     f"stage {stage_id} rule has an unsupported operator")
            threshold = _finite(raw_rule.get("threshold"),
                                f"stage {stage_id} rule threshold")
            _require(abs(threshold) <= 1e12,
                     f"stage {stage_id} rule threshold is out of bounds")
            action_key = raw_rule.get("action")
            _require(isinstance(action_key, str) and action_key in action_map,
                     f"stage {stage_id} rule action is not mapped")
            predicate = (feature, operator, threshold)
            _require(predicate not in seen_predicates,
                     f"stage {stage_id} contains duplicate rule predicates")
            seen_predicates.add(predicate)
            rules.append(Rule(precedence, feature, operator, threshold, action_key))
        rules.sort(key=lambda rule: rule.precedence)
        _require([rule.precedence for rule in rules] == list(range(len(rules))),
                 f"stage {stage_id} rule precedences must be dense from zero")

        fallback = bundle_content["fallback"]
        fallback_kind = fallback.get("kind")
        _require(fallback_kind in {"source_policy", "abstain", "action"},
                 f"stage {stage_id} has an unsupported fallback kind")
        if fallback_kind == "action":
            _require(set(fallback) == {"kind", "action"},
                     f"stage {stage_id} action fallback has invalid fields")
            _require(isinstance(fallback.get("action"), str) and
                     fallback["action"] in action_map,
                     f"stage {stage_id} fallback action is not mapped")
        else:
            _require(set(fallback) == {"kind"},
                     f"stage {stage_id} fallback has invalid fields")

        transitions_raw = raw_stage.get("transitions")
        _require(isinstance(transitions_raw, Mapping) and
                 set(transitions_raw) == set(legal_actions),
                 f"stage {stage_id} transitions must cover exactly legal actions")
        transitions: dict[str, str | None] = {}
        for action_descriptor, target in transitions_raw.items():
            _require(target is None or (isinstance(target, str) and target.strip()),
                     f"stage {stage_id} transition target is invalid")
            transitions[action_descriptor] = target

        stages[stage_id] = Stage(
            stage_id=stage_id, context=context, allowed_features=allowed,
            rule_bundle_id=bundle_id,
            rule_bundle_sha256=bundle_entry["sha256"],
            action_map=action_map, transitions=transitions,
            rules=tuple(rules), fallback=fallback,
            legal_actions=legal_actions,
            action_count=len(legal_actions),
            feature_dimensions=bundle_content["feature_dimensions"],
        )

    for stage_id, stage in stages.items():
        for action_descriptor, target in stage.transitions.items():
            _require(target is None or target in stages,
                     f"stage {stage_id} transitions to unknown stage")
            if target is None:
                continue
            target_stage = stages[target]
            target_history = target_stage.context["public_history"]
            expected_history = list(stage.context["public_history"]) + [action_descriptor]
            _require(target_history == expected_history,
                     f"stage {stage_id} -> {target} public history mismatch")
            current_street = stage.context["street_id"]
            target_street = target_stage.context["street_id"]
            _require(target_street in (current_street, current_street + 1),
                     f"stage {stage_id} -> {target} skips or reverses streets")
            current_board = (int(stage.context["board_mask"], 0)
                             if isinstance(stage.context["board_mask"], str)
                             else int(stage.context["board_mask"]))
            target_board = (int(target_stage.context["board_mask"], 0)
                            if isinstance(target_stage.context["board_mask"], str)
                            else int(target_stage.context["board_mask"]))
            if current_street == target_street:
                _require(target_board == current_board,
                         f"stage {stage_id} -> {target} changes board within a street")
            else:
                _require((target_board & current_board) == current_board,
                         f"stage {stage_id} -> {target} removes or changes board cards")
                _require(target_board.bit_count() >= current_board.bit_count(),
                         f"stage {stage_id} -> {target} removes future deck consistency")

    # Reject cycles and unreachable/orphan stages. Transitions only move forward
    # in public history length, but verify this explicitly.
    visited: set[str] = set()
    active: set[str] = set()

    def visit(stage_id: str) -> None:
        _require(stage_id not in active, "stage transition graph contains a cycle")
        if stage_id in visited:
            return
        active.add(stage_id)
        stage = stages[stage_id]
        for target in stage.transitions.values():
            if target is not None:
                visit(target)
        active.remove(stage_id)
        visited.add(stage_id)

    visit(raw["initial_stage"])
    _require(visited == set(stages),
             "protocol contains unreachable or orphan stages")

    expected_digest = raw.get("protocol_sha256")
    _require_hash(expected_digest, "protocol_sha256")
    unhashed = dict(raw)
    unhashed["protocol_sha256"] = None
    _require(canonical_sha256(unhashed) == expected_digest,
             "protocol digest mismatch: sealed artifact was modified")

    return VerifiedProtocol(
        raw=raw, protocol_sha256=expected_digest, protocol_id=protocol_id,
        initial_stage=raw["initial_stage"], stages=stages,
    )


def resolve_action(protocol: VerifiedProtocol, stage_id: str,
                   features: Mapping[str, Any]) -> Resolution:
    """Resolve one stage deterministically from permitted public/private features."""
    _require(isinstance(protocol, VerifiedProtocol),
             "protocol must be verified before resolution")
    stage = protocol.stages.get(stage_id)
    _require(stage is not None, f"unknown stage: {stage_id}")
    _require(isinstance(features, Mapping), "features must be an object")
    values: dict[str, float] = {}
    for name, raw_value in features.items():
        _validate_feature_name(name, "supplied feature")
        values[name] = _finite(raw_value, f"feature {name}")
    for rule in stage.rules:
        _require(rule.feature in values,
                 f"stage {stage_id} rule requires missing feature {rule.feature}")
        if _match_operator(values[rule.feature], rule.operator, rule.threshold):
            return Resolution(
                stage_id=stage_id, decision="rule",
                action=stage.action_map[rule.action],
                rule_precedence=rule.precedence, matched_rule=rule,
            )
    fallback_kind = stage.fallback["kind"]
    if fallback_kind == "action":
        return Resolution(
            stage_id=stage_id, decision="fallback_action",
            action=stage.action_map[stage.fallback["action"]],
            rule_precedence=None, matched_rule=None,
        )
    if fallback_kind == "source_policy":
        return Resolution(stage_id=stage_id, decision="fallback_source",
                          action=None, rule_precedence=None, matched_rule=None)
    return Resolution(stage_id=stage_id, decision="abstain", action=None,
                      rule_precedence=None, matched_rule=None)


# ---------------------------------------------------------------------------
# Exact two-street oracle
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OracleNode:
    kind: str
    street: int
    history: tuple[str, ...]
    actor: int = -1
    legal: tuple[str, ...] = ()
    children: Mapping[str, OracleNode] | None = None
    contrib: tuple[float, float] = (0.0, 0.0)
    terminal_kind: str | None = None
    folder: int | None = None


def _oracle_terminal(street: int, history: tuple[str, ...],
                     contrib: tuple[float, float], terminal_kind: str,
                     folder: int | None = None) -> OracleNode:
    return OracleNode(kind="terminal", street=street, history=history,
                      contrib=contrib, terminal_kind=terminal_kind, folder=folder)


def _oracle_decision(street: int, history: tuple[str, ...],
                     contrib: tuple[float, float], actor: int,
                     facing_bet: float | None) -> OracleNode:
    size = 1.0 if street == 0 else 2.0
    if facing_bet is None:
        legal = ("check", f"bet:{int(size)}bb")
    else:
        legal = ("fold", "call")
    children: dict[str, OracleNode] = {}
    for action in legal:
        next_history = history + (action,)
        if action == "check":
            if actor == 0:
                children[action] = _oracle_decision(
                    street, next_history, contrib, 1, None)
            else:
                children[action] = _oracle_end_street(street, next_history, contrib)
        elif action.startswith("bet:"):
            updated = list(contrib)
            updated[actor] += size
            children[action] = _oracle_decision(
                street, next_history, tuple(updated), 1 - actor, size)
        elif action == "fold":
            children[action] = _oracle_terminal(
                street, next_history, contrib, "fold", actor)
        elif action == "call":
            _require(facing_bet is not None, "call without facing bet")
            updated = list(contrib)
            updated[actor] += facing_bet
            children[action] = _oracle_end_street(street, next_history, tuple(updated))
        else:
            raise ProtocolError(f"unsupported oracle action: {action}")
    return OracleNode(kind="decision", street=street, history=history,
                      actor=actor, legal=legal, children=children, contrib=contrib)


def _oracle_end_street(street: int, history: tuple[str, ...],
                       contrib: tuple[float, float]) -> OracleNode:
    if street == 0:
        return _oracle_decision(1, history, contrib, 0, None)
    return _oracle_terminal(street, history, contrib, "showdown")


def build_two_street_oracle_tree() -> OracleNode:
    return _oracle_decision(0, (), (1.0, 1.0), 0, None)


def iter_oracle_nodes(tree: OracleNode | None = None):
    root = build_two_street_oracle_tree() if tree is None else tree
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        if node.kind == "decision" and node.children:
            for action in reversed(node.legal):
                stack.append(node.children[action])


def oracle_terminal_payoff(node: OracleNode, deal: tuple[int, int]) -> float:
    _require(node.kind == "terminal", "payoff requires a terminal node")
    if node.terminal_kind == "fold":
        return -node.contrib[0] if node.folder == 0 else node.contrib[1]
    return node.contrib[1] if deal[0] > deal[1] else -node.contrib[0]


def _oracle_info_key(node: OracleNode, card: int) -> tuple[int, int, int, tuple[str, ...]]:
    return (node.actor, int(card), node.street, node.history)


def _policy_distribution(policy: Mapping[Any, Mapping[str, Any]],
                         key: tuple[int, int, int, tuple[str, ...]],
                         legal: tuple[str, ...]) -> dict[str, float]:
    _require(key in policy, f"policy is missing information set {key}")
    raw = policy[key]
    _require(isinstance(raw, Mapping), f"policy row {key} must be an object")
    _require(set(raw) == set(legal), f"policy row {key} does not cover legal actions")
    values = {action: _finite(raw[action], f"policy probability {key}/{action}")
              for action in legal}
    _require(all(0.0 <= value <= 1.0 for value in values.values()),
             f"policy row {key} probabilities must be in [0, 1]")
    _require(abs(sum(values.values()) - 1.0) <= 1e-9,
             f"policy row {key} probabilities must sum to one")
    return values


def default_oracle_policy(tree: OracleNode | None = None) -> dict[Any, dict[str, float]]:
    """Return a deterministic mixed source policy for both seats."""
    root = build_two_street_oracle_tree() if tree is None else tree
    policy: dict[Any, dict[str, float]] = {}
    for node in iter_oracle_nodes(root):
        if node.kind != "decision":
            continue
        for card in range(3):
            key = _oracle_info_key(node, card)
            legal = node.legal
            if legal[0] == "check":
                if node.actor == 0:
                    high_action = 0.25 + 0.25 * card
                else:
                    high_action = 0.20 + 0.20 * (2 - card)
            else:
                if node.actor == 0:
                    high_action = 0.20 + 0.30 * card
                else:
                    high_action = 0.35 + 0.10 * card
            if node.street == 1:
                high_action += 0.05
            high_action = min(0.90, max(0.10, high_action))
            policy[key] = {legal[0]: 1.0 - high_action, legal[1]: high_action}
    return policy


def encode_oracle_policy(policy: Mapping[Any, Mapping[str, float]]) -> dict[str, Any]:
    rows = []
    for key in sorted(policy, key=lambda item: (item[0], item[1], item[2],
                                                tuple(item[3]))):
        seat, card, street, history = key
        rows.append({
            "seat": int(seat), "card": int(card), "street": int(street),
            "history": list(history),
            "probabilities": {action: float(policy[key][action])
                              for action in sorted(policy[key])},
        })
    return {"schema": SOURCE_POLICY_SCHEMA, "rows": rows}


def decode_oracle_policy(document: Any, tree: OracleNode | None = None) -> dict[Any, dict[str, float]]:
    _require(isinstance(document, Mapping) and
             set(document) == {"schema", "rows"} and
             document.get("schema") == SOURCE_POLICY_SCHEMA,
             f"source policy must use {SOURCE_POLICY_SCHEMA}")
    rows = document.get("rows")
    _require(isinstance(rows, list) and rows, "source policy rows must be a non-empty list")
    root = build_two_street_oracle_tree() if tree is None else tree
    expected: dict[Any, tuple[str, ...]] = {}
    for node in iter_oracle_nodes(root):
        if node.kind == "decision":
            for card in range(3):
                expected[_oracle_info_key(node, card)] = node.legal
    policy: dict[Any, dict[str, float]] = {}
    for row in rows:
        _require(isinstance(row, Mapping) and set(row) == {
            "seat", "card", "street", "history", "probabilities",
        }, "source policy row has missing or unsupported fields")
        seat, card, street = row.get("seat"), row.get("card"), row.get("street")
        history = row.get("history")
        _require(isinstance(seat, int) and not isinstance(seat, bool) and
                 isinstance(card, int) and not isinstance(card, bool) and
                 isinstance(street, int) and not isinstance(street, bool) and
                 isinstance(history, list) and
                 all(isinstance(action, str) for action in history),
                 "source policy row identity is malformed")
        key = (seat, card, street, tuple(history))
        _require(key in expected, f"source policy row {key} is not an oracle information set")
        _require(key not in policy, f"source policy repeats information set {key}")
        policy[key] = _policy_distribution({key: row.get("probabilities")},
                                           key, expected[key])
    _require(set(policy) == set(expected),
             "source policy must cover every oracle information set")
    return policy


def _eval_node_value(node: OracleNode, deal: tuple[int, int],
                     policy: Mapping[Any, Mapping[str, float]],
                     memo: dict[tuple[tuple[str, ...], int, int], float]) -> float:
    memo_key = (node.history, node.street, deal[0], deal[1])
    if memo_key in memo:
        return memo[memo_key]
    if node.kind == "terminal":
        value = oracle_terminal_payoff(node, deal)
    else:
        card = deal[node.actor]
        key = _oracle_info_key(node, card)
        probabilities = _policy_distribution(policy, key, node.legal)
        value = 0.0
        for action in node.legal:
            probability = probabilities[action]
            if probability != 0.0:
                value += probability * _eval_node_value(
                    node.children[action], deal, policy, memo)
    memo[memo_key] = value
    return value


def evaluate_policy_root(policy: Mapping[Any, Mapping[str, float]],
                         tree: OracleNode | None = None,
                         deals: Sequence[tuple[int, int]] | None = None) -> float:
    root = build_two_street_oracle_tree() if tree is None else tree
    selected = tuple(ORACLE_DEALS if deals is None else deals)
    _require(selected, "at least one oracle deal is required")
    memo: dict[tuple[tuple[str, ...], int, int], float] = {}
    total = sum(_eval_node_value(root, deal, policy, memo) for deal in selected)
    return total / len(selected)


def policy_sha256(policy: Mapping[Any, Mapping[str, float]]) -> str:
    return canonical_sha256(encode_oracle_policy(policy))


@dataclass
class ReachAnalysis:
    node_reach: dict[tuple[int, tuple[str, ...]], dict[tuple[int, int], float]]
    info_reach: dict[tuple[int, int, int, tuple[str, ...]], float]
    zero_reach_nodes: int
    positive_infosets: int


def analyze_reach(policy: Mapping[Any, Mapping[str, float]],
                  tree: OracleNode | None = None,
                  deals: Sequence[tuple[int, int]] | None = None) -> ReachAnalysis:
    root = build_two_street_oracle_tree() if tree is None else tree
    selected = tuple(ORACLE_DEALS if deals is None else deals)
    _require(selected, "at least one oracle deal is required")
    prior = {deal: 1.0 / len(selected) for deal in selected}
    node_reach: dict[tuple[int, tuple[str, ...]], dict[tuple[int, int], float]] = {}
    info_reach: dict[tuple[int, int, int, tuple[str, ...]], float] = {}
    zero_reach_nodes = 0

    def walk(node: OracleNode, reach: Mapping[tuple[int, int], float]) -> None:
        nonlocal zero_reach_nodes
        key = (node.street, node.history)
        node_reach[key] = dict(reach)
        if node.kind == "terminal":
            return
        total = sum(reach.values())
        if total <= 0.0:
            zero_reach_nodes += 1
        local: dict[int, float] = {}
        for deal, probability in reach.items():
            card = deal[node.actor]
            local[card] = local.get(card, 0.0) + probability
        for card, probability in local.items():
            info_key = (node.actor, card, node.street, node.history)
            info_reach[info_key] = info_reach.get(info_key, 0.0) + probability
        for action in node.legal:
            child = node.children[action]
            child_reach: dict[tuple[int, int], float] = {}
            for deal in selected:
                probability = reach.get(deal, 0.0)
                if probability <= 0.0:
                    child_reach[deal] = 0.0
                    continue
                card = deal[node.actor]
                key_info = _oracle_info_key(node, card)
                action_probability = _policy_distribution(
                    policy, key_info, node.legal)[action]
                child_reach[deal] = probability * action_probability
            walk(child, child_reach)

    walk(root, prior)
    return ReachAnalysis(
        node_reach=node_reach, info_reach=info_reach,
        zero_reach_nodes=zero_reach_nodes,
        positive_infosets=sum(1 for value in info_reach.values() if value > 0.0),
    )


def _range_diagnostics(source_reach: ReachAnalysis, candidate_reach: ReachAnalysis,
                       tree: OracleNode) -> dict[str, Any]:
    drifts: list[dict[str, Any]] = []
    zero_source_to_candidate = 0
    candidate_zero_source_positive = 0
    weighted_sum = 0.0
    weight_total = 0.0
    max_tv = 0.0
    checked = 0
    for node in iter_oracle_nodes(tree):
        if node.kind != "decision":
            continue
        key = (node.street, node.history)
        source_dist = source_reach.node_reach[key]
        candidate_dist = candidate_reach.node_reach[key]
        source_total = sum(source_dist.values())
        candidate_total = sum(candidate_dist.values())
        if source_total <= 0.0:
            if candidate_total <= 0.0:
                zero_source_to_candidate += 1
            else:
                pass
            continue
        if candidate_total <= 0.0:
            candidate_zero_source_positive += 1
            tv = 1.0
        else:
            deals = sorted(set(source_dist) | set(candidate_dist))
            tv = 0.5 * sum(
                abs(source_dist.get(deal, 0.0) / source_total -
                    candidate_dist.get(deal, 0.0) / candidate_total)
                for deal in deals
            )
        checked += 1
        max_tv = max(max_tv, tv)
        weighted_sum += source_total * tv
        weight_total += source_total
        drifts.append({
            "street": node.street, "history": list(node.history),
            "actor": node.actor, "source_reach": source_total,
            "candidate_reach": candidate_total, "total_variation": tv,
        })
    drifts.sort(key=lambda item: (-item["total_variation"], item["street"],
                                  item["history"]))
    return {
        "checked_decision_nodes": checked,
        "zero_reach_nodes_under_source": zero_source_to_candidate,
        "source_positive_candidate_zero_nodes": candidate_zero_source_positive,
        "max_range_total_variation": max_tv,
        "mean_range_total_variation": (weighted_sum / weight_total
                                       if weight_total > 0.0 else 0.0),
        "worst_nodes": drifts[:5],
    }


def _action_values(policy: Mapping[Any, Mapping[str, float]],
                   node: OracleNode, deal: tuple[int, int],
                   memo: dict[tuple[tuple[str, ...], int, int], float]) -> dict[str, float]:
    return {
        action: _eval_node_value(node.children[action], deal, policy, memo)
        for action in node.legal
    }


def _frozen_local_loss_terms(
    source_policy: Mapping[Any, Mapping[str, float]],
    candidate_policy: Mapping[Any, Mapping[str, float]],
    tree: OracleNode,
    source_reach: ReachAnalysis,
    deals: Sequence[tuple[int, int]] | None = None,
) -> dict[str, Any]:
    selected = tuple(ORACLE_DEALS if deals is None else deals)
    memo: dict[tuple[tuple[str, ...], int, int], float] = {}
    total_loss = 0.0
    weighted_terms = 0
    term_details: list[dict[str, Any]] = []
    for node in iter_oracle_nodes(tree):
        if node.kind != "decision" or node.actor != 0:
            continue
        for card in range(3):
            info_key = (0, card, node.street, node.history)
            reach_weight = source_reach.info_reach.get(info_key, 0.0)
            if reach_weight <= 0.0:
                continue
            consistent = [deal for deal in selected if deal[0] == card]
            weights = {deal: source_reach.node_reach[(node.street, node.history)].get(deal, 0.0)
                       for deal in consistent}
            weight_sum = sum(weights.values())
            if weight_sum <= 0.0:
                continue
            q_values = {action: 0.0 for action in node.legal}
            for deal in consistent:
                if weights[deal] <= 0.0:
                    continue
                values = _action_values(source_policy, node, deal, memo)
                for action in node.legal:
                    q_values[action] += weights[deal] / weight_sum * values[action]
            source_row = _policy_distribution(source_policy, info_key, node.legal)
            candidate_row = _policy_distribution(candidate_policy, info_key, node.legal)
            source_value = sum(source_row[action] * q_values[action]
                               for action in node.legal)
            candidate_value = sum(candidate_row[action] * q_values[action]
                                  for action in node.legal)
            # Frozen-continuation local loss relative to the source policy.
            local_loss = source_value - candidate_value
            total_loss += reach_weight * local_loss
            weighted_terms += 1
            if len(term_details) < 8 or abs(local_loss) > 1e-12:
                term_details.append({
                    "street": node.street, "history": list(node.history),
                    "card": card, "reach_weight": reach_weight,
                    "local_loss": local_loss,
                    "best_action": max(q_values, key=lambda action: (q_values[action], action)),
                })
    return {
        "frozen_local_loss_sum": total_loss,
        "weighted_infoset_terms": weighted_terms,
        "terms": term_details[:8],
    }


# ---------------------------------------------------------------------------
# Protocol fixture construction and evaluation
# ---------------------------------------------------------------------------

def _context_hashes(seed: str) -> dict[str, str]:
    def digest(label: str) -> str:
        return "sha256:" + hashlib.sha256(f"{seed}:{label}".encode()).hexdigest()
    return {
        "decision_context_hash": digest("decision"),
        "game_tree_hash": digest("tree"),
        "frozen_policy_hash": digest("policy"),
        "ordered_history_hash": digest("history"),
        "range_provenance_hash": digest("range"),
        "chance_provenance_hash": digest("chance"),
    }


def _stage_id_for(actor: int, street: int, history: tuple[str, ...]) -> str:
    token = "_".join(history) if history else "root"
    return f"seat{actor}_s{street}_{token}"


def _rule_action_key(descriptor: str) -> str:
    if descriptor.startswith("bet:"):
        return "bet"
    return descriptor


def build_oracle_protocol(
    protocol_id: str = "two-street-protocol-v1",
    rules_by_stage: Mapping[tuple[int, int, tuple[str, ...]], Sequence[Mapping[str, Any]]] | None = None,
    fallbacks_by_stage: Mapping[tuple[int, int, tuple[str, ...]], Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a sealed protocol whose stages match the exact two-street oracle."""
    tree = build_two_street_oracle_tree()
    rules_map = rules_by_stage or {}
    fallbacks_map = fallbacks_by_stage or {}
    shared_hashes = _context_hashes("two-street-oracle")
    stages = []
    bundles = {}
    for node in iter_oracle_nodes(tree):
        if node.kind != "decision":
            continue
        key = (node.actor, node.street, node.history)
        stage_id = _stage_id_for(*key)
        local_hashes = _context_hashes(f"two-street-oracle:{key}")
        hashes = dict(shared_hashes)
        hashes["decision_context_hash"] = local_hashes["decision_context_hash"]
        hashes["ordered_history_hash"] = local_hashes["ordered_history_hash"]
        action_map = {_rule_action_key(action): action for action in node.legal}
        # 0 is used by the identity abstraction in other domains; in this
        # research oracle 0 means generic/HU and 4 means PLO4.
        context = {
            "decision_context_hash": hashes["decision_context_hash"],
            "game_tree_hash": hashes["game_tree_hash"],
            "frozen_policy_hash": hashes["frozen_policy_hash"],
            "ordered_history_hash": hashes["ordered_history_hash"],
            "range_provenance_hash": hashes["range_provenance_hash"],
            "chance_provenance_hash": hashes["chance_provenance_hash"],
            "variant_id": 0,
            "deck_card_count": 3,
            "street_id": node.street,
            "acting_seat": node.actor,
            "seat_count": 2,
            "board_card_count": 0,
            "board_mask": "0x0",
            "legal_actions": list(node.legal),
            "public_history": list(node.history),
        }
        rules = []
        for index, raw_rule in enumerate(rules_map.get(key, ())):
            rule = dict(raw_rule)
            rule["precedence"] = index
            rules.append(rule)
        fallback = dict(fallbacks_map.get(key, {"kind": "source_policy"}))
        content = {
            "decision_context_hash": hashes["decision_context_hash"],
            "game_tree_hash": hashes["game_tree_hash"],
            "frozen_policy_hash": hashes["frozen_policy_hash"],
            "status": "complete",
            "action_count": len(node.legal),
            "feature_dimensions": len(ALLOWED_FEATURES),
            "rules": rules,
            "exceptions": [],
            "fallback": fallback,
        }
        bundle_id = f"bundle-{stage_id}"
        entry = {
            "schema": RULE_BUNDLE_SCHEMA,
            "sha256": canonical_sha256(content),
            "content": content,
        }
        bundles[bundle_id] = entry
        transitions = {}
        for action in node.legal:
            child = node.children[action]
            transitions[action] = (
                None if child.kind == "terminal"
                else _stage_id_for(child.actor, child.street, child.history)
            )
        stages.append({
            "stage_id": stage_id,
            "context": context,
            "allowed_features": sorted(ALLOWED_FEATURES),
            "rule_bundle_id": bundle_id,
            "action_map": action_map,
            "transitions": transitions,
        })
    raw = {
        "schema": PROTOCOL_SCHEMA,
        "protocol_id": protocol_id,
        "provenance": {
            "source_manifest_sha256": _context_hashes("two-street-oracle:manifest")["decision_context_hash"],
            "compatibility_policy": "exact_context_and_tree_match",
            "cognitive_or_learning_claims": "not_evaluated",
        },
        "initial_stage": _stage_id_for(0, 0, ()),
        "feature_schema_revision": "two-street-oracle-features/v1",
        "rule_bundles": bundles,
        "stages": stages,
        "protocol_sha256": None,
    }
    return seal_protocol(raw)


def _oracle_features(node: OracleNode, card: int) -> dict[str, float]:
    return {
        "public.street": float(node.street),
        "public.acting_seat": float(node.actor),
        "public.pot_bb": float(node.contrib[0] + node.contrib[1]),
        "public.history_length": float(len(node.history)),
        "public.board_card_count": 0.0,
        "private.rank_bucket": float(card),
    }


def _stage_index(protocol: VerifiedProtocol) -> dict[tuple[int, int, tuple[str, ...]], Stage]:
    result: dict[tuple[int, int, tuple[str, ...]], Stage] = {}
    for stage in protocol.stages.values():
        context = stage.context
        key = (int(context["acting_seat"]), int(context["street_id"]),
               tuple(context["public_history"]))
        if key in result:
            raise ProtocolError(f"protocol repeats oracle decision context {key}")
        result[key] = stage
    return result


def _build_candidate_policy(
    protocol: VerifiedProtocol,
    source_policy: Mapping[Any, Mapping[str, float]],
    tree: OracleNode,
    max_street: int | None = None,
    min_street: int | None = None,
) -> tuple[dict[Any, dict[str, float]], dict[str, Any]]:
    stage_by_key = _stage_index(protocol)
    expected_keys = set()
    for node in iter_oracle_nodes(tree):
        if node.kind == "decision":
            expected_keys.add((node.actor, node.street, node.history))
    if set(stage_by_key) != expected_keys:
        missing = sorted(expected_keys - set(stage_by_key))
        extra = sorted(set(stage_by_key) - expected_keys)
        raise ProtocolError(
            "protocol stages must exactly match the declared oracle decision "
            f"contexts (missing={missing[:2]}, extra={extra[:2]})")
    candidate: dict[Any, dict[str, float]] = {}
    counts = {"rule": 0, "fallback_source": 0, "fallback_action": 0, "abstain": 0}
    abstain_infosets: list[list[Any]] = []
    for node in iter_oracle_nodes(tree):
        if node.kind != "decision":
            continue
        stage = stage_by_key[(node.actor, node.street, node.history)]
        if stage.legal_actions != node.legal:
            raise ProtocolError("stage legal actions differ from the oracle context")
        allow_override = (
            (max_street is None or node.street <= max_street)
            and (min_street is None or node.street >= min_street)
        )
        if node.actor == 1:
            # The opponent is fixed to the frozen source policy.
            for card in range(3):
                key = _oracle_info_key(node, card)
                candidate[key] = dict(_policy_distribution(source_policy, key, node.legal))
            counts["fallback_source"] += 3
            continue
        for card in range(3):
            key = _oracle_info_key(node, card)
            if not allow_override:
                resolution = Resolution(stage.stage_id, "fallback_source", None, None, None)
            else:
                resolution = resolve_action(protocol, stage.stage_id,
                                            _oracle_features(node, card))
            if resolution.decision == "rule":
                candidate[key] = {action: float(action == resolution.action)
                                  for action in node.legal}
                counts["rule"] += 1
            elif resolution.decision == "fallback_action":
                candidate[key] = {action: float(action == resolution.action)
                                  for action in node.legal}
                counts["fallback_action"] += 1
            elif resolution.decision == "fallback_source":
                candidate[key] = dict(_policy_distribution(source_policy, key, node.legal))
                counts["fallback_source"] += 1
            else:
                counts["abstain"] += 1
                abstain_infosets.append([node.street, list(node.history), card])
    return candidate, {"decision_counts": counts,
                       "abstain_infosets": abstain_infosets}


def _complexity(protocol: VerifiedProtocol, max_street: int | None = None,
                min_street: int | None = None) -> dict[str, int]:
    rules = predicates = fallback_action = fallback_source = abstain = 0
    stages = len(protocol.stages)
    action_map_entries = 0
    for stage in protocol.stages.values():
        street = int(stage.context["street_id"])
        if ((max_street is not None and street > max_street)
                or (min_street is not None and street < min_street)):
            fallback_source += 1
            action_map_entries += len(stage.action_map)
            continue
        rules += len(stage.rules)
        predicates += len(stage.rules)
        action_map_entries += len(stage.action_map)
        kind = stage.fallback["kind"]
        if kind == "action":
            fallback_action += 1
        elif kind == "abstain":
            abstain += 1
        else:
            fallback_source += 1
    return {
        "stages": stages,
        "rules": rules,
        "predicates": predicates,
        "exceptions": 0,
        "fallback_source_stages": fallback_source,
        "fallback_action_stages": fallback_action,
        "abstain_stages": abstain,
        "action_map_entries": action_map_entries,
        "total_rule_units": rules + predicates,
    }


def _evaluate_variant(protocol: VerifiedProtocol,
                      source_policy: Mapping[Any, Mapping[str, float]],
                      tree: OracleNode,
                      source_reach: ReachAnalysis,
                      source_root: float,
                      max_street: int | None,
                      min_street: int | None = None) -> dict[str, Any]:
    candidate_policy, resolution_info = _build_candidate_policy(
        protocol, source_policy, tree, max_street=max_street,
        min_street=min_street)
    counts = resolution_info["decision_counts"]
    complete = counts["abstain"] == 0
    positive_hero: set[Any] = set()
    for info_key, reach in source_reach.info_reach.items():
        if info_key[0] == 0 and reach > 0.0:
            positive_hero.add(info_key)
    abstain_positive = 0
    for entry in resolution_info["abstain_infosets"]:
        street, history, card = entry
        if (0, card, street, tuple(history)) in positive_hero:
            abstain_positive += 1
    total_positive = len(positive_hero)
    coverage = 1.0 if total_positive == 0 else (
        (total_positive - abstain_positive) / total_positive)
    complexity = _complexity(protocol, max_street, min_street)
    if not complete:
        return {
            "complete": False,
            "root_ev": None,
            "root_loss_vs_source": None,
            "coverage_of_positive_reach_hero_infosets": coverage,
            "decision_counts": counts,
            "abstain_infosets": resolution_info["abstain_infosets"],
            "complexity": complexity,
            "reach": None,
            "naive_frozen_local_loss": None,
        }
    composed_root = evaluate_policy_root(candidate_policy, tree)
    candidate_reach = analyze_reach(candidate_policy, tree)
    range_diag = _range_diagnostics(source_reach, candidate_reach, tree)
    local = _frozen_local_loss_terms(source_policy, candidate_policy, tree,
                                     source_reach)
    root_loss = source_root - composed_root
    mismatch = root_loss - local["frozen_local_loss_sum"]
    return {
        "complete": True,
        "root_ev": composed_root,
        "root_loss_vs_source": root_loss,
        "coverage_of_positive_reach_hero_infosets": coverage,
        "decision_counts": counts,
        "abstain_infosets": [],
        "complexity": complexity,
        "reach": {
            "opponent_policy": "fixed_source_policy",
            "positive_infosets": candidate_reach.positive_infosets,
            "zero_reach_decision_nodes": candidate_reach.zero_reach_nodes,
            **range_diag,
        },
        "naive_frozen_local_loss": {
            **local,
            "root_loss_minus_naive_sum": mismatch,
            "counterexample_detected": abs(mismatch) > 1e-9,
        },
    }


def plo4_bounded_status() -> dict[str, Any]:
    """Return the explicit unsupported status for a PLO4 two-street context."""
    board = (1 << 0) | (1 << 13) | (1 << 26) | (1 << 39)
    hashes = _context_hashes("plo4-two-street-unsupported")
    return {
        "status": "unsupported",
        "reason": (
            "this offline module has no independently evaluated two-street PLO4 "
            "root-policy traversal; the exact oracle is a three-rank abstract "
            "two-street game, not a PLO4 betting engine"
        ),
        "context": {
            "variant_id": 4,
            "deck_card_count": 52,
            "street_id": 2,
            "acting_seat": 0,
            "seat_count": 2,
            "board_card_count": 4,
            "board_mask": f"0x{board:016x}",
            "legal_actions": ["check", "bet:2bb"],
            "decision_context_hash": hashes["decision_context_hash"],
            "game_tree_hash": hashes["game_tree_hash"],
            "frozen_policy_hash": hashes["frozen_policy_hash"],
            "ordered_history_hash": hashes["ordered_history_hash"],
            "range_provenance_hash": hashes["range_provenance_hash"],
            "chance_provenance_hash": hashes["chance_provenance_hash"],
        },
        "missing_inputs": [
            "hash-bound turn-root PLO4 tree and frozen-policy artifacts",
            "legal river-card chance manifest conditioned on board and both private hands",
            "joint private-hand compatibility and chance normalization adapter",
            "policy-dependent reach propagation across turn and river decisions",
            "independent two-street PLO4 root traversal and best-response evaluator",
        ],
        "independent_evaluation": {
            "status": "unsupported",
            "reason": "no independent two-street PLO4 root best-response adapter is bound",
        },
        "reach_diagnostics": {
            "status": "unsupported",
            "reason": "exact joint card conditioning and reach are not available for this lane",
        },
        "numeric_claims": [],
    }


def evaluate_protocol(protocol: VerifiedProtocol,
                      source_policy: Mapping[Any, Mapping[str, float]]) -> dict[str, Any]:
    tree = build_two_street_oracle_tree()
    source_reach = analyze_reach(source_policy, tree)
    source_root = evaluate_policy_root(source_policy, tree)
    composed = _evaluate_variant(protocol, source_policy, tree, source_reach,
                                 source_root, max_street=None)
    variants = [
        ("reference", -1, "all stages fall back to the frozen source policy"),
        ("first_street_only", 0, "simplify street 0 only; later streets use source policy"),
        ("second_street_only", None, "simplify street 1 only; earlier streets use source policy"),
        ("all_supported_streets", None, "all declared protocol stages"),
    ]
    ablations = []
    for name, max_street, description in variants:
        result = _evaluate_variant(
            protocol, source_policy, tree, source_reach, source_root,
            max_street=max_street,
            min_street=1 if name == "second_street_only" else None,
        )
        variant_descriptor = {"protocol_sha256": protocol.protocol_sha256,
                              "max_street": max_street,
                              "name": name}
        if name == "second_street_only":
            variant_descriptor["min_street"] = 1
        ablations.append({
            "name": name,
            "description": description,
            "variant_sha256": canonical_sha256(variant_descriptor),
            **result,
        })
    report = {
        "schema": EVALUATION_SCHEMA,
        "protocol_id": protocol.protocol_id,
        "protocol_sha256": protocol.protocol_sha256,
        "source_policy_sha256": policy_sha256(source_policy),
        "game": {
            "schema": TWO_STREET_ORACLE_SCHEMA,
            "description": "abstract three-rank heads-up two-street oracle",
            "ranks": 3,
            "deals": len(ORACLE_DEALS),
            "streets": 2,
            "ante_bb": 1,
            "bet_sizes_bb": [1, 2],
            "prior": "uniform_over_ordered_distinct_rank_pairs",
            "not_a_poker_variant": True,
        },
        "source_root_ev": source_root,
        "composed": composed,
        "ablations": ablations,
        "plo4_bounded": plo4_bounded_status(),
        "limitations": [
            "the exact oracle is an abstract three-rank two-street game, not NLHE or PLO4",
            "frozen local losses are not additive across streets or reach changes",
            "PLO4 two-street root evaluation is explicitly unsupported in this module",
            "no cognitive, learning or population effectiveness is evaluated",
        ],
    }
    return report


def _candidate_rule_specs() -> list[tuple[str, dict[tuple[int, int, tuple[str, ...]], list[dict[str, Any]]]]]:
    tree = build_two_street_oracle_tree()
    hero_nodes = [node for node in iter_oracle_nodes(tree)
                  if node.kind == "decision" and node.actor == 0]
    # Deterministic order: street, history length, history, matching stage order.
    hero_nodes.sort(key=lambda node: (node.street, len(node.history),
                                      node.history))
    specs: list[tuple[str, dict[tuple[int, int, tuple[str, ...]], list[dict[str, Any]]]]] = []
    for count in (0, 1, 2, 4, len(hero_nodes)):
        rules: dict[tuple[int, int, tuple[str, ...]], list[dict[str, Any]]] = {}
        for node in hero_nodes[:count]:
            if node.legal[0] == "check":
                action_key = "bet"
                feature = "private.rank_bucket"
                operator = "ge"
                threshold = 2
            else:
                action_key = "call"
                feature = "private.rank_bucket"
                operator = "ge"
                threshold = 1
            rules[(node.actor, node.street, node.history)] = [{
                "feature": feature, "operator": operator,
                "threshold": threshold, "action": action_key,
            }]
        specs.append((f"rules-{count}", rules))
    return specs


def _loss_on_deals(protocol: VerifiedProtocol,
                   source_policy: Mapping[Any, Mapping[str, float]],
                   tree: OracleNode,
                   deals: Sequence[tuple[int, int]],
                   max_street: int | None = None) -> dict[str, Any]:
    candidate_policy, info = _build_candidate_policy(
        protocol, source_policy, tree, max_street=max_street)
    if info["decision_counts"]["abstain"]:
        return {"complete": False, "root_ev": None, "root_loss_vs_source": None}
    source_root = evaluate_policy_root(source_policy, tree, deals)
    candidate_root = evaluate_policy_root(candidate_policy, tree, deals)
    return {
        "complete": True,
        "root_ev": candidate_root,
        "root_loss_vs_source": source_root - candidate_root,
    }


def build_pareto_report() -> dict[str, Any]:
    """Build a bounded complexity/EV Pareto report with a held-out split."""
    tree = build_two_street_oracle_tree()
    source_policy = default_oracle_policy(tree)
    train_deals = list(ORACLE_DEALS[:4])
    heldout_deals = list(ORACLE_DEALS[4:])
    candidates = []
    for candidate_id, rule_map in _candidate_rule_specs():
        raw = build_oracle_protocol(protocol_id=f"pareto-{candidate_id}",
                                    rules_by_stage=rule_map)
        protocol = verify_protocol(raw)
        full = _evaluate_variant(
            protocol, source_policy, tree, analyze_reach(source_policy, tree),
            evaluate_policy_root(source_policy, tree), max_street=None)
        train = _loss_on_deals(protocol, source_policy, tree, train_deals)
        heldout = _loss_on_deals(protocol, source_policy, tree, heldout_deals)
        candidates.append({
            "candidate_id": candidate_id,
            "protocol_sha256": protocol.protocol_sha256,
            "complexity": full["complexity"],
            "complete": full["complete"],
            "full_root_loss_vs_source": full["root_loss_vs_source"],
            "full_root_ev": full["root_ev"],
            "train_root_loss_vs_source": train["root_loss_vs_source"],
            "heldout_root_loss_vs_source": heldout["root_loss_vs_source"],
            "decision_counts": full["decision_counts"],
            "reach": full["reach"],
        })
    # Pareto frontier minimizing complexity and full root loss.
    frontier = []
    best_loss = math.inf
    for candidate in sorted(candidates, key=lambda item: (
            item["complexity"]["total_rule_units"], item["candidate_id"])):
        loss = candidate["full_root_loss_vs_source"]
        if loss is None:
            continue
        if loss < best_loss - 1e-12:
            frontier.append(candidate["candidate_id"])
            best_loss = loss
    report = {
        "schema": PARETO_SCHEMA,
        "source_policy_sha256": policy_sha256(source_policy),
        "split": {
            "method": "deterministic_ordered_deal_holdout",
            "train_deals": [list(deal) for deal in train_deals],
            "heldout_deals": [list(deal) for deal in heldout_deals],
            "leakage_control": "holdout deals are excluded from train metrics and reported separately",
        },
        "candidates": candidates,
        "pareto_frontier_candidate_ids": frontier,
        "plo4_bounded": plo4_bounded_status(),
        "manifest": {
            "schema": "pe-strategy-protocol-pareto-manifest/v1",
            "source_manifest_sha256": _context_hashes("two-street-oracle:manifest")["decision_context_hash"],
            "candidate_protocol_sha256": [item["protocol_sha256"] for item in candidates],
            "heldout_deals": [list(deal) for deal in heldout_deals],
            "generated_by": "offline_research_only",
        },
        "limitations": [
            "abstract three-rank oracle, not NLHE or PLO4",
            "finite fixture results are not population or learning evidence",
            "PLO4 two-street root evaluation remains explicitly unsupported",
        ],
    }
    report["report_sha256"] = None
    report["report_sha256"] = canonical_sha256(report)
    return report


def verify_pareto_report(report: Any) -> None:
    _require(isinstance(report, Mapping), "Pareto report must be an object")
    _require(report.get("schema") == PARETO_SCHEMA,
             f"Pareto report schema must be {PARETO_SCHEMA}")
    expected = report.get("report_sha256")
    _require_hash(expected, "report_sha256")
    unhashed = dict(report)
    unhashed["report_sha256"] = None
    _require(canonical_sha256(unhashed) == expected,
             "Pareto report digest mismatch")
    split = report.get("split")
    _require(isinstance(split, Mapping), "Pareto split is missing")
    train = split.get("train_deals")
    heldout = split.get("heldout_deals")
    _require(isinstance(train, list) and isinstance(heldout, list) and
             train and heldout, "Pareto split must contain train and heldout deals")
    _require(not (set(map(tuple, train)) & set(map(tuple, heldout))),
             "Pareto train and heldout deals overlap")
    _require(set(map(tuple, train)) | set(map(tuple, heldout)) == set(ORACLE_DEALS),
             "Pareto split must cover every declared deal once")
    plo4 = report.get("plo4_bounded")
    _require(isinstance(plo4, Mapping) and plo4.get("status") == "unsupported",
             "Pareto report must preserve the PLO4 unsupported status")
    _require(isinstance(report.get("candidates"), list) and report["candidates"],
             "Pareto report must contain candidates")
