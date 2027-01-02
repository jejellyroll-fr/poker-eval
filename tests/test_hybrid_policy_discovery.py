import csv
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from certify_hybrid_policy_discovery import _write_summary_files
from hybrid_policy_discovery import (
    INTERVENTIONS,
    _read_json,
    build_hybrid_candidates,
    build_report,
    evaluate_hybrid_matrix,
    verify_registry_v2_control_rows,
    write_artifacts,
    write_registry_v2_hybrid_artifacts,
)
from opponent_robustness import load_fixture
from solver_profile_rows import parse_weighted_range
from solver_profiles import SolverProfileError


@pytest.mark.parametrize("payload", ['{"x":1,"x":2}', '{"x":NaN}', '{"x":1e9999}', '[]'])
def test_hybrid_input_json_uses_strict_policy(tmp_path, payload):
    path = tmp_path / "input.json"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(SolverProfileError, match="invalid hybrid input JSON"):
        _read_json(path)


def test_hybrid_matrix_rejects_missing_intervention_subsets():
    with pytest.raises(SolverProfileError, match="all eight subsets"):
        evaluate_hybrid_matrix({}, {}, {"opponent": {}}, ("", ""))


def test_historical_model_order_matches_published_v4_matrix():
    published = (ROOT / "research/strategy_generalization/results/"
                 "hybrid-policy-discovery-v4/hybrid-policy-ev-matrix-v4.json")
    assert build_report(ROOT)["model_set"] == json.loads(published.read_text())["model_set"]


def test_zero_reach_flags_match_every_intervention():
    report = build_report(ROOT)
    flags = []
    for candidate in report["intervention_provenance"].values():
        for model in candidate["attribution_by_model"].values():
            for intervention in model.get("interventions", {}).values():
                flags.append(intervention["zero_reach"])
                assert intervention["zero_reach"] is (intervention["reach_probability"] == 0.0)
    assert any(flags) and not all(flags)


def test_registry_v2_rejects_mismatched_full_policy_identity(monkeypatch):
    import hybrid_policy_discovery as discovery

    original = discovery._read_json

    def altered_report(path):
        document = original(path)
        if path.name == "matrix-report.json":
            document["opponent_set"][0]["full_policy_artifact_hash"] = "invalid"
        return document

    monkeypatch.setattr(discovery, "_read_json", altered_report)
    registry = ROOT / "research/strategy_generalization/results/registry-ev-matrix-v2"
    with pytest.raises(SolverProfileError, match="registry full policy identity differs"):
        discovery.load_registry_v2_opponents(ROOT, registry)


def test_reach_uses_the_hero_seats_ordered_weighted_combos():
    from hybrid_policy_discovery import _policy_node_combo_reach_probability

    manifest = {"nodes": [
        {"id": 0, "player": 0, "actions": [{"child": 1}, {"child": 2}]},
        {"id": 1, "terminal": True},
        {"id": 2, "terminal": True},
    ]}
    profile = {"decisions": [{"node": 0, "probabilities": [[1.0, 0.0], [0.0, 1.0]]}]}
    ranges = ("AsAhKsKh:1,QsQhJsJh:3", "AcAdKcKd:1,TcTd9c9d:1")
    seat0 = _policy_node_combo_reach_probability(manifest, profile, ranges, hero_seat=0)
    seat1 = _policy_node_combo_reach_probability(manifest, profile, ranges, hero_seat=1)
    # Range parsing orders physical combos by card identity.
    assert seat0["0"] == pytest.approx({"0": 0.75, "1": 0.25})
    assert seat0["1"] == pytest.approx({"0": 0.75, "1": 0.0})
    assert seat1["0"] == pytest.approx({"0": 0.5, "1": 0.5})
    assert seat1["1"] == pytest.approx({"0": 0.375, "1": 0.375})


@pytest.mark.parametrize("corruption", ["duplicate_node", "duplicate_decision", "short_row",
                                        "unnormalized", "nonfinite", "invalid_actor"])
def test_reach_rejects_malformed_policy_even_for_unvisited_combos(corruption):
    import copy
    from hybrid_policy_discovery import _policy_node_combo_reach_probability

    manifest = {"nodes": [
        {"id": 0, "player": 0, "actions": [{"child": 1}, {"child": 2}]},
        {"id": 1, "terminal": True}, {"id": 2, "terminal": True},
    ]}
    profile = {"decisions": [{"node": 0, "probabilities": [[1.0, 0.0], [0.0, 1.0]]}]}
    if corruption == "duplicate_node":
        manifest["nodes"].append(copy.deepcopy(manifest["nodes"][1]))
    elif corruption == "duplicate_decision":
        profile["decisions"].append(copy.deepcopy(profile["decisions"][0]))
    elif corruption == "short_row":
        profile["decisions"][0]["probabilities"][0].pop()
    elif corruption == "unnormalized":
        profile["decisions"][0]["probabilities"][1][1] = 0.5
    elif corruption == "nonfinite":
        profile["decisions"][0]["probabilities"][1][1] = float("nan")
    else:
        manifest["nodes"][0]["player"] = 2
    with pytest.raises(SolverProfileError):
        _policy_node_combo_reach_probability(
            manifest, profile, ("AsAhKsKh:1,QsQhJsJh:3", "AcAdKcKd:1,TcTd9c9d:1"), hero_seat=1
        )


