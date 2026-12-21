#!/usr/bin/env python3
"""Run explicit cross-context transfer on solver-resolved PLO4 profile rows.

This offline research adapter for issue #555 connects
`cross_context_transfer.py` to real rows exported by
`solver_profile_rows.py` for the declared v1, v2 and v3 PLO4 profile fixtures.
A versioned plan names source profile/node and target profile/node pairs in the
same fixture or across fixtures, covering both acting seats and distinct
bet/raise size branches, plus an explicit, hash-bound integer action mapping
per pair.

For every pair the adapter runs the solver-profile export, converts the
selected real decision-node rows to the transfer row contract, derives a
deterministic typed candidate from source-row made-category EVs, and runs the
existing transfer evaluator. It adds no solver engine, runtime dependency or
population claim.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from candidate_replay import CandidateError, evaluate_candidate
from cross_context_transfer import (
    FIXTURE_SCHEMA as TRANSFER_FIXTURE_SCHEMA,
)
from cross_context_transfer import (
    TransferError,
    canonical_action_mapping_hash,
    evaluate_cross_context_fixture,
)
from solver_profile_rows import (
    DEFAULT_PLO4_VARIANT_ID,
    evaluate_solver_profile_rows,
)
from solver_profile_rows import (
    REPORT_SCHEMA as ROWS_REPORT_SCHEMA,
)
from solver_profiles import SolverProfileError

PLAN_SCHEMA = "pe-strategy-generalization-solver-transfer-plan/v1"
REPORT_SCHEMA = "pe-strategy-generalization-solver-transfer-report/v1"
DEFAULT_TIMEOUT_SECONDS = 120
REQUIRED_FEATURE = "made_hand_score"
_SOURCE_CLAIM_KEYS = (
    "coverage",
    "mean_local_regret_when_covered",
    "signed_ev_delta_vs_source_when_covered",
    "mean_total_variation_vs_source_when_covered",
)
_PLAN_FIELDS = {"schema", "allowed_features", "fixtures", "pairs"}
_FIXTURE_REF_FIELDS = {"fixture_id", "path"}
_PAIR_FIELDS = {
    "pair_id", "fixture", "source_profile", "source_node",
    "target_profile", "target_node", "mapping_id", "action_mapping",
    "action_mapping_hash",
}
_CROSS_PAIR_FIELDS = {
    "pair_id", "source_fixture", "source_profile", "source_node",
    "target_fixture", "target_profile", "target_node", "mapping_id",
    "action_mapping", "action_mapping_hash",
}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise TransferError(message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _strip_sha256(value: Any, label: str) -> str:
    _require(isinstance(value, str) and value.startswith("sha256:") and
             len(value) == 71 and
             all(char in "0123456789abcdef" for char in value[7:]),
             f"{label} must be sha256: followed by 64 lowercase hex characters")
    return value[7:]


def _mapping_hash(value: Any) -> str:
    _require(isinstance(value, str) and value.startswith("sha256:") and
             len(value) == 71 and
             all(char in "0123456789abcdef" for char in value[7:]),
             "action_mapping_hash must be sha256: followed by 64 lowercase "
             "hex characters")
    return value


def validate_transfer_plan(plan: Any) -> dict[str, Any]:
    """Validate the versioned solver-profile transfer plan."""
    _require(isinstance(plan, dict) and set(plan) == _PLAN_FIELDS,
             "transfer plan has missing or unsupported fields")
    _require(plan.get("schema") == PLAN_SCHEMA,
             f"transfer plan schema must be {PLAN_SCHEMA}")
    allowed = plan.get("allowed_features")
    _require(isinstance(allowed, list) and allowed and
             all(isinstance(item, str) and item.strip() for item in allowed) and
             len(allowed) == len(set(allowed)),
             "allowed_features must contain unique non-empty strings")
    _require(REQUIRED_FEATURE in allowed,
             f"allowed_features must include {REQUIRED_FEATURE}")
    raw_fixtures = plan.get("fixtures")
    _require(isinstance(raw_fixtures, list) and raw_fixtures,
             "fixtures must be a non-empty list")
    fixtures: dict[str, str] = {}
    for index, entry in enumerate(raw_fixtures):
        _require(isinstance(entry, dict) and
                 set(entry) == _FIXTURE_REF_FIELDS,
                 f"fixtures[{index}] has missing or unsupported fields")
        fixture_id = entry.get("fixture_id")
        _require(isinstance(fixture_id, str) and fixture_id.strip(),
                 f"fixtures[{index}].fixture_id must be a non-empty string")
        _require(fixture_id not in fixtures,
                 "fixtures must have unique fixture_id values")
        path = entry.get("path")
        _require(isinstance(path, str) and path.strip() and
                 not Path(path).is_absolute() and ".." not in Path(path).parts,
                 f"fixtures[{index}].path must be a relative path without ..")
        fixtures[fixture_id] = path
    raw_pairs = plan.get("pairs")
    _require(isinstance(raw_pairs, list) and raw_pairs,
             "pairs must be a non-empty list")
    pairs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, pair in enumerate(raw_pairs):
        label = f"pairs[{index}]"
        _require(isinstance(pair, dict) and
                 set(pair) in (_PAIR_FIELDS, _CROSS_PAIR_FIELDS),
                 f"{label} has missing or unsupported fields")
        pair_id = pair.get("pair_id")
        _require(isinstance(pair_id, str) and pair_id.strip(),
                 f"{label}.pair_id must be a non-empty string")
        _require(pair_id not in seen_ids,
                 "pairs must have unique pair_id values")
        seen_ids.add(pair_id)
        if set(pair) == _PAIR_FIELDS:
            source_fixture = pair.get("fixture")
            target_fixture = source_fixture
        else:
            source_fixture = pair.get("source_fixture")
            target_fixture = pair.get("target_fixture")
        _require(source_fixture in fixtures and target_fixture in fixtures,
                 f"{label} must reference declared source and target fixtures")
        source_profile = pair.get("source_profile")
        target_profile = pair.get("target_profile")
        _require(isinstance(source_profile, str) and source_profile.strip() and
                 isinstance(target_profile, str) and target_profile.strip(),
                 f"{label} profile identifiers must be non-empty strings")
        _require((source_fixture, source_profile) !=
                 (target_fixture, target_profile),
                 f"{label} must use distinct source and target profiles")
        for field in ("source_node", "target_node"):
            value = pair.get(field)
            _require(_is_int(value) and value >= 0,
                     f"{label}.{field} must be a nonnegative integer")
        mapping_id = pair.get("mapping_id")
        _require(isinstance(mapping_id, str) and mapping_id.strip(),
                 f"{label}.mapping_id must be a non-empty string")
        raw_mapping = pair.get("action_mapping")
        _require(isinstance(raw_mapping, dict) and raw_mapping,
                 f"{label}.action_mapping must be a non-empty object")
        canonical: dict[str, int] = {}
        for source_text, target_action in raw_mapping.items():
            _require(isinstance(source_text, str) and
                     source_text.isdigit() and
                     (source_text == "0" or not source_text.startswith("0")),
                     f"{label}.action_mapping keys must be decimal action IDs")
            _require(_is_int(target_action) and target_action >= 0,
                     f"{label}.action_mapping values must be nonnegative "
                     "integers")
            canonical[source_text] = target_action
        declared_hash = _mapping_hash(pair.get("action_mapping_hash"))
        _require(declared_hash == canonical_action_mapping_hash(canonical),
                 f"{label}.action_mapping_hash does not match the declared "
                 "action_mapping")
        pairs.append({
            "pair_id": pair_id,
            "source_fixture": source_fixture,
            "target_fixture": target_fixture,
            "source_profile": source_profile,
            "source_node": int(pair["source_node"]),
            "target_profile": target_profile,
            "target_node": int(pair["target_node"]),
            "mapping_id": mapping_id,
            "action_mapping": canonical,
            "action_mapping_hash": declared_hash,
        })
    return {
        "allowed_features": list(allowed),
        "fixtures": fixtures,
        "pairs": pairs,
    }


def build_transfer_rows(
    node: dict[str, Any],
    context_digest: str,
) -> list[dict[str, Any]]:
    """Convert exported solver-profile decision-node rows to transfer rows."""
    action_count = node.get("action_count")
    _require(_is_int(action_count) and action_count >= 2,
             "solver node must have at least two actions")
    actions = list(range(action_count))
    rows = node.get("rows")
    _require(isinstance(rows, list) and rows,
             "solver node has no exported rows")
    converted: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        _require(isinstance(row, dict),
                 f"solver row {index} must be an object")
        category = row.get("made_category")
        _require(_is_int(category) and 0 <= category <= 8,
                 f"solver row {index} has an invalid made_category")
        reach = row.get("reach_weight")
        _require(_is_finite_number(reach) and float(reach) >= 0.0,
                 f"solver row {index} has an invalid reach_weight")
        probabilities = row.get("action_probabilities")
        action_ev = row.get("conditional_action_ev")
        _require(isinstance(probabilities, list) and
                 len(probabilities) == action_count,
                 f"solver row {index} has invalid action_probabilities")
        _require(isinstance(action_ev, list) and len(action_ev) == action_count,
                 f"solver row {index} has invalid conditional_action_ev")
        _require(all(_is_finite_number(value) and 0.0 <= float(value) <= 1.0
                     for value in probabilities),
                 f"solver row {index} probabilities are invalid")
        _require(abs(sum(float(value) for value in probabilities) - 1.0)
                 <= 1e-9,
                 f"solver row {index} probabilities are not normalized")
        _require(all(_is_finite_number(value) for value in action_ev),
                 f"solver row {index} conditional EVs are not finite")
        converted.append({
            "context_sha256": context_digest,
            "legal_actions": actions,
            "features": {REQUIRED_FEATURE: int(category)},
            "reach_weight": float(reach),
            "source_probabilities": {
                str(action): float(probabilities[action])
                for action in actions
            },
            "conditional_action_ev": {
                str(action): float(action_ev[action])
                for action in actions
            },
        })
    return converted


def build_source_candidate(
    source_node: dict[str, Any],
    source_digest: str,
    *,
    name: str = "solver-row-made-category-argmax-v1",
) -> dict[str, Any]:
    """Derive a typed made-category candidate from real source solver rows."""
    action_count = source_node.get("action_count")
    _require(_is_int(action_count) and action_count >= 2,
             "source node must have at least two actions")
    actions = list(range(action_count))
    by_category: dict[int, dict[int, float]] = {}
    for row in source_node.get("rows", []):
        category = row.get("made_category")
        _require(_is_int(category) and 0 <= category <= 8,
                 "source row has an invalid made_category")
        reach = row.get("reach_weight")
        action_ev = row.get("conditional_action_ev")
        _require(_is_finite_number(reach) and float(reach) >= 0.0,
                 "source row has an invalid reach_weight")
        _require(isinstance(action_ev, list) and len(action_ev) == action_count and
                 all(_is_finite_number(value) for value in action_ev),
                 "source row has invalid conditional EVs")
        totals = by_category.setdefault(
            int(category), {action: 0.0 for action in actions}
        )
        for action in actions:
            totals[action] += float(reach) * float(action_ev[action])
    _require(by_category, "source node has no rows for candidate generation")
    rules = []
    for category in sorted(by_category):
        totals = by_category[category]
        best = max(actions, key=lambda action: (totals[action], -action))
        rules.append({
            "feature": REQUIRED_FEATURE,
            "operator": "eq",
            "threshold": category,
            "action_scores": {
                str(action): int(action == best) for action in actions
            },
        })
    return {
        "schema": "pe-strategy-generalization-candidate/v1",
        "name": name,
        "context_sha256": source_digest,
        "features": [REQUIRED_FEATURE],
        "legal_actions": actions,
        "rules": rules,
        "claims": {},
    }


def _context_side(
    *,
    profile: dict[str, Any],
    node: dict[str, Any],
    digest: str,
) -> dict[str, Any]:
    action_count = node["action_count"]
    return {
        "context_sha256": digest,
        "variant_id": DEFAULT_PLO4_VARIANT_ID,
        "street": "river",
        "acting_seat": int(node["player"]),
        "seat_count": 2,
        "legal_actions": list(range(action_count)),
        "board_family": profile["board"],
        "range_family": profile["profile_id"],
        "tree_family": profile["tree_family"],
    }


def build_pair_fixture(
    parsed_plan: dict[str, Any],
    pair: dict[str, Any],
    source_fixture_report: dict[str, Any],
    target_fixture_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one cross-context fixture from live exported solver-profile rows."""
    if target_fixture_report is None:
        target_fixture_report = source_fixture_report
    source_profiles = {
        profile["profile_id"]: profile
        for profile in source_fixture_report["profiles"]
    }
    target_profiles = {
        profile["profile_id"]: profile
        for profile in target_fixture_report["profiles"]
    }
    _require(pair["source_profile"] in source_profiles,
             f"source profile {pair['source_profile']} not found in fixture")
    _require(pair["target_profile"] in target_profiles,
             f"target profile {pair['target_profile']} not found in fixture")
    source_profile = source_profiles[pair["source_profile"]]
    target_profile = target_profiles[pair["target_profile"]]
    source_nodes = {node["node"]: node for node in source_profile["nodes"]}
    target_nodes = {node["node"]: node for node in target_profile["nodes"]}
    _require(pair["source_node"] in source_nodes,
             f"source node {pair['source_node']} not found in source profile")
    _require(pair["target_node"] in target_nodes,
             f"target node {pair['target_node']} not found in target profile")
    source_node = source_nodes[pair["source_node"]]
    target_node = target_nodes[pair["target_node"]]
    _require(source_node["player"] == target_node["player"],
             "source and target nodes have incompatible acting seats")
    source_digest = _strip_sha256(
        source_node["decision_context_hash"], "source context hash"
    )
    target_digest = _strip_sha256(
        target_node["decision_context_hash"], "target context hash"
    )
    source_rows = build_transfer_rows(source_node, source_digest)
    target_rows = build_transfer_rows(target_node, target_digest)
    allowed_features = set(parsed_plan["allowed_features"])
    candidate = build_source_candidate(source_node, source_digest)
    source_metrics = evaluate_candidate(
        candidate,
        source_rows,
        expected_context_sha256=source_digest,
        allowed_features=allowed_features,
        legal_actions=set(range(source_node["action_count"])),
    )
    candidate["claims"] = {
        key: source_metrics[key] for key in _SOURCE_CLAIM_KEYS
    }
    mapping = pair["action_mapping"]
    source_actions = set(range(source_node["action_count"]))
    target_actions = set(range(target_node["action_count"]))
    _require(set(mapping) == {str(action) for action in source_actions},
             "action_mapping must map every source legal action exactly once")
    _require(all(value in target_actions for value in mapping.values()),
             "action_mapping maps to an illegal target action")
    transfer = {
        "schema": "pe-strategy-generalization-transfer/v1",
        "mapping_id": pair["mapping_id"],
        "source": _context_side(
            profile=source_profile, node=source_node,
            digest=source_digest,
        ),
        "target": _context_side(
            profile=target_profile, node=target_node,
            digest=target_digest,
        ),
        "action_mapping": dict(mapping),
        "action_mapping_hash": pair["action_mapping_hash"],
    }
    return {
        "schema": TRANSFER_FIXTURE_SCHEMA,
        "allowed_features": list(parsed_plan["allowed_features"]),
        "candidate": candidate,
        "transfer": transfer,
        "source_rows": source_rows,
        "target_rows": target_rows,
    }


