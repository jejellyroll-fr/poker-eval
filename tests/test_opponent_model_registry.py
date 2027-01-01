import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "research" / "strategy_generalization")
)
from behavioral_policy_identity import duplicate_groups
from opponent_model_registry import (
    OpponentModelRecord,
    build_registry_from_robustness_report,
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
    newer = record(
        revision="v2",
        requested_perturbation=0.05,
        effective_perturbation=0.03781450566,
        adjustment_reason="clipped to admissible weighted range",
    )
    forward = validate_registry([older, newer])
    reverse = validate_registry([newer, older])
    assert forward == reverse
    assert len(forward["records"]) == 2
    assert forward["records"][0]["effective_perturbation"] == 0.05
    assert forward["records"][1]["effective_perturbation"] == pytest.approx(
        0.03781450566
    )


def test_same_immutable_revision_cannot_have_different_definition():
    with pytest.raises(ValueError, match="conflicting immutable"):
        validate_registry(
            [record(), record(effective_perturbation=0.04, adjustment_reason="clipped")]
        )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -0.01])
def test_perturbations_must_be_finite_and_nonnegative(value):
    with pytest.raises(ValueError, match="finite and nonnegative"):
        record(effective_perturbation=value)


def test_round_trip_payload_and_hash_stability():
    original = record()
    restored = from_payload(original.payload())
    assert restored == original
    assert restored.record_hash == original.record_hash


def test_parameters_are_deeply_immutable_and_payloads_are_isolated():
    original = record(parameters={"nested": {"combo_indices": [0, 1]}})
    payload = original.payload()
    payload["parameters"]["nested"]["combo_indices"][0] = 9
    assert original.parameters["nested"]["combo_indices"] == (0, 1)
    with pytest.raises(TypeError):
        original.parameters["nested"]["combo_indices"] = (2, 3)


def test_registry_resolution_rejects_mutated_record_with_stale_hash():
    registry = validate_registry([record()])
    registry["records"][0]["parameters"]["seed"] = 8
    with pytest.raises(ValueError, match="record hash mismatch"):
        resolve_registry_ref(
            registry,
            {
                "model_id": "same_aggregate_different_combo_seat0",
                "revision": "v1",
            },
        )


def test_changed_perturbation_requires_reason():
    with pytest.raises(ValueError, match="adjustment reason"):
        record(effective_perturbation=0.04)


def test_downstream_reference_resolves_exact_immutable_revision():
    older = record(revision="v1")
    newer = record(
        revision="v2",
        requested_perturbation=0.05,
        effective_perturbation=0.03781450566,
        adjustment_reason="clipped",
    )
    registry = validate_registry([older, newer])
    assert (
        resolve_registry_ref(
            registry,
            {
                "model_id": "same_aggregate_different_combo_seat0",
                "revision": "v2",
            },
        )["record_hash"]
        == newer.record_hash
    )
    with pytest.raises(ValueError, match="resolve exactly once"):
        resolve_registry_ref(
            registry,
            {
                "model_id": "same_aggregate_different_combo_seat0",
                "revision": "v3",
            },
        )


def test_checked_in_historical_registry_keeps_both_behavior_revisions():
    artifact = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "strategy_generalization"
        / "results"
        / "opponent-model-registry-v1.json"
    )
    registry = __import__("json").loads(artifact.read_text())
    records = registry["records"]
    versions = {(entry["model_id"], entry["revision"]): entry for entry in records}
    old = versions[("same_aggregate_different_combo_seat0", "v1")]
    new = versions[("same_aggregate_different_combo_seat0", "v2")]
    assert old["full_policy_artifact_hash"].endswith(
        "732d0536ab8a9363824ed0d3d083cafd521b0bf0f52c19d9235c46eb798d3549"
    )
    assert new["full_policy_artifact_hash"].endswith(
        "fe9d4cadd952629f964fae332e09c66ca6886e3b61fa6dfe80b02f4e123a333a"
    )
    assert old["behavioral_policy_hash"] != new["behavioral_policy_hash"]


def test_policy_hash_resolves_to_unique_revision():
    artifact = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "strategy_generalization"
        / "results"
        / "opponent-model-registry-v1.json"
    )
    registry = __import__("json").loads(artifact.read_text())
    aggregate = next(
        item
        for item in registry["records"]
        if item["model_id"] == "same_aggregate_different_combo_seat0"
        and item["revision"] == "v1"
    )
    assert reference_for_policy_hash(
        registry, aggregate["full_policy_artifact_hash"]
    ) == {
        "model_id": "same_aggregate_different_combo_seat0",
        "revision": "v1",
    }
    with pytest.raises(ValueError, match="exactly one"):
        reference_for_policy_hash(registry, "sha256:unknown")


