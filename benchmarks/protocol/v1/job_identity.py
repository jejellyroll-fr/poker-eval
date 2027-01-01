"""Canonical identity for a benchmark batch job."""

from typing import Any
from validate import canonical_hash

def job_config_for_id(spec: dict[str, Any], game_sha256: str) -> dict[str, Any]:
    """Return the semantic execution configuration hashed into a job ID."""
    return {
        "schema": "pe-solver-batch-job/v1",
        "game_sha256": game_sha256,
        "solver": spec["solver"],
        "conditions": spec["conditions"],
        "command": spec["command"],
        "solver_output": spec["solver_output"],
        "strategy_artifact": spec["strategy_artifact"],
        "verifier_command": spec["verifier_command"],
        "verifier_output": spec["verifier_output"],
        "stop_cause": spec["stop_cause"],
        "timeout_seconds": spec.get("timeout_seconds", 86400),
    }


def compute_job_id(spec: dict[str, Any], game_sha256: str) -> str:
    """Derive a deterministic job ID from the complete execution config."""
    return canonical_hash(job_config_for_id(spec, game_sha256))