def test_hybrid_attribution_uses_the_declared_hero_seat(monkeypatch):
    import hybrid_policy_discovery as discovery

    original = discovery._policy_node_combo_reach_probability
    seats = []

    def record_seat(*args, hero_seat, **kwargs):
        seats.append(hero_seat)
        return original(*args, hero_seat=hero_seat, **kwargs)

    monkeypatch.setattr(discovery, "_policy_node_combo_reach_probability", record_seat)
    report = discovery.build_report(ROOT)
    assert seats
    assert set(seats) == {report["hero_seat"]} == {1}


def test_hybrid_candidates_are_complete_hash_bound_and_cover_all_subsets():
    _manifest, target, _mixed, argmax, transfer, ranges = load_fixture(ROOT)
    hands = parse_weighted_range(ranges[1], "range1")
    candidates, provenance = build_hybrid_candidates(
        target, argmax, transfer, ["".join(row["cards"]) for row in hands]
    )

    assert set(candidates) == {"none", "A", "B", "C", "AB", "AC", "BC", "ABC"}
    assert set(provenance) == set(candidates)
    assert len({profile["strategy_hash"] for profile in candidates.values()}) == len(candidates)
    for subset, profile in candidates.items():
        assert profile["strategy_hash"] == provenance[subset]["result_policy_hash"]
        for row in profile["decisions"]:
            assert len(row["probabilities"]) == len(row["action_ids"])
            for combo in range(profile["combo_width"]):
                values = [action[combo] for action in row["probabilities"]]
                assert all(0 <= value <= 1 for value in values)
                assert sum(values) == pytest.approx(1.0, abs=1e-9)


