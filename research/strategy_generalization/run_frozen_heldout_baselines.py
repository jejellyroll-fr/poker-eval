"""Run predeclared constant baselines on newly generated held-out PLO4 trees."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from freeze_prospective_heldout import _board_key, build_plan, validate_frozen_protocol
from solver_profiles import (
    _certify_command,
    _lane_command,
    _run_json,
    canonical_profile_hash,
    validate_certificate,
    validate_fixture,
    validate_lane_report,
    validate_manifest,
    validate_profile_payload,
)


def _baseline(profile: dict[str, Any], family: str) -> dict[str, Any]:
    result = copy.deepcopy(profile)
    for row in result["decisions"]:
        actions = row["action_ids"]
        if family == "always_check":
            preference = ("check", "call", "call-all-in", "fold")
        elif family == "bet_half_when_legal":
            preference = ("bet:0.5", "check", "call", "call-all-in", "fold")
        else:
            raise ValueError(f"unsupported frozen baseline family: {family}")
        chosen = next((action for action in preference if action in actions), actions[0])
        index = actions.index(chosen)
        for action_index, vector in enumerate(row["probabilities"]):
            for combo in range(int(result["combo_width"])):
                vector[combo] = 1.0 if action_index == index else 0.0
    result["strategy_hash"] = canonical_profile_hash(result)
    return result


def _object_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(payload).hexdigest()


def validate_frozen_plan(protocol: dict[str, Any], fixture_path: Path) -> dict[str, Any]:
    """Rebuild the complete plan from the fixture and reject any plan drift."""
    expected = build_plan(fixture_path)
    if protocol != expected:
        raise ValueError("frozen heldout plan differs from the plan rebuilt from fixture")
    return expected


def run(fixture_path: Path, lane_path: Path, certifier_path: Path,
        output_path: Path, protocol_path: Path) -> dict[str, Any]:
    fixture_bytes = fixture_path.read_bytes()
    fixture_sha256 = hashlib.sha256(fixture_bytes).hexdigest()
    protocol = validate_frozen_protocol(
        json.loads(protocol_path.read_text()), json.loads(fixture_bytes), fixture_sha256,
        fixture_path.relative_to(ROOT).as_posix(),
    )
    protocol = validate_frozen_plan(protocol, fixture_path)
    fixture = validate_fixture(json.loads(fixture_bytes))
    output_path.mkdir(parents=True, exist_ok=True)
    profiles = []
    for spec in fixture["profiles"]:
        profile_id = spec["profile_id"]
        manifest_path = output_path / f"{profile_id}-tree.json"
        source_path = output_path / f"{profile_id}-solver-average.json"
        lane = validate_lane_report(
            _run_json(_lane_command(lane_path, spec, manifest_path, source_path), 600, profile_id),
            spec,
        )
        manifest = json.loads(manifest_path.read_text())
        source = json.loads(source_path.read_text())
        manifest_summary = validate_manifest(manifest, lane, spec)
        source_summary = validate_profile_payload(source, manifest_summary, spec)
        source_certificate = validate_certificate(
            _run_json(_certify_command(certifier_path, manifest_path, source_path, spec), 600,
                      f"{profile_id}/target-solver"),
            expected_tree_hash=manifest_summary["hash"],
            expected_strategy_hash=source_summary["strategy_hash"],
            expected_range_hashes=lane["range_hashes"], board=spec["board"],
            label=f"{profile_id}/target-solver",
        )
        candidates = {}
        for family in ("always_check", "bet_half_when_legal"):
            candidate = _baseline(source, family)
            candidate_path = output_path / f"{profile_id}-{family}.json"
            candidate_path.write_text(json.dumps(candidate, indent=2, allow_nan=False) + "\n")
            certificate = validate_certificate(
                _run_json(_certify_command(certifier_path, manifest_path, candidate_path, spec), 600,
                          f"{profile_id}/{family}"),
                expected_tree_hash=manifest_summary["hash"],
                expected_strategy_hash=candidate["strategy_hash"],
                expected_range_hashes=lane["range_hashes"], board=spec["board"],
                label=f"{profile_id}/{family}",
            )
            candidates[family] = {
                "assessment_scope": "exact_fixed_policy_best_response_and_nashconv",
                "equilibrium_claim": False,
                "policy_hash": candidate["strategy_hash"],
                "policy_path": str(candidate_path.relative_to(ROOT)),
                "certificate": certificate,
                "certificate_sha256": _object_sha256(certificate),
                "delta_nashconv_vs_target_solver_chips": (
                    certificate["nashconv_chips"] - source_certificate["nashconv_chips"]
                ),
                "artifact_sha256": hashlib.sha256(candidate_path.read_bytes()).hexdigest(),
            }
        profiles.append({
            "context_id": profile_id,
            "split": "held_out",
            "board": spec["board"],
            "board_key": _board_key(spec["board"]),
            "tree_hash": manifest_summary["hash"],
            "range_hashes": lane["range_hashes"],
            "tree_family": fixture["tree_family"],
            "source_policy_hash": source_summary["strategy_hash"],
            "artifact_sha256": {
                "tree_manifest": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                "solver_average_policy": hashlib.sha256(source_path.read_bytes()).hexdigest(),
            },
            "source_certificate": source_certificate,
            "source_certificate_sha256": _object_sha256(source_certificate),
            "source_policy_assessment_scope": "exact_fixed_policy_best_response_and_nashconv",
            "source_policy_equilibrium_claim": False,
            "candidate_results": candidates,
            "solver_seed": spec["seed"],
            "source_lineage": {
                "solver_output_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
                "solver_binary_sha256": hashlib.sha256(lane_path.read_bytes()).hexdigest(),
                "parent_checkpoint_ids": [],
                "lineage_status": "fresh frozen-fixture solve; no prior checkpoint parent",
            },
            "target_reached": lane["progress"]["target_reached"],
            "stopping_target_configured": False,
            "iteration_budget": spec["iterations"],
            "iterations_completed": lane["progress"]["iteration"],
            "solver_convergence_status": (
                "CONVERGED" if lane["progress"]["target_reached"] else "INCONCLUSIVE"
            ),
        })
    result = {
        "schema": "pe-555-frozen-heldout-baselines/v1",
        "protocol_path": str(protocol_path.relative_to(ROOT)),
        "fixture_path": str(fixture_path.relative_to(ROOT)),
        "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
        "protocol_sha256": hashlib.sha256(protocol_path.read_bytes()).hexdigest(),
        "freeze_commit": protocol["freeze_commit"],
        "tool_sha256": {
            "pe_plo4_lane_a": hashlib.sha256(lane_path.read_bytes()).hexdigest(),
            "pe_plo4_certify": hashlib.sha256(certifier_path.read_bytes()).hexdigest(),
        },
        "profiles": profiles,
        "status": "FIXED_POLICY_NUMERIC_EVIDENCE_SOLVER_CONVERGENCE_INCONCLUSIVE_CANDIDATE_GENERALIZATION_UNSUPPORTED",
        "certificate_semantics": (
            "Exact certificates measure best response and NashConv for each fixed policy "
            "on its declared tree and ranges. They do not certify that the DCFR solver "
            "converged or that its output is an equilibrium."
        ),
        "limitations": [
            "The two constant legal-action baselines were frozen before solving; they are not transferred or trained rules.",
            "No training lineage is available for existing learned/rule candidates, so candidate generalization is not claimed.",
            "NashConv is exact for each declared tree/range fixture and is not a population estimate.",
        ],
    }
    output_file = output_path / "heldout-baseline-report-v1.json"
    output_file.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return result


def main() -> None:
    run(ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json",
        ROOT / "build-heldout/tools/pe-plo4-lane-a",
        ROOT / "build-heldout/tools/pe-plo4-certify",
        ROOT / "research/strategy_generalization/results/prospective-heldout-v1",
        ROOT / "research/strategy_generalization/results/heldout-prospective-protocol-v1.json")


if __name__ == "__main__":
    main()
