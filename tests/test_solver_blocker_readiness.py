from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import solver_blocker_readiness as readiness

RESULTS = ROOT / "research" / "strategy_generalization" / "results"


def _read(name):
    return json.loads((RESULTS / name).read_text())


def _rows():
    return _read("solver-profile-rows-plo4-v4.json")


def _target_rows():
    return _read("solver-profile-rows-plo4-v3.json")


def _transfer():
    return _read("solver-complete-policy-transfer-plo4-v1.json")


def _persisted():
    return readiness.load_persisted_policies(RESULTS / "fixed-opponent-plo4-v1")


def _assess(transfer, persisted):
    return readiness.assess(_rows(), transfer, target_profile_rows=(_target_rows(),),
                            persisted_policies=tuple(persisted))


def test_checked_in_solver_rows_are_not_mislabeled_as_blocker_ablation():
    report = readiness.build_report(RESULTS)
    checked_in = _read("solver-blocker-readiness-plo4-v1.json")
    assert report == checked_in
    assert report["status"] == "PARTIAL"
    assert report["emitted_numerical_evidence"] is False
    assert report["reference_policy_status"].endswith(
        "(certified NashConv 1.79 to 11.98 chips), not equilibria")
    assert "per-combo conditional action EV rows for source profiles" in report["available_artifact_capabilities"]
    assert "per-combo source policy probabilities" in report["available_artifact_capabilities"]
    assert report["complete_transferred_policy_persisted"] is True
    coverage = report["source_profile_row_coverage"]
    assert coverage["profile_count"] == 2
    assert coverage["acting_seats"] == [0, 1]
    assert coverage["combo_row_count"] > 0
    assert coverage["includes_per_combo_reference_policy"] is True
    assert any("held-out" in item for item in report["blockers"])
    assert any("compatible opponent ranges" in item for item in report["required_unblockers"])


def test_incomplete_solver_rows_fail_closed():
    report = readiness.assess({"profiles": [{"nodes": [{"rows": []}]}]}, {})
    assert report["status"] == "INVALID"
    assert any("no combo rows" in item for item in report["invalid_evidence"])


def test_empty_profiles_and_empty_nodes_are_invalid_instead_of_vacuously_supported():
    assert readiness.assess({"profiles": []}, {})["status"] == "INVALID"
    empty_node = readiness.assess({"profiles": [{"profile_id": "empty", "nodes": []}]}, {})
    assert empty_node["status"] == "INVALID"
    assert empty_node["available_artifact_capabilities"] == []


def test_malformed_probability_and_conditional_ev_vectors_are_invalid():
    rows = {"profiles": [{"profile_id": "bad", "nodes": [{
        "node": 0, "player": 0, "action_ids": ["check", "bet"], "rows": [{
            "hand": "AsAhKsKh", "reach_weight": 1.0,
            "conditional_action_ev": [0.0],
            "action_probabilities": [0.5, 0.6],
        }],
    }]}]}
    report = readiness.assess(rows, {})
    assert report["status"] == "INVALID"
    assert any("conditional EVs" in item for item in report["invalid_evidence"])
    assert any("action probabilities" in item for item in report["invalid_evidence"])


def test_partial_or_empty_persisted_policy_does_not_count_as_complete():
    for inline in ({}, {"99999": [1.0]}):
        report = readiness.assess(_rows(), {"experiments": [{"transferred_policy_by_node": inline}]})
        assert report["status"] == "INVALID"
        assert report["complete_transferred_policy_persisted"] is False
        assert any("incomplete persisted policy" in item for item in report["invalid_evidence"])


def _supported_document(persisted):
    """The strategy document of the v4-profile0 transfer experiment."""
    experiment = _transfer()["experiments"][2]
    wanted = experiment["transferred_profile"]["strategy_hash"]
    return next(document for document in persisted if document["strategy_hash"] == wanted)


def _unknown_node(document):
    document["decisions"][0]["node"] = 99999


def _missing_node(document):
    document["decisions"].pop()


def _missing_combo(document):
    for row in document["decisions"][0]["probabilities"]:
        row.pop()


def _missing_action(document):
    document["decisions"][0]["probabilities"].pop()


def _renamed_action(document):
    document["decisions"][0]["action_ids"][0] = "fold"


def _wrong_seat(document):
    document["decisions"][0]["player"] = 1 - document["decisions"][0]["player"]


def _boolean_node(document):
    document["decisions"][0]["node"] = False


def _unnormalized_combo(document):
    document["decisions"][0]["probabilities"][0][0] += 0.25


