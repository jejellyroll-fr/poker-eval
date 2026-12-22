from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from multi_context_generalization import (
    MultiContextError,
    run,
    summarize_transfer_report,
)


def test_existing_transfer_pairs_are_reported_with_explicit_support(tmp_path: Path):
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    first = run(source)
    second = run(source)
    assert first == second
    assert first["summary"] == {
        "pair_count": 4,
        "supported_count": 3,
        "unsupported_count": 1,
        "source_context_count": 4,
        "target_context_count": 2,
        "mean_supported_delta_nashconv_chips": pytest.approx(67.2168776229, abs=1e-10),
    }
    unsupported = next(pair for pair in first["pairs"] if pair["status"] == "unsupported")
    assert unsupported["unsupported_reason"] == "uncovered_target_made_categories"
    assert unsupported["candidate_nashconv_chips"] is None
    assert unsupported["candidate_certificate"] is None
    assert unsupported["coverage"]["uncovered_categories"] == [5, 7]
    assert first["split_protocol"]["held_out_claim"] is False
    for pair in first["pairs"]:
        assert pair["additional_families"]["constant_action"].startswith("unsupported")
        assert pair["coverage"]["total_combo_columns"] == 80
        if pair["status"] == "supported":
            assert pair["mapped_node_count"] == 20
            assert pair["mapping_ids"]
            assert pair["candidate_certificate"]["policy_value_chips"] is None
            assert pair["candidate_certificate"]["best_response_value_chips"] is None
            assert pair["candidate_certificate"]["best_response_gap_chips"]
            assert pair["economic_values"]["source_policy_value_chips"] is None


def test_supported_pair_rejects_stale_target_certificate_tree():
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    report = json.loads(source.read_text())
    altered = copy.deepcopy(report)
    pair = next(item for item in altered["experiments"] if item["status"] == "supported")
    pair["target_profile"]["tree_hash"] = "sha256:" + "0" * 64
    with pytest.raises(MultiContextError, match="target tree provenance"):
        summarize_transfer_report(altered, "a" * 64)
