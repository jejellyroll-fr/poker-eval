#!/usr/bin/env python3
"""Exercise the solver v3, lock and #455 bridges for #531."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_strategic_constraints import (
    campaign,
    constraint,
    small_game,
    terminal,
    write_campaign,
)

from research.strategic_constraints.analysis_contract import (
    BRIDGE_SCHEMA,
    CONTEXT_HASH_ROLES,
    CONTEXT_SCHEMA,
    ELIGIBILITY_SCHEMA,
    REFUSAL_REASONS,
    ROW_SCHEMA,
    aggregate_eligibility,
    build_analysis_rows,
    canonicalize_action_descriptor,
    classify_eligibility,
    eligibility_document,
    rows_jsonl,
    rows_jsonl_sha256,
    solver_infoset_keys,
    stable_infoset_key,
)
from research.strategic_constraints.constrained_equilibrium import (
    CampaignError,
    parse_campaign,
    run_campaign,
)
from research.strategic_constraints.solver_bridge import (
    CampaignSolverV3Port,
    attach_contracts,
    build_frozen_policy_port,
    export_lock_records,
    export_solver_v3_port,
    frozen_policy_from_report,
    lock_contract_summary,
)

FIXTURE = ROOT / "research/strategic_constraints/fixtures/six_seat_nlhe_participation_v1.json"
SCHEMA_PATH = ROOT / "research/strategic_constraints/constraint_campaign.schema.json"
ELIGIBILITY_FIXTURE = ROOT / "tests/fixtures/strategy_analysis_eligibility_v1.json"
SCRIPT = ROOT / "research/strategic_constraints/constrained_equilibrium.py"


def expect_error(fragment: str, function, *args) -> None:
    try:
        function(*args)
    except (CampaignError, ValueError) as error:
        assert fragment in str(error), (fragment, str(error))
    else:
        raise AssertionError(f"expected failure with {fragment!r}")


def check_schema_and_eligibility() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    analysis = schema["properties"]["analysis"]
    assert analysis["additionalProperties"] is False
    descriptors = analysis["properties"]["action_descriptors"]
    assert descriptors["additionalProperties"]["maxLength"] == 63
    assert descriptors["propertyNames"] == {"$ref": "#/$defs/id"}

    fixture = json.loads(ELIGIBILITY_FIXTURE.read_text(encoding="utf-8"))
    assert fixture["analysis_row_schema"] == ROW_SCHEMA
    assert fixture["refusal_reasons"] == list(REFUSAL_REASONS)
    for example in fixture["examples"]:
        got = classify_eligibility(example["input"])
        expected = example["expected"]
        for capability in fixture["capabilities"]:
            assert got[capability] == expected[capability], example["id"]
        assert got["refusal_reasons"] == expected["refusal_reasons"], example["id"]
        document = eligibility_document(example["input"])
        assert document["schema"] == ELIGIBILITY_SCHEMA
        assert document["display"] == expected["display"]

    assert canonicalize_action_descriptor("fold") == "fold"
    assert canonicalize_action_descriptor("bet:1.50chip") == "bet:1.5chips"
    assert canonicalize_action_descriptor("raise_to:50%pot") == "raise_to:0.5pot"
    assert canonicalize_action_descriptor(
        "all_in_raise_by:2bb:no_reopen"
    ) == "all_in_raise_by:2bb:no_reopen"
    for bad in ("", "limp", "bet:0bb", "bet:-1bb", "bet:1.2.3bb", "all_in_call:x"):
        expect_error("", canonicalize_action_descriptor, bad)


def check_port_callbacks() -> None:
    campaign_data, _ = parse_campaign(FIXTURE)
    port = CampaignSolverV3Port(campaign_data)
    exported = export_solver_v3_port(campaign_data)
    assert exported["supported"] is True
    assert len(exported["infosets"]) == 11
    key_map = campaign_data["game"]["nodes"]
    assert port.root == "forced_sb"
    assert port.is_chance("forced_sb") is True
    assert port.is_terminal("forced_sb") is False
    assert port.chance_outcome_count("forced_sb") == 1
    assert port.chance_outcome_weight("forced_sb", 0) == 1.0
    assert port.apply_chance("forced_sb", 0) == key_map["forced_sb"]["child"]
    expect_error("one deterministic outcome", port.chance_outcome_weight, "forced_sb", 1)

    decision = "btn_node_2_ll_fold"
    assert port.acting_player(decision) == campaign_data["game"]["players"].index("btn")
    assert port.action_count(decision) == 3
    assert port.infoset_key(decision) == stable_infoset_key("btn_with_2_limpers")
    assert port.apply_action(decision, 2) == key_map[decision]["actions"][2]["child"]
    expect_error("out of range", port.apply_action, decision, 3)

    terminal_node = next(
        node_id for node_id, node in key_map.items()
        if node["kind"] == "terminal"
    )
    payoffs = key_map[terminal_node]["payoffs"]
    values = port.terminal_values(terminal_node, [[1.0] for _ in port.players])
    assert len(values) == 6
    assert [row[0] for row in values] == [
        float(payoffs[player]) for player in port.players
    ]
    assert all(len(row) == 1 for row in values)
    assert port.terminal_values(terminal_node) == values
    expect_error("not terminal", port.terminal_values, decision)

    expect_error("unknown solver state", port.is_terminal, "missing")
    expect_error("not a chance node", port.chance_outcome_count, decision)
    expect_error("not a decision node", port.action_count, terminal_node)

    for entry in exported["infosets"]:
        assert entry["solver_v3_key"] == f"0x{entry['solver_v3_key_u64']:016x}"
        assert entry["solver_v3_key_u64"] == solver_infoset_keys(campaign_data)[entry["infoset"]]
        assert all(node_id in key_map for node_id in entry["decision_nodes"])
        assert entry["decision_node_count"] == len(entry["decision_nodes"])

    small_data, _ = parse_campaign(
        write_campaign_path("small_port.json",
                            campaign(small_game(), [constraint(minimum=0.4)]))
    )
    small_port = CampaignSolverV3Port(small_data)
    assert small_port.is_chance("root") is True
    assert small_port.chance_outcome_count("root") == 2
    assert small_port.chance_outcome_weight("root", 0) == 0.25
    assert small_port.apply_chance("root", 1) == "weak_node"

    too_many = {
        "game": {"players": [f"p{index}" for index in range(9)], "nodes": {}},
        "optimizer": "p0",
        "locks": {},
        "constraints": [],
    }
    expect_error("2 to 8 players", CampaignSolverV3Port, too_many)
    report: dict = {}
    attach_contracts(report, too_many)
    assert report["solver_v3_port"]["supported"] is False
    assert report["analysis_contract"]["supported"] is False
    assert report["locks_contract"]["supported"] is True


_CURRENT_TMP: Path | None = None


def write_campaign_path(name: str, data: dict) -> Path:
    assert _CURRENT_TMP is not None
    return write_campaign(_CURRENT_TMP, name, data)


def check_frozen_policy_port() -> None:
    campaign_data, _ = parse_campaign(FIXTURE)
    report = run_campaign(FIXTURE)
    policy = frozen_policy_from_report(campaign_data, report, "constrained_optimal")
    port = build_frozen_policy_port(campaign_data, report, "constrained_optimal")
    assert policy.keys() == port.policy.keys()

    node_id = next(
        node_id for node_id, node in campaign_data["game"]["nodes"].items()
        if node["kind"] == "decision"
        and node["infoset"] == "btn_with_2_limpers"
    )
    node = campaign_data["game"]["nodes"][node_id]
    key = port.infoset_key(node_id)
    actions = [action["id"] for action in node["actions"]]
    expected = report["policies"]["constrained_optimal"]["behavioral_policy"][
        "btn_with_2_limpers"
    ]["exact_probabilities"]
    for index, action_id in enumerate(actions):
        values = port.strategy(node_id, key, index, 3)
        assert values == [float(Fraction(expected[action_id]))] * 3
    assert abs(sum(port.strategy(node_id, key, index, 1)[0] for index in range(3)) - 1) < 1e-12
    expect_error("key does not match", port.strategy, node_id, key + 1, 0, 1)
    expect_error("out of range", port.strategy, node_id, key, 3, 1)
    expect_error("combos must be positive", port.strategy, node_id, key, 0, 0)
    expect_error("not a decision node", port.strategy, "forced_sb", key, 0, 1)

    broken = copy.deepcopy(policy)
    broken[(campaign_data["optimizer"], "btn_with_2_limpers")] = {
        "fold": Fraction(1, 2), "limp": Fraction(1, 2), "raise": Fraction(1, 2),
    }
    broken_frozen = type(port)(campaign_data, broken)
    expect_error("not normalized", broken_frozen.strategy, node_id, key, 0, 1)

    other = copy.deepcopy(policy)
    other[(campaign_data["optimizer"], "btn_with_2_limpers")].pop("raise")
    expect_error("does not match its actions", type(port)(campaign_data, other).strategy,
                 node_id, key, 0, 1)


def check_lock_export() -> None:
    locks = [
        {"infoset": "strong", "distribution": {"fold": 0.25, "limp": 0.75}},
        {"infoset": "weak", "distribution": {"fold": 1.0, "limp": 0.0}},
    ]
    path = write_campaign_path(
        "locked.json",
        campaign(small_game(), [constraint(minimum=0.1)], locks=locks),
    )
    campaign_data, _ = parse_campaign(path)
    records = export_lock_records(campaign_data)
    assert [record["infoset"] for record in records] == ["strong", "weak"]
    strong = records[0]
    assert strong["solver_v3_key"] == f"0x{stable_infoset_key('strong'):016x}"
    assert strong["flags"] == ["PE_INFOSET_LOCKED"]
    assert strong["flag_mask"] == 1
    assert strong["action_order"] == ["fold", "limp"]
    assert strong["values"] == [0.25, 0.75]
    assert strong["exact_values"] == ["1/4", "3/4"]
    assert strong["combo_count"] == 1
    assert strong["semantics"] == "freeze_complete_distribution_issue118"
    assert strong["legacy_cfr_api"] == "cfr_storage_set_locked_strategy"
    assert strong["relock_mode"] is False
    assert "PE_VALUES_LOCKED" in strong["storage_arrays"]

    summary = lock_contract_summary(campaign_data)
    assert summary["supported"] is True
    assert summary["fixed_lock_count"] == 2
    assert summary["freeze_mode_supported"] is True
    assert summary["periodic_relock_supported"] is False
    assert summary["relock_ev_loss_claimed"] is False
    assert summary["aggregate_constraints_are_not_locks"] == ["vpip_bound"]
    assert summary["fixed_locks_are_separate_from_aggregate_constraints"] is True

    report = run_campaign(path)
    assert report["status"] == "optimal"
    assert len(report["locks_contract"]["locks"]) == 2
    assert report["locks_contract"]["locks"][0]["values"] == [0.25, 0.75]

    unknown = copy.deepcopy(campaign_data)
    unknown["locks"] = {"missing": {"fold": Fraction(1), "limp": Fraction(0)}}
    expect_error("unknown optimizer infoset", export_lock_records, unknown)
    mismatch = copy.deepcopy(campaign_data)
    mismatch["locks"]["strong"] = {"fold": Fraction(1)}
    expect_error("does not match its actions", export_lock_records, mismatch)
    unnormalized = copy.deepcopy(campaign_data)
    unnormalized["locks"]["strong"] = {
        "fold": Fraction(1, 2), "limp": Fraction(1, 2),
    }
    unnormalized["locks"]["strong"]["limp"] = Fraction(1, 4)
    expect_error("complete normalized distribution", export_lock_records, unnormalized)


def check_analysis_rows() -> None:
    campaign_data, _ = parse_campaign(FIXTURE)
    report = run_campaign(FIXTURE)
    port_export = report["solver_v3_port"]
    bridge = report["analysis_contract"]
    assert bridge["schema"] == BRIDGE_SCHEMA
    assert bridge["supported"] is True
    assert bridge["row_schema"] == ROW_SCHEMA
    assert bridge["context_schema"] == CONTEXT_SCHEMA
    assert bridge["eligibility_schema"] == ELIGIBILITY_SCHEMA
    keys = solver_infoset_keys(campaign_data)
    known_hand_ids = {f"0x{value:016x}" for value in keys.values()}

    for policy_id in ("unconstrained_br", "constrained_optimal"):
        rows = build_analysis_rows(campaign_data, report, policy_id)
        summary = bridge["policies"][policy_id]
        assert summary["available"] is True
        assert summary["row_count"] == len(rows) == 8
        assert summary["context_count"] == 8
        assert summary["rows_jsonl_sha256"] == rows_jsonl_sha256(rows)
        assert summary["rows_jsonl_sha256"].startswith("sha256:")
        assert len(summary["rows_jsonl_sha256"]) == 71
        assert summary["hand_mapping"] == "abstraction_key"
        assert summary["weight_kind"] == "realization_reach"
        assert summary["conditional_action_ev_available"] is False
        assert summary["context_identity_status"] == "complete_references_unverified"
        assert summary["eligibility"] == aggregate_eligibility(rows)
        assert summary["eligibility"]["schema"] == ELIGIBILITY_SCHEMA
        assert summary["eligibility"]["display"] is False
        assert "actions_not_canonical" in summary["eligibility"]["refusal_reasons"]
        assert summary["reach_weight_sum_exact"] == "1/1"
        assert abs(summary["reach_weight_sum"] - 1.0) < 1e-12

        raw = rows_jsonl(rows)
        assert raw.endswith(b"\n")
        decoded = [json.loads(line) for line in raw.decode().splitlines()]
        assert decoded == rows
        assert len({row["decision_context"]["decision_context_hash"] for row in rows}) == 8

        by_infoset: dict[str, list[dict]] = {}
        for row in rows:
            assert set(row) == {
                "schema", "decision_context", "context_identity_status",
                "source_sha256", "hand_mapping_sha256", "weight_provenance_sha256",
                "ordinal", "hand_mapping", "hand_id", "weight_kind",
                "weight_semantics_status", "reach_weight",
                "conditional_action_ev_available", "conditional_action_ev_status",
                "action_probabilities", "eligibility",
            }
            assert row["schema"] == ROW_SCHEMA
            assert row["context_identity_status"] == "complete_references_unverified"
            assert row["hand_mapping"] == "abstraction_key"
            assert row["hand_id"] in known_hand_ids
            assert row["weight_kind"] == "realization_reach"
            assert row["weight_semantics_status"] == "exact_finite_tree_enumeration"
            assert row["conditional_action_ev_available"] is False
            assert row["conditional_action_ev_status"] == "not_provided_for_row"
            for field in ("source_sha256", "hand_mapping_sha256",
                          "weight_provenance_sha256"):
                assert len(row[field]) == 71 and row[field].startswith("sha256:")
            assert row["hand_mapping_sha256"] == row["source_sha256"]
            context = row["decision_context"]
            assert set(context) == {
                "schema", "decision_context_hash", "game_id", "variant_id",
                "deck_card_count", "street_id", "acting_seat", "seat_count",
                "board_card_count", "board_mask", "legal_action_count", "hashes",
            }
            assert context["schema"] == CONTEXT_SCHEMA
            assert context["game_id"] != 0
            assert context["variant_id"] == 2
            assert context["deck_card_count"] == 52
            assert context["street_id"] == 0
            assert context["acting_seat"] == 3
            assert context["seat_count"] == 6
            assert context["board_card_count"] == 0
            assert context["board_mask"] == "0x0000000000000000"
            assert context["legal_action_count"] == 3
            assert set(context["hashes"]) == set(CONTEXT_HASH_ROLES)
            for value in context["hashes"].values():
                assert len(value) == 71 and value.startswith("sha256:")
            assert context["decision_context_hash"].startswith("sha256:")
            assert row["eligibility"]["schema"] == ELIGIBILITY_SCHEMA
            assert sum(item["probability"] for item in row["action_probabilities"]) == 1.0
            assert [item["action"] for item in row["action_probabilities"]] == [
                "fold", "limp", "raise",
            ]
            by_infoset.setdefault(row["hand_id"], []).append(row)

        three_nodes = by_infoset[f"0x{stable_infoset_key('btn_with_1_limpers'):016x}"]
        assert len(three_nodes) == 3
        assert len({
            row["decision_context"]["hashes"]["ordered_history"] for row in three_nodes
        }) == 3
        assert len({
            row["decision_context"]["decision_context_hash"] for row in three_nodes
        }) == 3

        if policy_id == "constrained_optimal":
            two_limpers = by_infoset[
                f"0x{stable_infoset_key('btn_with_2_limpers'):016x}"
            ]
            assert len(two_limpers) == 3
            expected = report["policies"]["constrained_optimal"][
                "behavioral_policy"
            ]["btn_with_2_limpers"]["exact_probabilities"]
            for row in two_limpers:
                got = {item["action"]: item["probability"]
                       for item in row["action_probabilities"]}
                for action, text in expected.items():
                    assert abs(got[action] - float(Fraction(text))) < 1e-12
            assert two_limpers[0]["eligibility"]["display"] is False

    exported = port_export["infosets"]
    assert any(item["actions_canonical"] is False for item in exported)


def check_mapping_and_zero_reach() -> None:
    mapped_path = write_campaign_path(
        "mapped.json",
        campaign(
            small_game(),
            [constraint(minimum=0.4)],
            analysis={"action_descriptors": {"limp": "call"}},
        ),
    )
    mapped_data, _ = parse_campaign(mapped_path)
    report = run_campaign(mapped_path)
    infosets = report["solver_v3_port"]["infosets"]
    assert all(item["actions_canonical"] is True for item in infosets)
    assert all(item["action_descriptors"][1] == "call" for item in infosets)
    summary = report["analysis_contract"]["policies"]["constrained_optimal"]
    assert summary["eligibility"]["display"] is True
    assert summary["eligibility"]["weighted_aggregation"] is True
    assert "actions_not_canonical" not in summary["eligibility"]["refusal_reasons"]
    assert "unsupported_action_mapping" not in summary["eligibility"]["refusal_reasons"]
    rows = build_analysis_rows(mapped_data, report, "constrained_optimal")
    assert all(row["eligibility"]["display"] is True for row in rows)
    assert all(
        [item["action"] for item in row["action_probabilities"]] == ["fold", "call"]
        for row in rows
    )

    unknown_path = write_campaign_path(
        "bad_mapping_key.json",
        campaign(
            small_game(),
            [constraint(minimum=0.4)],
            analysis={"action_descriptors": {"raise": "bet:1bb"}},
        ),
    )
    expect_error("unknown optimizer action", parse_campaign, unknown_path)
    bad_descriptor = write_campaign_path(
        "bad_mapping_value.json",
        campaign(
            small_game(),
            [constraint(minimum=0.4)],
            analysis={"action_descriptors": {"limp": "not_a_descriptor"}},
        ),
    )
    expect_error("invalid action descriptor", run_campaign, bad_descriptor)
    duplicate = write_campaign_path(
        "duplicate_mapping.json",
        campaign(
            small_game(),
            [constraint(minimum=0.4)],
            analysis={"action_descriptors": {"limp": "fold"}},
        ),
    )
    expect_error("duplicate canonical descriptors", run_campaign, duplicate)

    zero_game = {
        "players": ["hero", "villain"],
        "root": "villain_node",
        "nodes": {
            "villain_node": {
                "kind": "decision",
                "player": "villain",
                "infoset": "villain_root",
                "actions": [
                    {"id": "fold", "voluntary_investment": False, "child": "villain_fold"},
                    {"id": "limp", "voluntary_investment": True, "child": "hero_node"},
                ],
            },
            "hero_node": {
                "kind": "decision",
                "player": "hero",
                "infoset": "hero_root",
                "actions": [
                    {"id": "fold", "voluntary_investment": False, "child": "hero_fold"},
                    {"id": "call", "voluntary_investment": True, "child": "hero_call"},
                ],
            },
            "villain_fold": terminal(["hero", "villain"], "hero", 0.0),
            "hero_fold": terminal(["hero", "villain"], "hero", 0.0),
            "hero_call": terminal(["hero", "villain"], "hero", 1.0),
        },
    }
    zero_path = write_campaign_path(
        "zero_rows.json",
        campaign(
            zero_game,
            [constraint(
                event={"kind": "action_taken", "actions": ["call"]},
                conditioning={"kind": "all_hands"}, minimum=0.0, maximum=1.0,
            )],
            opponent_policy={"villain_root": {"fold": 1.0, "limp": 0.0}},
        ),
    )
    zero_data, _ = parse_campaign(zero_path)
    zero_report = run_campaign(zero_path)
    assert zero_report["status"] == "optimal"
    rows = build_analysis_rows(zero_data, zero_report, "unconstrained_br")
    assert len(rows) == 1
    assert rows[0]["reach_weight"] == 0.0
    assert rows[0]["eligibility"]["display"] is True
    assert rows[0]["eligibility"]["weighted_aggregation"] is False
    assert "no_positive_reach" in rows[0]["eligibility"]["refusal_reasons"]
    summary = zero_report["analysis_contract"]["policies"]["unconstrained_br"]
    assert summary["rows_positive_reach"] == 0
    assert summary["rows_zero_reach"] == 1
    assert summary["reach_weight_sum_exact"] == "0/1"
    assert summary["eligibility"]["weighted_aggregation"] is False
    assert "no_positive_reach" in summary["eligibility"]["refusal_reasons"]


def check_cli_analysis(tmp: Path) -> None:
    report_path = tmp / "bridge_report.json"
    analysis_path = tmp / "rows.jsonl"
    process = subprocess.run(
        [
            sys.executable, str(SCRIPT), str(FIXTURE),
            "--output", str(report_path),
            "--analysis-jsonl", str(analysis_path),
        ],
        capture_output=True, text=True, check=False,
    )
    assert process.returncode == 0, process.stderr
    cli_report = json.loads(report_path.read_text(encoding="utf-8"))
    campaign_data, _ = parse_campaign(FIXTURE)
    expected_rows = build_analysis_rows(
        campaign_data, cli_report, "constrained_optimal"
    )
    assert analysis_path.read_bytes() == rows_jsonl(expected_rows)
    assert cli_report["analysis_contract"]["policies"]["constrained_optimal"][
        "rows_jsonl_sha256"
    ] == rows_jsonl_sha256(expected_rows)

    other_path = tmp / "unconstrained_rows.jsonl"
    process = subprocess.run(
        [
            sys.executable, str(SCRIPT), str(FIXTURE),
            "--analysis-jsonl", str(other_path),
            "--analysis-policy", "unconstrained_br",
        ],
        capture_output=True, text=True, check=False,
    )
    assert process.returncode == 0, process.stderr
    assert other_path.read_bytes() != analysis_path.read_bytes()

    overwrite = subprocess.run(
        [
            sys.executable, str(SCRIPT), str(FIXTURE),
            "--analysis-jsonl", str(FIXTURE),
        ],
        capture_output=True, text=True, check=False,
    )
    assert overwrite.returncode == 2 and "overwrite" in overwrite.stderr
    same = subprocess.run(
        [
            sys.executable, str(SCRIPT), str(FIXTURE),
            "--output", str(report_path),
            "--analysis-jsonl", str(report_path),
        ],
        capture_output=True, text=True, check=False,
    )
    assert same.returncode == 2 and "overwrite" in same.stderr


def main() -> int:
    global _CURRENT_TMP
    with tempfile.TemporaryDirectory(prefix="pe-strategic-constraints-bridge-") as temporary:
        _CURRENT_TMP = Path(temporary)
        check_schema_and_eligibility()
        check_port_callbacks()
        check_frozen_policy_port()
        check_lock_export()
        check_analysis_rows()
        check_mapping_and_zero_reach()
        check_cli_analysis(_CURRENT_TMP)
    print("test_strategic_constraints_bridge: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