def test_hybrid_cells_match_declared_order_and_reject_swapped_ranges():
    manifest, target, _mixed, argmax, transfer, ranges = load_fixture(ROOT)
    hands = parse_weighted_range(ranges[1], "range1")
    ordered = ["".join(row["cards"]) for row in hands]
    build_hybrid_candidates(target, argmax, transfer, ordered)
    swapped = ordered.copy()
    swapped[2], swapped[3] = swapped[3], swapped[2]
    with pytest.raises(SolverProfileError, match="ordered combo identity"):
        build_hybrid_candidates(target, argmax, transfer, swapped)
    candidates, _ = build_hybrid_candidates(target, argmax, transfer, ordered)
    report = json.loads(
        (ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json")
        .read_text()
    )
    with pytest.raises(SolverProfileError, match="frozen ordered fixture ranges"):
        evaluate_hybrid_matrix(
            manifest, candidates, report["opponent_model_policy_documents"],
            (ranges[1], ranges[0]),
        )


@pytest.mark.parametrize("control_ids", [None, (), ("target_solver", "certified_transfer")])
def test_hybrid_matrix_evaluates_without_the_optional_argmax_control(control_ids):
    manifest, target, _mixed, argmax, transfer, ranges = load_fixture(ROOT)
    hands = parse_weighted_range(ranges[1], "range1")
    candidates, _ = build_hybrid_candidates(
        target, argmax, transfer, ["".join(row["cards"]) for row in hands]
    )
    models = {"certified_transfer_seat0": transfer}
    controls = {"target_solver": target, "certified_transfer": transfer}
    references = None if control_ids is None else {key: controls[key] for key in control_ids}

    report = evaluate_hybrid_matrix(
        manifest, candidates, models, ranges, reference_candidates=references
    )
    with_argmax = evaluate_hybrid_matrix(
        manifest, candidates, models, ranges,
        reference_candidates={**controls, "target_category_argmax": argmax},
    )

    matrix = report["candidate_ev_by_model_chips"]
    assert set(matrix) == set(candidates) | set(control_ids or ())
    for candidate_id, row in matrix.items():
        delta = report["delta_vs_argmax_chips"][candidate_id]["certified_transfer_seat0"]
        assert delta == row["certified_transfer_seat0"] - matrix["none"]["certified_transfer_seat0"]
        # The no-intervention row stands in for the argmax control, so the
        # signed deltas must match those computed with the control present.
        assert delta == pytest.approx(
            with_argmax["delta_vs_argmax_chips"][candidate_id]["certified_transfer_seat0"],
            abs=1e-9,
        )
    assert "no-intervention" in report["delta_semantics"]
    assert with_argmax["delta_semantics"] == (
        "signed candidate root EV minus target_category_argmax root EV, in chips"
    )


def test_historical_eight_model_matrix_and_original_controls_recompute():
    report = build_report(ROOT)
    matrix = report["candidate_ev_by_model_chips"]
    assert len(report["model_set"]) == 8
    assert set(matrix) == {
        "none", "A", "B", "C", "AB", "AC", "BC", "ABC",
        "target_solver", "target_category_argmax", "certified_transfer",
    }
    assert all(len(matrix[candidate]) == 8 for candidate in matrix)
    deltas = report["delta_vs_argmax_chips"]
    assert deltas == report["absolute_delta_vs_argmax_chips"]
    for candidate, models in matrix.items():
        for model, ev in models.items():
            assert deltas[candidate][model] == pytest.approx(
                ev - matrix["target_category_argmax"][model], abs=1e-12
            )
    assert deltas["target_solver"]["target_solver_seat0"] == pytest.approx(
        -8.711897919231683, abs=1e-12
    )
    assert deltas["certified_transfer"]["target_solver_seat0"] == pytest.approx(
        -2.114685186667371, abs=1e-12
    )
    candidate_ids = tuple(matrix)
    expected_dominance = set()
    for left in candidate_ids:
        for right in candidate_ids:
            if left == right:
                continue
            differences = {model: matrix[left][model] - matrix[right][model]
                           for model in report["model_set"]}
            if all(value >= -1e-10 for value in differences.values()):
                expected_dominance.add((
                    left, right,
                    tuple(model for model, value in differences.items() if value > 1e-10),
                ))
    actual_dominance = {
        (row["dominant"], row["dominated"], tuple(row["strict_models"]))
        for row in report["weak_dominance"]
    }
    assert len(candidate_ids) == 11
    assert actual_dominance == expected_dominance
    assert report["weak_dominance"]
    assert all(row["result_policy_hash"] == row["full_policy_document"]["strategy_hash"]
               for row in report["intervention_provenance"].values())


def test_summary_outputs_use_recomputed_signed_deltas(tmp_path):
    report = build_report(ROOT)
    report["native_certificates"] = {"certificates": [],
                                     "native_certificate_count": 0,
                                     "max_abs_python_vs_native_root_delta_chips": 0.0}
    _write_summary_files(report, tmp_path)
    with (tmp_path / "hybrid-policy-ev-matrix.csv").open(encoding="utf-8") as handle:
        rows = {(row["candidate"], row["opponent_model"]): row
                for row in csv.DictReader(handle)}
    assert float(rows[("target_solver", "target_solver_seat0")]
                 ["delta_vs_argmax_chips"]) == pytest.approx(-8.711897919231683)
    assert "target_solver" in (tmp_path / "hybrid-policy-ev-matrix.md").read_text()
    attribution = tmp_path / "hybrid-policy-intervention-attribution.csv"
    assert attribution.exists()
    with attribution.open(encoding="utf-8") as handle:
        attribution_rows = list(csv.DictReader(handle))
    assert attribution_rows
    assert {row["intervention"] for row in attribution_rows} >= {"A", "B", "C"}
    assert "Intervention reach and marginal EV attribution" in (
        tmp_path / "hybrid-policy-ev-matrix.md"
    ).read_text()
    svg = (tmp_path / "hybrid-policy-ev-delta.svg").read_text()
    assert "target_solver" in svg
    assert "-8.7119" in svg


def test_intervention_coordinates_are_unique_and_retain_ordered_hand_ids():
    assert {row["hand"] for row in INTERVENTIONS.values()} == {
        "AcAhKcKh", "5c5d4h2c", "9h9d7s7h"
    }
    assert {(row["node"], row["combo"]) for row in INTERVENTIONS.values()} == {
        (0, 2), (3, 0), (3, 3)
    }
    assert {key: (row["from_action"], row["to_action"])
            for key, row in INTERVENTIONS.items()} == {
        "A": ("check", "bet:0.5"),
        "B": ("fold", "call"),
        "C": ("fold", "call"),
    }


def test_intervention_attribution_reports_policy_reach_and_marginal_ev():
    report = build_report(ROOT)
    model = report["model_set"][0]
    candidate = report["intervention_provenance"]["AB"]["attribution_by_model"][model]
    reach = candidate["intervention_reach_probability_by_node_and_hero_combo"]

    assert sum(reach["0"].values()) == pytest.approx(1.0, abs=1e-12)
    assert report["candidate_coverage_semantics"].startswith(
        "candidate_coverage is the number of serialized policy decision rows"
    )
    assert set(candidate["interventions"]) == {"A", "B"}
    for intervention_id in ("A", "B"):
        attribution = candidate["interventions"][intervention_id]
        assert 0.0 <= attribution["reach_probability"] <= 1.0
        assert attribution["zero_reach"] is (attribution["reach_probability"] == 0.0)
        without_intervention = "B" if intervention_id == "A" else "A"
        expected_delta = (
            report["candidate_ev_by_model_chips"]["AB"][model]
            - report["candidate_ev_by_model_chips"][without_intervention][model]
        )
        assert attribution["marginal_root_ev_delta_chips"] == pytest.approx(
            expected_delta, abs=1e-12
        )


def test_registry_v2_controls_match_certified_source_matrix():
    candidates = ("none", "target_category_argmax", "target_solver", "certified_transfer")
    sources = ("target_category_argmax", "target_category_argmax",
               "target_solver", "certified_transfer")
    expected = {name: 10.0 + index for index, name in enumerate(sources)}
    result = {
        "model_set": ["model0"],
        "candidate_ev_by_model_chips": {
            name: {"model0": expected[source]} for name, source in zip(candidates, sources)
        },
    }
    registry_report = {
        "candidate_by_opponent": {
            source: {
                "model0": {"independent_python_root_ev_chips_by_seat": [0.0, value]}
            }
            for source, value in {
                "target_category_argmax": expected["target_category_argmax"],
                "target_solver": expected["target_solver"],
                "certified_transfer": expected["certified_transfer"],
            }.items()
        }
    }
    verify_registry_v2_control_rows(result, registry_report)
    result["candidate_ev_by_model_chips"]["none"]["model0"] += 0.01
    with pytest.raises(SolverProfileError, match="registry control EV mismatch"):
        verify_registry_v2_control_rows(result, registry_report)


def test_v4_writers_bind_current_source_matrix_and_keep_versioned_names(tmp_path):
    registry_dir = ROOT / "research/strategy_generalization/results/registry-ev-matrix-v2"
    historical = write_artifacts(
        ROOT, tmp_path / "hybrid-policy-discovery-v4", generation="v4"
    )
    registry = write_registry_v2_hybrid_artifacts(
        ROOT, registry_dir, tmp_path / "hybrid-policy-discovery-v4-registry-v2",
        generation="v4",
    )
    source_matrix_sha = hashlib.sha256(
        (registry_dir / "matrix-report.json").read_bytes()
    ).hexdigest()

    assert historical["artifact_generation"] == "hybrid-policy-discovery-v4"
    assert registry["artifact_generation"] == "hybrid-policy-discovery-v4-registry-v2"
    assert registry["registry_source_matrix_sha256"] == source_matrix_sha
    assert (tmp_path / "hybrid-policy-discovery-v4" /
            "hybrid-policy-ev-matrix-v4.json").is_file()
    assert (tmp_path / "hybrid-policy-discovery-v4-registry-v2" /
            "hybrid-policy-ev-matrix-v4.json").is_file()


@pytest.mark.parametrize("version,frozen,corrected", [
    (1, "ddb5a27556ab7b2e5c1493e1bd9c9cbf57c9b7df1c5910f24c171bd2eca2663b",
     "8d205d7776b13cea"),
    (2, "8fd9337cd72067373babdeddf9e24cd0896fbcdf661a035ef47945257653efbc",
     "bddd2b9795b02c4e"),
])
def test_corrected_generation_supersedes_without_rewriting_the_frozen_one(
        version, frozen, corrected):
    results = ROOT / "research/strategy_generalization/results"
    name = f"hybrid-policy-ev-matrix-v{version}.json"
    old_dir = results / f"hybrid-policy-discovery-v{version}"
    new_dir = results / f"hybrid-policy-discovery-v{version}-corrected"
    old_bytes = (old_dir / name).read_bytes()
    new_bytes = (new_dir / name).read_bytes()
    assert hashlib.sha256(old_bytes).hexdigest() == frozen
    assert hashlib.sha256(new_bytes).hexdigest().startswith(corrected)
    old, new = json.loads(old_bytes), json.loads(new_bytes)
    assert new["candidate_ev_by_model_chips"] == old["candidate_ev_by_model_chips"]
    for row in new["native_certificates"]["certificates"]:
        certificate = row["certificate_path"]
        assert (new_dir / certificate).read_bytes() == (old_dir / certificate).read_bytes()

def test_ev_equivalence_groups_are_disjoint_and_order_independent():
    from research.strategy_generalization.hybrid_policy_discovery import summarize_candidate_economics

    matrix = {"A": {"m": 0.0}, "B": {"m": 0.75}, "C": {"m": 1.5}}
    _, groups = summarize_candidate_economics(matrix, ("m",), tolerance=1.0)
    _, reversed_groups = summarize_candidate_economics(dict(reversed(list(matrix.items()))),
                                                       ("m",), tolerance=1.0)
    assert groups == reversed_groups == [["A", "B"]]
    for tolerance in (-1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            summarize_candidate_economics(matrix, ("m",), tolerance=tolerance)