def test_consumer_manifest_marks_only_verified_adoptions_as_migrated():
    root = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "strategy_generalization"
        / "results"
    )
    manifest = __import__("json").loads(
        (root / "opponent-model-consumer-manifest-v1.json").read_text()
    )
    consumers = {item["pull_request"]: item for item in manifest["consumers"]}
    assert consumers[707]["status"] == "MIGRATED"
    assert consumers[707]["revision"] == "v1"
    assert consumers[708]["status"] == "PENDING_BRANCH_SYNC"
    assert consumers[708]["revision"] == "v2"
    assert consumers[709]["status"] == "PENDING_BRANCH_SYNC"
    assert consumers[717]["status"] == "HISTORICAL_INPUT_ONLY"
    assert consumers[719]["status"] == "HISTORICAL_INPUT_ONLY"
    assert consumers[717]["registry_v2_experiment"] == "PENDING_NEW_VERIFIED_EV_MATRIX"
    assert (
        consumers[719]["source_matrix_sha256"]
        == "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8"
    )


def test_full_declared_registry_has_eight_v1_models_and_preserves_behavior_duplicate():
    root = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "strategy_generalization"
        / "results"
    )
    report = __import__("json").loads(
        (root / "opponent-robustness-v1.json").read_text()
    )
    registry = build_registry_from_robustness_report(report)
    assert len(registry["records"]) == 8
    identities = {
        item["model_id"]: item["behavioral_policy_hash"] for item in registry["records"]
    }
    assert [
        "certified_transfer_seat0",
        "target_category_argmax_seat0",
    ] in duplicate_groups(identities)


def test_registry_builder_rejects_changed_policy_rows_with_stale_hash():
    root = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "strategy_generalization"
        / "results"
    )
    report = __import__("json").loads(
        (root / "opponent-robustness-v1.json").read_text()
    )
    profile = report["opponent_model_policy_documents"]["target_solver_seat0"]
    profile["decisions"][0]["probabilities"][0][0] += 0.01
    with pytest.raises(ValueError, match="policy hash is stale"):
        build_registry_from_robustness_report(report)


def test_downstream_registry_overlays_resolve_all_model_revisions():
    root = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "strategy_generalization"
        / "results"
    )
    registry = __import__("json").loads(
        (root / "opponent-model-registry-v1.json").read_text()
    )
    for path in (
        root / "model-registry-v2" / "multimodel-regions-registry-v2.json",
        root / "model-registry-v2" / "economic-break-even-registry-v2.json",
    ):
        binding = __import__("json").loads(path.read_text())
        assert (
            binding["registry_sha256"]
            == __import__("hashlib")
            .sha256((root / "opponent-model-registry-v1.json").read_bytes())
            .hexdigest()
        )
        assert (
            binding["status"]
            == "SUPPLEMENTAL_BINDING_AWAITING_DOWNSTREAM_REPORT_REGENERATION"
        )
        for reference in binding["models"]:
            resolved = resolve_registry_ref(
                registry,
                {"model_id": reference["model_id"], "revision": reference["revision"]},
            )
            assert (
                resolved["behavioral_policy_hash"]
                == reference["behavioral_policy_hash"]
            )


def test_seat_one_aggregate_policy_has_distinct_registered_identity():
    root = (
        Path(__file__).resolve().parents[1]
        / "research"
        / "strategy_generalization"
        / "results"
    )
    registry = __import__("json").loads(
        (root / "opponent-model-registry-v1.json").read_text()
    )
    record = resolve_registry_ref(
        registry,
        {
            "model_id": "same_aggregate_different_combo_seat1",
            "revision": "v2",
        },
    )
    assert record["opponent_seat"] == 1
    assert record["effective_perturbation"] == pytest.approx(0.011631814323368846)
    assert record["full_policy_artifact_hash"].endswith(
        "b66616313e6a06dcff105ceae2ec784e2e2be212d8e9283b117fdcd7928bc652"
    )
    assert record["behavioral_policy_hash"].endswith(
        "0d02f6d3ffbc46f95c7f7dc7648954210c6b5a144c01a22c2205047a922b0cde"
    )


@pytest.mark.parametrize("advertised", [None, ""])
def test_registry_resolution_requires_the_record_hash(advertised):
    registry = validate_registry([record()])
    entry = registry["records"][0]
    entry["parameters"]["seed"] = 8
    if advertised is None:
        del entry["record_hash"]
    else:
        entry["record_hash"] = advertised
    reference = {"model_id": entry["model_id"], "revision": entry["revision"]}
    with pytest.raises(ValueError, match="record hash"):
        resolve_registry_ref(registry, reference)
    with pytest.raises(ValueError, match="record hash"):
        reference_for_policy_hash(registry, entry["full_policy_artifact_hash"])


def test_range_hashes_are_isolated_from_constructor_inputs():
    ranges = ["sha256:r0", "sha256:r1"]
    original = record(range_hashes=ranges)
    sealed = original.record_hash
    ranges[0] = "sha256:changed"
    assert original.range_hashes == ("sha256:r0", "sha256:r1")
    assert original.record_hash == sealed


@pytest.mark.parametrize("ranges", [[], ["sha256:r0", ""], ["sha256:r0", None]])
def test_registry_rejects_invalid_range_hashes(ranges):
    with pytest.raises(ValueError, match="range hashes"):
        record(range_hashes=ranges)
