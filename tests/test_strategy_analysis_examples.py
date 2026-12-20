"""Versioned synthetic examples for strategy-analysis consumers."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "strategy-analysis-consumer" / "v1"
ROW_FILES = (
    "concrete-plo4-frequency-only.jsonl",
    "abstraction-key-frequency-only.jsonl",
    "estimated-action-ev.jsonl",
)


def _read_row(name: str) -> dict[str, object]:
    lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert isinstance(row, dict)
    return row


def test_versioned_rows_have_ordered_normalized_action_probabilities() -> None:
    for name in ROW_FILES:
        row = _read_row(name)
        context = row["decision_context"]
        actions = row["action_probabilities"]
        assert row["schema"] == "pe-strategy-analysis-row/v1"
        assert context["schema"] == "pe-strategy-context/v1"
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", context["decision_context_hash"])
        assert all(re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                   for digest in context["hashes"].values())
        assert len(actions) == context["legal_action_count"]
        descriptors = [item["action"] for item in actions]
        probabilities = [item["probability"] for item in actions]
        assert len(descriptors) == len(set(descriptors))
        assert all(math.isfinite(value) and 0 <= value <= 1 for value in probabilities)
        assert math.isclose(sum(probabilities), 1.0, abs_tol=1e-12)
        assert row["source_sha256"] == context["hashes"]["frozen_policy"]
        assert row["weight_kind"] == "unit_fallback_unverified"
        assert row["weight_semantics_status"] == "synthetic_unverified_fallback"
        assert row["context_identity_status"] == "complete_references_unverified"


def test_concrete_and_abstract_mappings_remain_distinct() -> None:
    concrete = _read_row("concrete-plo4-frequency-only.jsonl")
    abstract = _read_row("abstraction-key-frequency-only.jsonl")

    assert concrete["hand_mapping"] == "concrete_mask"
    assert concrete["hand_card_count"] == 4
    assert int(concrete["hand_id"], 0).bit_count() == 4
    assert int(concrete["hand_id"], 0) & int(concrete["decision_context"]["board_mask"], 0) == 0
    assert abstract["hand_mapping"] == "abstraction_key"
    assert "hand_card_count" not in abstract
    assert abstract["hand_id"] != concrete["hand_id"]


def test_estimated_ev_vector_is_complete_and_carries_uncertainty() -> None:
    row = _read_row("estimated-action-ev.jsonl")
    actions = row["action_probabilities"]

    assert row["conditional_action_ev_available"] is True
    assert row["conditional_action_ev_status"] == "bound_to_source_context_and_actions"
    assert row["conditional_action_ev_units"] == "bb"
    assert row["ev_source_digest_verified"] is False
    assert row["conditional_action_ev_provenance_sha256"].startswith("sha256:")
    assert all("conditional_action_ev" in item for item in actions)
    assert all("standard_error" in item for item in actions)
    assert all(math.isfinite(item["conditional_action_ev"]) for item in actions)
    assert all(math.isfinite(item["standard_error"]) and item["standard_error"] >= 0 for item in actions)


def test_expected_refusal_and_current_ev_gate_do_not_claim_capabilities() -> None:
    refusal = json.loads((FIXTURES / "unsupported-mapping.expected.json").read_text(encoding="utf-8"))
    gate = json.loads((FIXTURES / "preflop-action-ev-gate.expected.json").read_text(encoding="utf-8"))

    assert refusal["example_schema"] == "pe-strategy-analysis-capability-example/v1"
    assert refusal["expected_export"]["status"] == "unsupported"
    assert refusal["expected_export"]["analysis_row_emitted"] is False
    assert gate["manifest_excerpt"]["schema"] == "pe-preflop-action-ev/v1"
    assert gate["manifest_excerpt"]["trainer_compatible"] is False
    assert gate["manifest_excerpt"]["context_identity_complete"] is False
    assert gate["capabilities"]["economic_grading"] is False
    assert gate["capabilities"]["full_tree_navigation"] is False
