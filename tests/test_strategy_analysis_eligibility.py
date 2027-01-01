#!/usr/bin/env python3
"""Validate the versioned strategy-analysis eligibility examples."""

from __future__ import annotations

import json
from pathlib import Path

FIXTURE = Path(__file__).with_name("fixtures") / (
    "strategy_analysis_eligibility_v1.json"
)
REQUIRED_EXAMPLES = {
    "concrete_native_plo4_decision",
    "frequency_only_row",
    "abstraction_key",
    "unsupported_mapping",
    "estimated_action_value_vector",
}
BIT_ORDER = (
    "incomplete_context",
    "context_artifacts_unverified",
    "incomplete_rows",
    "actions_not_canonical",
    "unsupported_action_mapping",
    "abstraction_only",
    "unverified_weights",
    "no_positive_reach",
    "conditional_ev_unavailable",
    "partial_conditional_ev",
    "ev_uncertainty_incomplete",
    "monker_provenance_unverified",
    "ev_units_or_provenance_unverified",
    "full_tree_transitions_unverified",
)


def classify(profile: dict) -> dict:
    """Independent reference for the eligibility rules in the guide."""
    display_reasons: set[str] = set()
    if not profile["context_complete"]:
        display_reasons.add("incomplete_context")
    if not profile["actions_canonical"]:
        display_reasons.add("actions_not_canonical")
    if not profile["action_mapping_supported"]:
        display_reasons.add("unsupported_action_mapping")
    if profile["rows_read"] != profile["rows_expected"]:
        display_reasons.add("incomplete_rows")
    display = not display_reasons

    reasons = set(display_reasons)
    if profile["weight_kind"] == "unit_fallback_unverified":
        reasons.add("unverified_weights")
    if profile["rows_positive_reach"] == 0:
        reasons.add("no_positive_reach")
    weighted = (
        display
        and profile["weight_kind"] != "unit_fallback_unverified"
        and profile["rows_positive_reach"] > 0
    )

    if profile["hand_mapping"] != "concrete_mask":
        reasons.add("abstraction_only")
    if not profile["context_artifacts_verified"]:
        reasons.add("context_artifacts_unverified")
    if (
        profile["ev_kind"] != "conditional_action"
        or profile["rows_with_conditional_ev"] == 0
    ):
        reasons.add("conditional_ev_unavailable")
    elif profile["rows_with_conditional_ev"] != profile["rows_read"]:
        reasons.add("partial_conditional_ev")
    if (
        profile["ev_kind"] == "conditional_action"
        and profile["rows_with_conditional_ev"] > 0
        and profile["rows_with_ev_uncertainty"]
        != profile["rows_with_conditional_ev"]
    ):
        reasons.add("ev_uncertainty_incomplete")
    if not profile["ev_units_present"] or not profile["ev_provenance_verified"]:
        reasons.add("ev_units_or_provenance_unverified")
    if (
        profile["monker_source"]
        and profile["monker_decoder_version"] != 2
    ):
        reasons.add("monker_provenance_unverified")
    if not profile["full_tree_transitions_verified"]:
        reasons.add("full_tree_transitions_unverified")

    monker_verified = (
        not profile["monker_source"]
        or profile["monker_decoder_version"] == 2
    )
    economic = (
        weighted
        and profile["hand_mapping"] == "concrete_mask"
        and profile["context_artifacts_verified"]
        and profile["ev_kind"] == "conditional_action"
        and profile["ev_units_present"]
        and profile["ev_provenance_verified"]
        and profile["rows_with_conditional_ev"] == profile["rows_read"]
        and profile["rows_with_ev_uncertainty"]
        == profile["rows_with_conditional_ev"]
        and monker_verified
    )
    full_tree = (
        display
        and profile["hand_mapping"] == "concrete_mask"
        and profile["context_artifacts_verified"]
        and profile["full_tree_transitions_verified"]
        and monker_verified
    )
    return {
        "display": display,
        "weighted_aggregation": weighted,
        "economic_grading": economic,
        "full_tree_navigation": full_tree,
        "refusal_reasons": [
            name for name in BIT_ORDER if name in reasons
        ],
    }


def main() -> int:
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert document["schema"] == "pe-strategy-analysis-eligibility-examples/v1"
    assert document["analysis_row_schema"] == "pe-strategy-analysis-row/v1"
    assert document["capabilities"] == [
        "display",
        "weighted_aggregation",
        "economic_grading",
        "full_tree_navigation",
    ]
    assert document["refusal_reasons"] == list(BIT_ORDER)
    examples = document["examples"]
    assert isinstance(examples, list) and examples
    ids = [example["id"] for example in examples]
    assert len(ids) == len(set(ids)), "example ids must be unique"
    assert REQUIRED_EXAMPLES.issubset(ids)
    for example in examples:
        profile = example["input"]
        assert isinstance(profile, dict)
        assert profile["rows_expected"] > 0
        assert profile["rows_read"] <= profile["rows_expected"]
        assert profile["rows_positive_reach"] <= profile["rows_read"]
        assert profile["rows_with_conditional_ev"] <= profile["rows_read"]
        assert (
            profile["rows_with_ev_uncertainty"]
            <= profile["rows_with_conditional_ev"]
        )
        computed = classify(profile)
        assert computed == example["expected"], (
            f"{example['id']}: expected {example['expected']}, "
            f"computed {computed}"
        )
        assert set(computed["refusal_reasons"]).issubset(
            set(document["refusal_reasons"])
        )
    print(f"test_strategy_analysis_eligibility: OK ({len(examples)} examples)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
