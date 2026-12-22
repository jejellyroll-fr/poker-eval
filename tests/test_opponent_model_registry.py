import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research" / "strategy_generalization"))
from opponent_model_registry import OpponentModelRecord, from_payload, validate_registry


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