def _pair_provenance(
    *,
    fixture_id: str,
    profile: dict[str, Any],
    node: dict[str, Any],
) -> dict[str, Any]:
    return {
        "fixture_id": fixture_id,
        "profile_id": profile["profile_id"],
        "board": profile["board"],
        "tree_bet_fractions": list(profile["tree"]["bet_fractions"]),
        "tree_raise_fractions": list(profile["tree"]["raise_fractions"]),
        "node": node["node"],
        "path": node["path"],
        "player": node["player"],
        "action_ids": list(node["action_ids"]),
        "decision_context_hash": node["decision_context_hash"],
        "rows_csv_sha256": node["rows_csv_sha256"],
        "row_count": node["row_count"],
    }


def evaluate_solver_profile_transfer(
    plan: Any,
    plan_dir: Path,
    lane_a: Path,
    certify: Path,
    strategy_rules: Path,
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run exporter and cross-context transfer on all declared real-row pairs."""
    parsed = validate_transfer_plan(plan)
    plan_dir = Path(plan_dir).resolve()
    fixture_reports: dict[str, dict[str, Any]] = {}
    fixture_summaries: list[dict[str, Any]] = []
    for fixture_id, relative_path in parsed["fixtures"].items():
        fixture_path = (plan_dir / relative_path).resolve()
        _require(fixture_path.is_file(),
                 f"fixture file not found: {fixture_path}")
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        report = evaluate_solver_profile_rows(
            fixture, Path(lane_a), Path(certify), Path(strategy_rules),
            timeout=timeout,
        )
        _require(report.get("schema") == ROWS_REPORT_SCHEMA,
                 f"unexpected solver-profile rows schema for {fixture_id}")
        fixture_reports[fixture_id] = report
        fixture_summaries.append({
            "fixture_id": fixture_id,
            "path": relative_path,
            "tree_family": report["tree_family"],
            "profile_count": report["summary"]["profile_count"],
            "exported_decision_nodes":
                report["summary"]["exported_decision_nodes"],
            "exported_row_count": report["summary"]["exported_row_count"],
        })
    pair_reports: list[dict[str, Any]] = []
    for pair in parsed["pairs"]:
        source_fixture_report = fixture_reports[pair["source_fixture"]]
        target_fixture_report = fixture_reports[pair["target_fixture"]]
        transfer_fixture = build_pair_fixture(
            parsed, pair, source_fixture_report, target_fixture_report
        )
        transfer_report = evaluate_cross_context_fixture(transfer_fixture)
        source_profiles = {
            profile["profile_id"]: profile
            for profile in source_fixture_report["profiles"]
        }
        target_profiles = {
            profile["profile_id"]: profile
            for profile in target_fixture_report["profiles"]
        }
        source_profile = source_profiles[pair["source_profile"]]
        target_profile = target_profiles[pair["target_profile"]]
        source_node = next(
            node for node in source_profile["nodes"]
            if node["node"] == pair["source_node"]
        )
        target_node = next(
            node for node in target_profile["nodes"]
            if node["node"] == pair["target_node"]
        )
        pair_reports.append({
            "pair_id": pair["pair_id"],
            "fixture_id": pair["target_fixture"],
            "source_fixture_id": pair["source_fixture"],
            "target_fixture_id": pair["target_fixture"],
            "mapping_id": pair["mapping_id"],
            "source": _pair_provenance(
                fixture_id=pair["source_fixture"],
                profile=source_profile, node=source_node,
            ),
            "target": _pair_provenance(
                fixture_id=pair["target_fixture"],
                profile=target_profile, node=target_node,
            ),
            "action_mapping": dict(pair["action_mapping"]),
            "action_mapping_hash": pair["action_mapping_hash"],
            "candidate": {
                "name": transfer_fixture["candidate"]["name"],
                "rules": transfer_fixture["candidate"]["rules"],
                "claims": transfer_fixture["candidate"]["claims"],
            },
            "transfer_report": transfer_report,
        })
    return {
        "schema": REPORT_SCHEMA,
        "protocol": "offline; solver-profile v1/v2/v3 fixtures solved, "
                    "certified and exported to real decision-node rows by "
                    "solver_profile_rows.py, then evaluated by "
                    "cross_context_transfer.py through explicit hash-bound "
                    "integer action mappings, including cross-fixture target "
                    "pairs",
        "plan_schema": PLAN_SCHEMA,
        "solver_profile_exports": fixture_summaries,
        "pairs": pair_reports,
        "summary": summarize_solver_profile_transfer(pair_reports),
        "limitations": [
            "Finite declared source/target nodes only; no population or global equilibrium claim.",
            "The candidate is a deterministic made-category EV argmax typed rule derived from source solver rows, not a model-generated proposal.",
            "The action mapping is explicit and hash-bound, but semantic equivalence is a declared assumption and is not proven.",
            "Held-out local metrics use row conditional EVs and source probabilities on distinct finite profiles; NashConv, exploitability and certificates remain unsupported.",
        ],
        "runtime_dependencies_added": [],
    }


def _range(values: list[float]) -> list[float]:
    return [min(values), max(values)]


def summarize_solver_profile_transfer(
    pairs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Summarize descriptive metrics across real-row transfer pairs."""
    _require(isinstance(pairs, list) and pairs,
             "at least one transfer pair is required for a summary")
    domain = [pair["transfer_report"]["in_domain"] for pair in pairs]
    heldout = [pair["transfer_report"]["held_out_context"] for pair in pairs]
    source_fixture_ids = sorted({
        pair["source_fixture_id"] for pair in pairs
    })
    target_fixture_ids = sorted({
        pair["target_fixture_id"] for pair in pairs
    })
    return {
        "pair_count": len(pairs),
        "fixture_count": len(set(source_fixture_ids) | set(target_fixture_ids)),
        "source_fixture_ids": source_fixture_ids,
        "target_fixture_ids": target_fixture_ids,
        "cross_fixture_pair_count": sum(
            1 for pair in pairs
            if pair["source_fixture_id"] != pair["target_fixture_id"]
        ),
        "pairs_per_fixture": {
            fixture_id: sum(
                1 for pair in pairs
                if pair["target_fixture_id"] == fixture_id
            )
            for fixture_id in target_fixture_ids
        },
        "acting_seats_covered": sorted({
            int(pair["source"]["player"]) for pair in pairs
        }),
        "acting_seats_by_fixture": {
            fixture_id: sorted({
                int(pair["target"]["player"]) for pair in pairs
                if pair["target_fixture_id"] == fixture_id
            })
            for fixture_id in target_fixture_ids
        },
        "bet_fractions_covered": sorted({
            float(fraction)
            for pair in pairs
            for fraction in pair["source"]["tree_bet_fractions"]
        }),
        "raise_fractions_covered": sorted({
            float(fraction)
            for pair in pairs
            for fraction in pair["source"]["tree_raise_fractions"]
        }),
        "mapping_ids_covered": sorted({
            pair["mapping_id"] for pair in pairs
        }),
        "source_row_count": sum(
            pair["source"]["row_count"] for pair in pairs
        ),
        "target_row_count": sum(
            pair["target"]["row_count"] for pair in pairs
        ),
        "pairs_with_held_out_false_claims": sum(
            1 for item in heldout if item["false_claims"]
        ),
        "pairs_where_heldout_regret_exceeds_in_domain": sum(
            1 for a, b in zip(domain, heldout)
            if b["mean_local_regret_when_covered"] >
            a["mean_local_regret_when_covered"]
        ),
        "in_domain_coverage_range": _range(
            [float(item["coverage"]) for item in domain]
        ),
        "held_out_coverage_range": _range(
            [float(item["coverage"]) for item in heldout]
        ),
        "held_out_local_regret_range": _range(
            [float(item["mean_local_regret_when_covered"])
             for item in heldout]
        ),
        "held_out_signed_ev_delta_range": _range(
            [float(item["signed_ev_delta_vs_source_when_covered"])
             for item in heldout]
        ),
        "uncertainty": (
            "descriptive min/max across the declared finite transfer pairs; "
            "not a confidence interval or population estimate"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--lane-a", type=Path, required=True)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--strategy-rules", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        plan_path = args.plan.resolve()
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        report = evaluate_solver_profile_transfer(
            plan, plan_path.parent, args.lane_a, args.certify,
            args.strategy_rules, timeout=args.timeout,
        )
        encoded = json.dumps(
            report, indent=2, sort_keys=True, allow_nan=False
        ) + "\n"
        if args.output:
            output = args.output.resolve()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except (TransferError, CandidateError, SolverProfileError, OSError,
            UnicodeError, json.JSONDecodeError, TypeError, ValueError) as error:
        print(f"strategy-solver-profile-transfer: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
