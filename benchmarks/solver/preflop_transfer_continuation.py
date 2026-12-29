"""Exact bounded continuation evaluation for synthetic frozen transfer fixtures.

Each weighted deal supplies a public-action tree with private information sets.
Utilities are terminal chip EV for the focal player. This evaluator does not
construct poker trees or certify a solver's continuation policy.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any


class ContinuationError(ValueError):
    pass


def rational(value: Any) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Fraction)):
        raise ContinuationError("expected a finite rational number")
    try:
        return Fraction(str(value)) if not isinstance(value, Fraction) else value
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        raise ContinuationError("expected a finite rational number") from exc


def distribution(row: Any, actions: set[str]) -> dict[str, Fraction]:
    if not isinstance(row, dict) or set(row) != actions:
        raise ContinuationError("policy actions do not match the information set")
    result = {action: rational(value) for action, value in row.items()}
    if any(value < 0 for value in result.values()) or sum(result.values()) != 1:
        raise ContinuationError("policy probabilities must be nonnegative and sum to one")
    return result


def assess_continuation_transfer(
    deals: list[dict[str, Any]], native: dict[str, dict[str, Any]],
    source: dict[str, dict[str, Any]], mappings: dict[str, dict[str, Any]],
    *, focal_player: int, max_nodes: int = 10000,
) -> dict[str, Any]:
    """Evaluate native and explicitly mapped policies in the same target game.

    Mappings are keyed by target information set. Each names a source policy
    row and maps every source action to a legal target action. Unmapped focal
    decisions encountered with positive probability reject the assessment.
    """
    if (not isinstance(deals, list) or not deals or isinstance(max_nodes, bool)
            or not isinstance(max_nodes, int) or max_nodes <= 0
            or isinstance(focal_player, bool) or not isinstance(focal_player, int)
            or focal_player < 0):
        raise ContinuationError("invalid deals, focal player, or node budget")
    if not all(isinstance(value, dict) for value in (native, source, mappings)):
        raise ContinuationError("policies and mappings must be dictionaries")

    # Validate information-set consistency and perfect recall across all deals,
    # including zero-probability branches. Count nodes before evaluating policies.
    infos: dict[str, tuple[int, set[str], tuple]] = {}
    node_count = 0
    weighted_roots = []
    for deal in deals:
        if not isinstance(deal, dict) or "root" not in deal:
            raise ContinuationError("malformed deal")
        weight = rational(deal.get("weight"))
        if weight < 0:
            raise ContinuationError("negative deal weight")
        weighted_roots.append((weight, deal["root"]))
        pending = [(deal["root"], {}, 0)]
        while pending:
            node, recall, depth = pending.pop()
            node_count += 1
            if node_count > max_nodes or depth > 200:
                raise ContinuationError("target tree exceeds node or depth budget")
            if not isinstance(node, dict):
                raise ContinuationError("malformed target node")
            if "utility" in node:
                if set(node) != {"utility"}:
                    raise ContinuationError("terminal node has decision fields")
                rational(node["utility"])
                continue
            player, info, branches = node.get("player"), node.get("info"), node.get("actions")
            if (isinstance(player, bool) or not isinstance(player, int) or player < 0
                    or not isinstance(info, str) or not info or not isinstance(branches, dict)
                    or not branches or any(not isinstance(a, str) or not a for a in branches)):
                raise ContinuationError("malformed decision node")
            signature = (player, set(branches), recall.get(player, ()))
            if info in infos and infos[info] != signature:
                raise ContinuationError("inconsistent information set or imperfect recall")
            infos[info] = signature
            for action, child in branches.items():
                next_recall = dict(recall)
                next_recall[player] = (*recall.get(player, ()), (info, action))
                pending.append((child, next_recall, depth + 1))

    total_weight = sum(weight for weight, _ in weighted_roots)
    if total_weight <= 0:
        raise ContinuationError("deal weights must have positive total mass")
    translated: dict[str, dict[str, Fraction]] = {}
    for info, mapping in mappings.items():
        if info not in infos or infos[info][0] != focal_player or not isinstance(mapping, dict):
            raise ContinuationError("mapping must name a focal target information set")
        source_info, actions = mapping.get("source_info"), mapping.get("actions")
        if not isinstance(source_info, str) or source_info not in source or not isinstance(actions, dict):
            raise ContinuationError("mapping has no source policy or action translation")
        source_row = source[source_info]
        if not isinstance(source_row, dict) or set(actions) != set(source_row):
            raise ContinuationError("translation must cover every source action")
        probabilities = distribution(source_row, set(actions))
        target_actions = infos[info][1]
        row = dict.fromkeys(target_actions, Fraction(0))
        for action, probability in probabilities.items():
            target = actions[action]
            if not isinstance(target, str) or target not in target_actions:
                raise ContinuationError("translation references an illegal target action")
            row[target] += probability
        translated[info] = row

    def value(node: dict[str, Any], transfer: bool) -> Fraction:
        if "utility" in node:
            return rational(node["utility"])
        info, player, branches = node["info"], node["player"], node["actions"]
        if transfer and player == focal_player:
            if info not in translated:
                raise ContinuationError(f"missing continuation mapping for {info}")
            probabilities = translated[info]
        else:
            if info not in native:
                raise ContinuationError(f"missing frozen policy for {info}")
            probabilities = distribution(native[info], set(branches))
        return sum((p * value(branches[action], transfer)
                    for action, p in probabilities.items() if p), Fraction(0))

    def expected(transfer: bool) -> Fraction:
        return sum((weight * value(root, transfer) for weight, root in weighted_roots if weight),
                   Fraction(0)) / total_weight

    native_value, transfer_value = expected(False), expected(True)
    return {
        "schema": "pe-preflop-transfer-continuation/v1",
        "native_value": str(native_value), "transfer_value": str(transfer_value),
        "native_minus_transfer": str(native_value - transfer_value),
        "target_deal_weight": str(total_weight), "validated_nodes": node_count,
        "scope": "declared finite target tree and frozen opponents",
        "global_exploitability_claim": False,
    }
