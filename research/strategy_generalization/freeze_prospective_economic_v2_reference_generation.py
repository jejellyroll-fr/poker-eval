"""Freeze a development-only native reference generation for protocol v2."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "research/strategy_generalization/fixtures/prospective-economic-heldout-v2.json"
PARENT_PROTOCOL = ROOT / "research/strategy_generalization/results/prospective-economic-protocol-v2.json"
RUNNER = ROOT / "research/strategy_generalization/run_prospective_economic_v2_reference_generation.py"
NATIVE_LANE = ROOT / "build-economic/tools/pe-plo4-lane-a"
PROTOCOL = ROOT / "research/strategy_generalization/results/prospective-economic-v2-reference-generation-r1.json"

FIXTURE_SHA256 = "aca81cfeedf993c84d5579a0e22b055d74c63264cc82d2a3c7cb45d14313097f"
PARENT_PROTOCOL_SHA256 = "ccfb7f392ed533233a932cceacd266c08999a61ffce2ef280300889ee704dce5"
NATIVE_LANE_SHA256 = "d02c3cb44fe94d6906456d9559bbd2b020403df1ac46428837bbed77f5da6ba8"
GENERATION_ID = "prospective-economic-v2-development-reference-r1"


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def build_protocol() -> dict[str, Any]:
    fixture_bytes = FIXTURE.read_bytes()
    parent_bytes = PARENT_PROTOCOL.read_bytes()
    runner_bytes = RUNNER.read_bytes()
    lane_bytes = NATIVE_LANE.read_bytes()
    observed = {
        "fixture": sha256_bytes(fixture_bytes),
        "parent_protocol": sha256_bytes(parent_bytes),
        "runner": sha256_bytes(runner_bytes),
        "native_lane": sha256_bytes(lane_bytes),
    }
    expected = {
        "fixture": FIXTURE_SHA256,
        "parent_protocol": PARENT_PROTOCOL_SHA256,
        "native_lane": NATIVE_LANE_SHA256,
    }
    for name, digest in expected.items():
        if observed[name] != digest:
            raise ValueError(f"frozen {name} identity mismatch")

    base = json.loads(parent_bytes)
    if base.get("execution_status") != "NOT EXECUTED":
        raise ValueError("parent economic protocol is no longer unexecuted")
    context_ids = [
        row["context_id"] for row in json.loads(fixture_bytes)["contexts"]
        if row.get("split") == "development"
    ]
    if len(context_ids) != 4:
        raise ValueError("the frozen v2 development split must contain four contexts")

    base["reference_generation"] = {
        "schema": "pe-555-economic-native-reference-generation/v1",
        "generation_id": GENERATION_ID,
        "status": "FROZEN_BEFORE_REFERENCE_RUN",
        "parent_protocol_sha256": PARENT_PROTOCOL_SHA256,
        "fixture_sha256": FIXTURE_SHA256,
        "runner_source_path": RUNNER.relative_to(ROOT).as_posix(),
        "runner_source_sha256": observed["runner"],
        "native_lane_binary_sha256": NATIVE_LANE_SHA256,
        "development_context_ids": context_ids,
        "validation_or_final_contexts_permitted": False,
        "candidate_economic_ev_permitted": False,
        "scope": "development-only native solver reference generation; no candidate EVs or policy selection",
    }
    return base


def write_protocol() -> str:
    protocol = build_protocol()
    payload = (json.dumps(protocol, indent=2, sort_keys=True) + "\n").encode("utf-8")
    if PROTOCOL.exists() and PROTOCOL.read_bytes() != payload:
        raise FileExistsError(f"immutable reference protocol already differs: {PROTOCOL}")
    PROTOCOL.write_bytes(payload)
    return sha256_bytes(payload)


if __name__ == "__main__":
    print(write_protocol())
