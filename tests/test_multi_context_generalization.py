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
        "mean_supported_delta_nashconv_transferred_minus_target_solver_chips": (
            pytest.approx(67.2168776229, abs=1e-10)
        ),
    }
    unsupported = next(pair for pair in first["pairs"] if pair["status"] == "unsupported")
    assert unsupported["unsupported_reason"] == "uncovered_target_made_categories"
    assert unsupported["candidate_nashconv_chips"] is None
    assert unsupported["candidate_certificate"] is None
    assert unsupported["nashconv_baselines"]["candidate_transfer_chips"] is None
    assert unsupported["nashconv_baselines"]["target_solver_chips"] == pytest.approx(
        11.978816418136029
    )
    assert unsupported["target_certificate"]["verdict"] == "certified"
    assert unsupported["coverage"]["uncovered_categories"] == [5, 7]
    assert unsupported["additional_families"]["target_category_argmax"].startswith(
        "available_for_target_context_only"
    )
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
    with pytest.raises(MultiContextError, match="tree provenance"):
        summarize_transfer_report(altered, "a" * 64)


@pytest.mark.parametrize("field", ["tree_hash", "strategy_hash"])
def test_missing_matching_identities_do_not_certify(field):
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    report = json.loads(source.read_text())
    profile = report["experiments"][0]["target_profile"]
    profile[field] = None
    profile["certificate"][field] = None
    with pytest.raises(MultiContextError, match="SHA-256 identity"):
        summarize_transfer_report(report, "a" * 64)


@pytest.mark.parametrize("field,value", [
    ("total_combo_columns", "eighty"),
    ("changed_combo_columns", -1),
    ("uncovered_rows", 81),
    ("uncovered_categories", ["five"]),
])
def test_malformed_coverage_raises_domain_error(field: str, value):
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    report = json.loads(source.read_text())
    report["experiments"][0][field] = value
    with pytest.raises(MultiContextError):
        summarize_transfer_report(report, "a" * 64)


@pytest.mark.parametrize("field", ["strategy_hash", "range_hashes"])
def test_supported_pair_rejects_candidate_certificate_for_another_policy(field: str):
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    report = json.loads(source.read_text())
    experiment = next(item for item in report["experiments"] if item["status"] == "supported")
    certificate = experiment["transferred_profile"]["certificate"]
    if field == "strategy_hash":
        certificate[field] = "sha256:" + "0" * 64
    else:
        certificate[field] = list(reversed(certificate[field]))
    with pytest.raises(MultiContextError, match="provenance"):
        summarize_transfer_report(report, "a" * 64)


@pytest.mark.parametrize("mutation,pattern", [
    ("negative_br", "negative BR"),
    ("nashconv_mismatch", "NashConv disagrees"),
    ("exploitability_mismatch", "exploitability disagrees"),
])
def test_certificate_rejects_negative_or_inconsistent_br_metrics(mutation, pattern):
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    report = json.loads(source.read_text())
    pair = next(item for item in report["experiments"] if item["status"] == "supported")
    certificate = pair["target_profile"]["certificate"]
    if mutation == "negative_br":
        certificate["br_gap_chips"][0] = -1.0
    elif mutation == "nashconv_mismatch":
        certificate["nashconv_chips"] += 1.0
    else:
        certificate["exploitability_chips"] += 1.0
    with pytest.raises(MultiContextError, match=pattern):
        summarize_transfer_report(report, "a" * 64)


@pytest.mark.parametrize("bad_report", [None, {"schema": "pe-strategy-generalization-complete-policy-transfer/v1", "experiments": [None]}])
def test_malformed_report_entries_raise_domain_errors(bad_report):
    with pytest.raises(MultiContextError):
        summarize_transfer_report(bad_report, "a" * 64)


def test_missing_experiment_id_raises_domain_error():
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    report = json.loads(source.read_text())
    del report["experiments"][0]["experiment_id"]
    with pytest.raises(MultiContextError, match="experiment_id"):
        summarize_transfer_report(report, "a" * 64)


@pytest.mark.parametrize("field", ["strategy_hash", "range_hashes"])
def test_any_pair_rejects_target_certificate_for_another_policy(field: str):
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    report = json.loads(source.read_text())
    experiment = report["experiments"][1]
    certificate = experiment["target_profile"]["certificate"]
    if field == "strategy_hash":
        certificate[field] = "sha256:" + "0" * 64
    else:
        certificate[field] = list(reversed(certificate[field]))
    with pytest.raises(MultiContextError, match="provenance"):
        summarize_transfer_report(report, "a" * 64)


@pytest.mark.parametrize("nodes", [[None], ["node"], 5, {"mapping_id": "m"}])
def test_malformed_nodes_raise_domain_errors(nodes):
    source = ROOT / "research" / "strategy_generalization" / "results" / \
        "solver-complete-policy-transfer-canonical-v2.json"
    report = json.loads(source.read_text())
    report["experiments"][0]["nodes"] = nodes
    with pytest.raises(MultiContextError, match="nodes must be a list of objects"):
        summarize_transfer_report(report, "a" * 64)


def test_rejects_reports_that_would_distort_the_summary() -> None:
    base = json.loads((ROOT / "research" / "strategy_generalization" / "results" /
                       "solver-complete-policy-transfer-canonical-v2.json").read_text())
    cases = (
        (lambda e: e.append(copy.deepcopy(e[0])), "repeats an experiment_id"),
        (lambda e: e[0].update(uncovered_rows=1), "cover every target combo"),
        (lambda e: e[0].update(uncovered_categories=[3]), "cover every target combo"),
        (lambda e: [e[0].pop(key) for key in (
            "total_combo_columns", "changed_combo_columns", "uncovered_rows")],
         "cover every target combo"),
        (lambda e: e[0]["source_profile"].update(certificate_nashconv_chips=-5),
         "nonnegative"),
        (lambda e: e[0]["source_profile"].update(certificate_nashconv_chips=10 ** 400),
         "finite numeric"),
    )
    for mutate, message in cases:
        report = copy.deepcopy(base)
        mutate(report["experiments"])
        with pytest.raises(MultiContextError, match=message):
            summarize_transfer_report(report, "0" * 64)
