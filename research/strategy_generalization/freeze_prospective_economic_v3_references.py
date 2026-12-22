"""Bind v3 development native references into the prospective protocol."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import generate_prospective_economic_v3_factorial as generator

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v3.json"
PROTOCOL_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-protocol-v3.json"
RUN_MANIFEST_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-v3-native-manifest-v4.json"
LANE = ROOT / "build-economic/tools/pe-plo4-lane-a"
CERTIFIER = ROOT / "build-economic/tools/pe-plo4-certify"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _initial_protocol(fixture: dict[str, Any], lane_sha256: str) -> dict[str, Any]:
    protocol = generator.build_protocol(fixture)
    runner = ROOT / "research/strategy_generalization/run_prospective_economic_v3_references.py"
    protocol["native_solver_reference"] = {
        "algorithm": "dcfr",
        "iterations": 100,
        "exploitability_interval": 100,
        "development_context_count": 5,
        "native_lane_binary_sha256": lane_sha256,
        "runner_source_sha256": sha256(runner),
        "scope": "native solver reference generation on development contexts only; no candidate EV or held-out evaluation",
    }
    protocol["native_lane_binary_sha256"] = lane_sha256
    return protocol


def prepare_reference_plan() -> dict[str, Any]:
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    lane_hash = sha256(LANE)
    protocol = _initial_protocol(fixture, lane_hash)
    PROTOCOL_PATH.write_text(json.dumps(protocol, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
    return protocol


def freeze_native_references() -> dict[str, Any]:
    fixture_bytes = FIXTURE_PATH.read_bytes()
    fixture = json.loads(fixture_bytes)
    fixture_hash = hashlib.sha256(fixture_bytes).hexdigest()
    lane_hash = sha256(LANE)
    protocol = _initial_protocol(fixture, lane_hash)
    initial_bytes = (json.dumps(protocol, indent=2, sort_keys=True) + "\n").encode()
    initial_hash = hashlib.sha256(initial_bytes).hexdigest()
    run = json.loads(RUN_MANIFEST_PATH.read_text(encoding="utf-8"))
    if run.get("protocol_before_native_references_sha256") != initial_hash:
        raise ValueError("native run was not generated from this exact frozen design")
    if run.get("fixture_sha256") != fixture_hash or run.get("native_lane_binary_sha256") != lane_hash:
        raise ValueError("native reference run fixture or solver binary identity differs")
    if run.get("runner_source_sha256") != protocol["native_solver_reference"]["runner_source_sha256"]:
        raise ValueError("native reference runner identity differs from the frozen plan")
    contexts = [row for row in fixture["contexts"] if row["split"] == "development"]
    if set(run.get("contexts", {})) != {row["context_id"] for row in contexts}:
        raise ValueError("native references do not cover the exact development partition")
    if run.get("validation_or_final_test_executed") is not False:
        raise ValueError("native reference run includes held-out execution")

    protocol["evaluation_source_sha256"] = {
        "certifier_binary": sha256(CERTIFIER),
        "evaluator_source": sha256(ROOT / "research/strategy_generalization/development_action_profile_eval.py"),
        "fixed_opponent_oracle_source": sha256(ROOT / "research/strategy_generalization/fixed_opponent_profile_eval.py"),
        "solver_profile_rows_source": sha256(ROOT / "research/strategy_generalization/solver_profile_rows.py"),
        "solver_profile_contract_source": sha256(ROOT / "research/strategy_generalization/solver_profiles.py"),
    }
    protocol["native_artifacts"] = {
        context_id: {
            "manifest_sha256": record["manifest_sha256"],
            "target_profile_sha256": record["target_profile_sha256"],
        }
        for context_id, record in run["contexts"].items()
    }
    protocol["native_profile_revision_hashes"] = {
        context_id: record["target_profile_sha256"]
        for context_id, record in run["contexts"].items()
    }
    protocol["opponent_model_status"] = (
        "development native response profiles are generated and byte-hash bound; "
        "no candidate EV outcome has been executed"
    )
    execution_runner = ROOT / "research/strategy_generalization/run_prospective_economic_v3_development_evaluation.py"
    protocol["economic_execution_plan"] = {
        "runner_source_sha256": sha256(execution_runner),
        "protocol_before_native_references_sha256": run[
            "protocol_before_native_references_sha256"
        ],
        "scope": "development contexts only; no validation or final-test outcome artifacts",
        "development_context_count": len(contexts),
        "root_action_ids": ["check", "bet:0.5", "bet:1"],
        "certification_max_iterations": 64,
        "candidate_selection": "none",
        "mixture_fitting": "none",
        "output_artifact": "research/strategy_generalization/results/prospective-economic-factorial-v3-development-evaluation-v1.json",
    }
    protocol["native_reference_run_manifest"] = {
        "path": str(RUN_MANIFEST_PATH.relative_to(ROOT)),
        "sha256": sha256(RUN_MANIFEST_PATH),
    }
    protocol["source_hashes"]["native_reference_finalizer_sha256"] = sha256(Path(__file__))
    PROTOCOL_PATH.write_text(json.dumps(protocol, indent=2, sort_keys=True) + "\n",
                             encoding="utf-8")
    return protocol


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true",
                        help="freeze the development native reference plan before solving")
    arguments = parser.parse_args()
    if arguments.prepare:
        prepare_reference_plan()
    else:
        freeze_native_references()
