"""Run frozen root-action EVs on development contexts only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import development_action_profile_eval as evaluator

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-protocol-v3.json"
FIXTURE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v3.json"
NATIVE_RUN_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-v3-native-manifest-v4.json"
CERTIFIER = ROOT / "build-economic/tools/pe-plo4-certify"
NATIVE_LANE = ROOT / "build-economic/tools/pe-plo4-lane-a"
OUTPUT_DIR = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-v3-development-evaluation-v1"
RESULT_PATH = ROOT / "research/strategy_generalization/results/prospective-economic-factorial-v3-development-evaluation-v1.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execute_development_evaluation() -> dict[str, Any]:
    protocol_bytes = PROTOCOL_PATH.read_bytes()
    protocol = json.loads(protocol_bytes)
    fixture_bytes = FIXTURE_PATH.read_bytes()
    fixture = json.loads(fixture_bytes)
    native_run_bytes = NATIVE_RUN_PATH.read_bytes()
    native_run = json.loads(native_run_bytes)
    plan = protocol.get("economic_execution_plan")
    if protocol.get("execution_status") != "NOT EXECUTED":
        raise ValueError("frozen v3 protocol is not in its pre-execution state")
    if not isinstance(plan, dict) or plan.get("runner_source_sha256") != sha256(Path(__file__)):
        raise ValueError("economic execution runner differs from the frozen source hash")
    protocol_hash = hashlib.sha256(protocol_bytes).hexdigest()
    fixture_hash = hashlib.sha256(fixture_bytes).hexdigest()
    native_run_hash = hashlib.sha256(native_run_bytes).hexdigest()
    if fixture_hash != protocol.get("fixture_sha256"):
        raise ValueError("fixture bytes differ from the frozen protocol")
    if native_run_hash != protocol.get("native_reference_run_manifest", {}).get("sha256"):
        raise ValueError("native development run manifest differs from the frozen protocol")
    if native_run.get("protocol_before_native_references_sha256") != plan.get(
        "protocol_before_native_references_sha256"
    ):
        raise ValueError("native references were not generated from the frozen design")
    if sha256(CERTIFIER) != protocol["evaluation_source_sha256"]["certifier_binary"]:
        raise ValueError("certifier binary differs from the frozen identity")
    if sha256(NATIVE_LANE) != protocol["native_lane_binary_sha256"]:
        raise ValueError("native lane binary differs from the frozen identity")
    contexts = [row for row in fixture["contexts"] if row.get("split") == "development"]
    if len(contexts) != plan.get("development_context_count"):
        raise ValueError("development context count differs from the frozen plan")
    artifacts = {
        context_id: {
            "manifest_path": ROOT / record["manifest_path"],
            "target_profile_path": ROOT / record["target_profile_path"],
            "manifest_sha256": record["manifest_sha256"],
            "target_profile_sha256": record["target_profile_sha256"],
            "ranges": record["ranges"],
        }
        for context_id, record in native_run["contexts"].items()
    }
    identity = {
        "preregistration_frozen": True,
        "preregistration_sha256": protocol_hash,
        "fixture_sha256": fixture_hash,
        "native_lane_binary_sha256": protocol["native_lane_binary_sha256"],
        "action_mapping": protocol["action_mapping"],
        "source_sha256": protocol["evaluation_source_sha256"],
    }
    if RESULT_PATH.exists():
        raise FileExistsError(f"refusing to replace economic result artifact: {RESULT_PATH}")
    rows = evaluator.evaluate_development_contexts(
        contexts=contexts,
        native_artifacts=artifacts,
        certify=CERTIFIER,
        output_dir=OUTPUT_DIR,
        frozen_identity=identity,
        frozen_protocol_path=PROTOCOL_PATH,
        frozen_fixture_path=FIXTURE_PATH,
        native_lane_binary_path=NATIVE_LANE,
    )
    result = {
        "schema": "pe-555-prospective-economic-factorial-v3-development-evaluation/v1",
        "protocol_sha256": protocol_hash,
        "fixture_sha256": fixture_hash,
        "native_reference_run_manifest_sha256": native_run_hash,
        "runner_source_sha256": sha256(Path(__file__)),
        "context_count": len(rows),
        "development_only": True,
        "validation_outcome_artifacts_read_or_evaluated": False,
        "final_test_outcome_artifacts_read_or_evaluated": False,
        "candidate_selection_or_mixture_fit": False,
        "results": rows,
    }
    RESULT_PATH.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
    return result


if __name__ == "__main__":
    execute_development_evaluation()