def _foreign_range(document):
    document["range_hashes"].reverse()


def _no_decisions(document):
    document["decisions"] = []


def test_persisted_policy_must_cover_the_target_tree():
    persisted = _persisted()
    assert _assess(_transfer(), persisted)["complete_transferred_policy_persisted"] is True
    for mutate in (_unknown_node, _missing_node, _missing_combo, _missing_action,
                   _renamed_action, _wrong_seat, _boolean_node, _unnormalized_combo,
                   _foreign_range, _no_decisions):
        broken = copy.deepcopy(_supported_document(persisted))
        others = [d for d in persisted if d["strategy_hash"] != broken["strategy_hash"]]
        mutate(broken)
        report = _assess(_transfer(), [broken, *others])
        assert report["status"] == "INVALID", mutate.__name__
        assert report["complete_transferred_policy_persisted"] is False, mutate.__name__


def test_transfer_without_its_policy_document_or_target_tree_is_not_persisted():
    persisted = _persisted()
    wanted = _supported_document(persisted)["strategy_hash"]
    others = [d for d in persisted if d["strategy_hash"] != wanted]
    assert _assess(_transfer(), others)["complete_transferred_policy_persisted"] is False
    without_targets = readiness.assess(_rows(), _transfer(), persisted_policies=persisted)
    assert without_targets["complete_transferred_policy_persisted"] is False


def _declared_campaign():
    return {
        "policy_arms": list(readiness.REQUIRED_ARMS),
        "all_policies_complete": True,
        "opponent_models": list(readiness.REQUIRED_MODELS),
        "models_held_out": True,
        "shared_feature_tuning_coverage_budget": True,
    }


def test_campaign_labels_and_booleans_alone_establish_nothing():
    transfer = _transfer()
    transfer["blocker_ablation"] = _declared_campaign()
    report = _assess(transfer, _persisted())
    assert report["status"] == "PARTIAL"
    assert report["claim"] == "No solver-derived blocker-ablation result is available."
    assert len(report["blockers"]) == 3


def test_campaign_policies_are_checked_and_the_campaign_blocker_remains():
    persisted = _persisted()
    document = _supported_document(persisted)
    experiment = _transfer()["experiments"][2]
    campaign = _declared_campaign()
    campaign["target"] = {key: experiment["target_profile"][key]
                          for key in ("profile_id", "tree_hash")}
    campaign["arm_policies"] = {arm: document for arm in readiness.REQUIRED_ARMS}
    campaign["opponent_policies"] = {model: document for model in readiness.REQUIRED_MODELS}
    transfer = _transfer()
    transfer["blocker_ablation"] = campaign
    report = _assess(transfer, persisted)
    assert report["status"] == "PARTIAL"
    assert len(report["blockers"]) == 1
    assert "matched solver-derived blocker campaign" in report["blockers"][0]

    del campaign["arm_policies"]["nuts_only"]
    campaign["opponent_policies"]["worst_case"] = {"schema": "other"}
    report = _assess(transfer, persisted)
    assert report["status"] == "INVALID"
    assert any("missing nuts_only" in item for item in report["invalid_evidence"])
    assert any("worst_case" in item for item in report["invalid_evidence"])


def test_boolean_and_float_seats_and_unhashable_labels_are_invalid():
    for player in (True, 0.0):
        rows = _rows()
        rows["profiles"][0]["nodes"][0]["player"] = player
        report = readiness.assess(rows, {})
        assert report["status"] == "INVALID"
        assert any("invalid acting seat" in item for item in report["invalid_evidence"])
    report = readiness.assess(_rows(), {"blocker_ablation": {"opponent_models": [["nominal"]]}})
    assert report["status"] == "INVALID"


def test_policy_artifact_digests_are_verified_and_accept_a_crlf_checkout():
    source = RESULTS / "fixed-opponent-plo4-v1"
    with tempfile.TemporaryDirectory() as directory:
        copied = Path(directory) / "artifacts"
        shutil.copytree(source, copied)
        for path in copied.rglob("*.json"):
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        assert len(readiness.load_persisted_policies(copied)) == len(_persisted())
        tampered = next(copied.rglob("*certified_transfer-profile.json"))
        tampered.write_bytes(tampered.read_bytes() + b" ")
        try:
            readiness.load_persisted_policies(copied)
        except ValueError as error:
            assert "digest mismatch" in str(error)
        else:
            raise AssertionError("a tampered policy artifact was accepted")
