import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research" / "strategy_generalization"))
from opponent_model_registry import (
    OpponentModelRecord,
    from_payload,
    reference_for_policy_hash,
    resolve_registry_ref,
    validate_registry,
)


def record(**changes):
    values = {
        "model_id": "same_aggregate_different_combo_seat0",
        "revision": "v1",
        "opponent_seat": 0,
        "behavioral_policy_hash": "sha256:behavior",
        "full_policy_artifact_hash": "sha256:artifact",
        "parent_policy_hash": "sha256:parent",
        "generation_algorithm": "aggregate-preserving-v1",
        "parameters": {"seed": 7, "method": "bounded-transfer"},
        "requested_perturbation": 0.05,
        "effective_perturbation": 0.05,
        "adjustment_reason": None,
        "range_hashes": ("sha256:r0", "sha256:r1"),
        "tree_hash": "sha256:tree",
        "board": "KdKsTd8h3d",
        "provenance": "fixture source rows",
    }
    values.update(changes)
    return OpponentModelRecord(**values)


def test_registry_is_order_independent_and_preserves_distinct_revisions():
    older = record(revision="v1")
    newer = record(revision="v2", requested_perturbation=0.05,
                   effective_perturbation=0.03781450566,
                   adjustment_reason="clipped to admissible weighted range")
    forward = validate_registry([older, newer])
    reverse = validate_registry([newer, older])
    assert forward == reverse
    assert len(forward["records"]) == 2
    assert forward["records"][0]["effective_perturbation"] == 0.05
    assert forward["records"][1]["effective_perturbation"] == pytest.approx(0.03781450566)


def test_same_immutable_revision_cannot_have_different_definition():
    with pytest.raises(ValueError, match="conflicting immutable"):
        validate_registry([record(), record(effective_perturbation=0.04,
                                           adjustment_reason="clipped")])


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -0.01])
def test_perturbations_must_be_finite_and_nonnegative(value):
    with pytest.raises(ValueError, match="finite and nonnegative"):
        record(effective_perturbation=value)


def test_round_trip_payload_and_hash_stability():
    original = record()
    restored = from_payload(original.payload())
    assert restored == original
    assert restored.record_hash == original.record_hash


def test_changed_perturbation_requires_reason():
    with pytest.raises(ValueError, match="adjustment reason"):
        record(effective_perturbation=0.04)


def test_downstream_reference_resolves_exact_immutable_revision():
    older = record(revision="v1")
    newer = record(revision="v2", requested_perturbation=0.05,
                   effective_perturbation=0.03781450566,
                   adjustment_reason="clipped")
    registry = validate_registry([older, newer])
    assert resolve_registry_ref(registry, {
        "model_id": "same_aggregate_different_combo_seat0", "revision": "v2",
    })["record_hash"] == newer.record_hash
    with pytest.raises(ValueError, match="resolve exactly once"):
        resolve_registry_ref(registry, {
            "model_id": "same_aggregate_different_combo_seat0", "revision": "v3",
        })


def test_checked_in_historical_registry_keeps_both_behavior_revisions():
    artifact = Path(__file__).resolve().parents[1] / "research" / "strategy_generalization" / "results" / "opponent-model-registry-v1.json"
    registry = __import__("json").loads(artifact.read_text())
    records = registry["records"]
    assert [entry["revision"] for entry in records] == ["v1", "v2"]
    assert records[0]["full_policy_artifact_hash"].endswith("732d0536ab8a9363824ed0d3d083cafd521b0bf0f52c19d9235c46eb798d3549")
    assert records[1]["full_policy_artifact_hash"].endswith("fe9d4cadd952629f964fae332e09c66ca6886e3b61fa6dfe80b02f4e123a333a")
    assert records[0]["behavioral_policy_hash"] != records[1]["behavioral_policy_hash"]


def test_policy_hash_resolves_to_unique_revision():
    artifact = Path(__file__).resolve().parents[1] / "research" / "strategy_generalization" / "results" / "opponent-model-registry-v1.json"
    registry = __import__("json").loads(artifact.read_text())
    assert reference_for_policy_hash(registry, registry["records"][0]["full_policy_artifact_hash"]) == {
        "model_id": "same_aggregate_different_combo_seat0", "revision": "v1",
    }
    with pytest.raises(ValueError, match="exactly one"):
        reference_for_policy_hash(registry, "sha256:unknown")


def test_consumer_manifest_marks_only_verified_adoptions_as_migrated():
    root = Path(__file__).resolve().parents[1] / "research" / "strategy_generalization" / "results"
    manifest = __import__("json").loads((root / "opponent-model-consumer-manifest-v1.json").read_text())
    consumers = {item["pull_request"]: item for item in manifest["consumers"]}
    assert consumers[707]["status"] == "MIGRATED"
    assert consumers[707]["revision"] == "v1"
    assert consumers[708]["status"] == "PENDING_BRANCH_SYNC"
    assert consumers[708]["revision"] == "v2"
    assert consumers[709]["status"] == "PENDING_BRANCH_SYNC"

