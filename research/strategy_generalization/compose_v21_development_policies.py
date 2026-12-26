"""Compose development-only v2.1 root policies without evaluating EVs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DESIGN_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-design.json"
FIXTURE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-physical-generation-6.json"
NATIVE_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-factorial-v21-native-action-preflight-1.json"
DONOR_PROFILE_PATH = ROOT / (
    "research/strategy_generalization/results/fixed-opponent-plo4-v1/canonical-transfer-v2/"
    "artifact-47ad87c054d1856339091814-profile-07aefa5dc37f01003bd33988.json"
)
FALLBACK_PROFILE_PATH = ROOT / (
    "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
    "target-fit-made-category-argmax-profile.json"
)
OUTPUT_PATH = ROOT / "research/strategy_generalization/fixtures/prospective-economic-v21-development-policy-manifest-1.json"

SELECTIVE_ARMS = (
    "a_only", "strength_only", "blocker_blind", "nuts_blocker_only",
    "conditional_blocker_aware", "compact_scorecard", "selective",
)
CONSTANT_ACTIONS = {
    "check": "CHECK", "bet_25": "RAISE_25", "bet_33": "RAISE_33",
    "bet_50": "RAISE_50", "bet_75": "RAISE_75", "bet_100": "RAISE_100",
}

EXPECTED_NATIVE_ACTIONS = {
    "check": ("CALL", None, None),
    "bet_25": ("RAISE_25", 0, (1, 4)),
    "bet_33": ("RAISE_33", 1, (33, 100)),
    "bet_50": ("RAISE_50", 2, (1, 2)),
    "bet_75": ("RAISE_75", 3, (3, 4)),
    "bet_100": ("RAISE_100", 4, (1, 1)),
}


class ComposerError(ValueError):
    """Raised when input lineage or exact action support is incomplete."""


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False,
                       allow_nan=False) + "\n").encode()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_value(value: Any) -> str:
    return sha256_bytes(canonical_bytes(value))


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_bytes())


def _profile_evidence(path: Path) -> dict[str, Any]:
    profile = _read_json(path)
    root_decisions = [row for row in profile.get("decisions", []) if row.get("path") == "r"]
    explicit_combo_keys = any(
        any(key in row for key in ("combo_ids", "combo_keys", "hands", "combo_labels"))
        for row in root_decisions
    )
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": sha256_bytes(path.read_bytes()),
        "profile_board": profile.get("board"),
        "combo_width": profile.get("combo_width"),
        "root_decision_count": len(root_decisions),
        "root_action_ids": [row.get("action_ids") for row in root_decisions],
        "probability_column_counts": [
            len(row.get("probabilities", [[]])[0]) if row.get("probabilities") else 0
            for row in root_decisions
        ],
        "explicit_combo_keys_present": explicit_combo_keys,
    }


def _profile_pending_reason(role: str, evidence: dict[str, Any]) -> str:
    return (
        f"Frozen {role} profile omits combo keys, but its source columns can be crosswalked "
        "to the canonical combos of its hash-bound historical source ranges. That mapping "
        "does not map source combos to the different Gen6 target ranges or boards, and its "
        "root action IDs cover only check, 50% pot, and 100% pot rather than all six frozen "
        "v2.1 semantic actions; no target per-combo distribution is inferred."
    )


def _development_inputs(
    fixture: dict[str, Any], native: dict[str, Any],
) -> list[dict[str, Any]]:
    fixture_rows = {row["context_id"]: row for row in fixture["contexts"]
                    if row.get("split") == "development"}
    native_rows = {row["context_id"]: row for row in native["contexts"]
                   if row.get("split") == "development"}
    if len(fixture_rows) != 50 or set(fixture_rows) != set(native_rows):
        raise ComposerError("development fixture/native context identity set must match exactly")
    result = []
    for context_id in sorted(fixture_rows):
        source = fixture_rows[context_id]
        parsed = native_rows[context_id]
        if source.get("materialization_status") != "MATERIALIZED_OUTCOME_BLIND":
            raise ComposerError(f"development context {context_id} is not materialized")
        if parsed.get("status") != "SUPPORTED_STRUCTURAL_PREFLIGHT":
            raise ComposerError(f"development context {context_id} lacks native tree support")
        hero_seat = int(source["hero_seat"])
        hero_rows = source[f"range{hero_seat}_rows"]
        if not hero_rows:
            raise ComposerError(f"development context {context_id} has no hero combo")
        action_map = parsed.get("action_map", [])
        action_by_semantic = {item["semantic_action_id"]: item for item in action_map}
        if set(action_by_semantic) != set(CONSTANT_ACTIONS.values()):
            raise ComposerError(f"development context {context_id} lacks exact action mapping")
        if any(item.get("exact") is not True for item in action_map):
            raise ComposerError(f"development context {context_id} has non-exact action mapping")
        for semantic, native_id in CONSTANT_ACTIONS.items():
            expected_id, expected_index, expected_fraction = EXPECTED_NATIVE_ACTIONS[semantic]
            action = action_by_semantic[native_id]
            fraction = action.get("fraction_of_pot_exact_rational")
            actual_fraction = (None if fraction is None else
                               (fraction.get("numerator"), fraction.get("denominator")))
            if (action.get("native_action_id") != expected_id or
                    action.get("native_label") != expected_id or
                    action.get("native_size_index") != expected_index or
                    actual_fraction != expected_fraction):
                raise ComposerError(
                    f"development context {context_id} has an incorrect native action mapping"
                )
        range_payload = {
            "hero_seat": hero_seat,
            "hero_range": source[f"range{hero_seat}_rows"],
            "opponent_range": source[f"range{1 - hero_seat}_rows"],
        }
        result.append({
            "context_id": context_id,
            "stratum": source["stratum"],
            "board_family_id": source.get("board_family_id"),
            "design_slot": source["design_slot"],
            "hero_seat": hero_seat,
            "hero_combos": [row["hand"] for row in hero_rows],
            "board": source["board"],
            "fixture_context_sha256": sha256_value(source),
            "range_sha256": sha256_value(range_payload),
            "native_tree_sha256": parsed["tree_sha256"],
            "native_action_map_sha256": parsed["action_map_sha256"],
            "action_by_semantic": action_by_semantic,
            "negative_control": source["design_slot"] == "negative_abstention_control_slot",
            "arm_scope": source.get("designed_arm_scope", {}),
        })
    return result


def _constant_candidate(candidate_id: str, semantic_action: str,
                        contexts: list[dict[str, Any]],
                        configuration: dict[str, Any]) -> dict[str, Any]:
    native_action = CONSTANT_ACTIONS[semantic_action]
    per_context = []
    for context in contexts:
        action = context["action_by_semantic"].get(native_action)
        if action is None or action.get("exact") is not True:
            raise ComposerError(
                f"constant candidate {candidate_id} lacks exact action in {context['context_id']}"
            )
        per_context.append({
            "context_id": context["context_id"],
            "fixture_context_sha256": context["fixture_context_sha256"],
            "range_sha256": context["range_sha256"],
            "native_tree_sha256": context["native_tree_sha256"],
            "native_action_map_sha256": context["native_action_map_sha256"],
            "per_combo_root_policy": [
                {
                    "hero_combo": combo,
                    "distribution": [{
                        "native_action_id": action["native_action_id"],
                        "probability_numerator": 1,
                        "probability_denominator": 1,
                    }],
                }
                for combo in context["hero_combos"]
            ],
        })
    return {
        "candidate_id": candidate_id,
        "arm": "constant_legal_action",
        "semantic_action": semantic_action,
        "configuration": configuration,
        "status": "MATERIALIZED_DEVELOPMENT_ONLY",
        "training_data": "none; fixed pure action",
        "contexts": per_context,
    }


def _pending_candidate(candidate_id: str, arm: str, reason: str,
                       contexts: list[dict[str, Any]],
                       configuration: dict[str, Any], status: str = "INPUT_PROFILE_PENDING") -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "arm": arm,
        "status": status,
        "pending_reason": reason,
        "configuration": configuration,
        "development_context_ids": [context["context_id"] for context in contexts],
        "designed_arm_scope_by_context": {
            context["context_id"]: context["arm_scope"].get(arm, True)
            for context in contexts
        },
        "policy_distributions": [],
    }


def build_manifest() -> dict[str, Any]:
    design = _read_json(DESIGN_PATH)
    fixture_bytes = FIXTURE_PATH.read_bytes()
    fixture = json.loads(fixture_bytes)
    native_bytes = NATIVE_PATH.read_bytes()
    native = json.loads(native_bytes)
    if fixture.get("materialization_generation") != "physical-v2.1-generation-6":
        raise ComposerError("candidate composer is pinned to physical generation 6")
    if native.get("parent_fixture_sha256") != sha256_bytes(fixture_bytes):
        raise ComposerError("native preflight is not bound to the generation 6 fixture bytes")
    if native.get("execution_status", "").startswith("EXECUTABLE"):
        raise ComposerError("candidate composer must preserve the non-executable status")
    contexts = _development_inputs(fixture, native)
    identities = design["candidate_identity_contract"]["candidate_ids_by_arm"]
    donor = _profile_evidence(DONOR_PROFILE_PATH)
    fallback = _profile_evidence(FALLBACK_PROFILE_PATH)
    donor_reason = _profile_pending_reason("donor", donor)
    fallback_reason = _profile_pending_reason("fallback", fallback)
    transfer_reason = donor_reason + " " + fallback_reason
    transfer_configurations = {
        arm: ({row["config_id"]: row for row in design[
            "scorecard_grid" if arm == "compact_scorecard" else "transfer_selector_grid"
        ]["configurations"]})
        for arm in ("strength_only", "blocker_blind", "nuts_blocker_only",
                    "conditional_blocker_aware", "compact_scorecard")
    }
    candidate_records = []
    for arm, candidate_ids in identities.items():
        if arm == "frozen_minimax":
            continue
        for candidate_id in candidate_ids:
            config = candidate_id.split(";config=", 1)[1]
            if arm == "constant_legal_action":
                candidate_records.append(_constant_candidate(
                    candidate_id, config, contexts,
                    {"semantic_action": config},
                ))
            elif arm in transfer_configurations:
                candidate_records.append(_pending_candidate(
                    candidate_id, arm, transfer_reason, contexts,
                    transfer_configurations[arm][config],
                ))
            elif arm == "solver_reference":
                candidate_records.append(_pending_candidate(
                    candidate_id, arm,
                    "No frozen target solver-average profile is bound per development context/combo; "
                    "a separate development profile generation is required.", contexts,
                    {"profile_identity": "target solver average profile per context/combo"},
                ))
            elif arm == "category_argmax":
                candidate_records.append(_pending_candidate(
                    candidate_id, arm,
                    "No frozen target solver action-frequency profile is bound per development "
                    "context/combo; a separate development profile generation is required.", contexts,
                    {"profile_identity": "target solver action frequencies by exact category/combo"},
                ))
            elif arm == "selective":
                candidate_records.append(_pending_candidate(
                    candidate_id, arm,
                    "Development-only selection is pending; candidate EV has not been computed.",
                    contexts, {"selection": "frozen development mean EV/tie-break contract"},
                    status="PENDING_DEVELOPMENT_SELECTION",
                ))
            else:
                candidate_records.append(_pending_candidate(
                    candidate_id, arm, transfer_reason, contexts,
                    {"config_id": config},
                ))

    negative_controls = []
    for arm in SELECTIVE_ARMS:
        for candidate_id in identities[arm]:
            controls = [context for context in contexts if context["negative_control"]]
            negative_controls.append({
                "candidate_id": candidate_id,
                "arm": arm,
                "selector_eligible_by_context": {
                    context["context_id"]: False for context in controls
                },
                "required_policy_delta": "zero",
                "realized_policy_delta_status": "PENDING_INPUT_POLICY_DISTRIBUTIONS",
            })

    lineage = design["parent_lineage"]
    return {
        "schema": "pe-555-v21-development-root-policy-manifest/v1",
        "generation": "development-policy-composer-v1",
        "execution_status": "NOT EXECUTABLE: candidate policy inputs and freeze gates pending",
        "candidate_outcomes_read": False,
        "candidate_ev_computed": False,
        "policy_scope": "development split only; root hero combo policies",
        "development_context_count": len(contexts),
        "development_context_ids": [context["context_id"] for context in contexts],
        "non_minimax_candidate_count": len(candidate_records),
        "candidate_records": candidate_records,
        "minimax_candidate": {
            "candidate_id": identities["frozen_minimax"][0],
            "status": "PENDING_DEVELOPMENT_MATRIX",
            "policy_distributions": [],
        },
        "negative_control_selector_gates": negative_controls,
        "pending_input_evidence": {"donor_profile": donor, "fallback_profile": fallback},
        "parent_lineage": {
            "design_sha256": design["design_sha256"],
            "physical_fixture_id": FIXTURE_PATH.name,
            "physical_fixture_sha256": sha256_bytes(fixture_bytes),
            "native_preflight_id": NATIVE_PATH.name,
            "native_preflight_sha256": sha256_bytes(native_bytes),
            "v2_protocol_sha256": lineage["v2_protocol_sha256"],
            "v2_fixture_sha256": lineage["v2_fixture_sha256"],
            "v2_donor_policy_sha256": lineage["v2_donor_policy_sha256"],
            "v2_donor_source_artifact_sha256": lineage["v2_donor_source_artifact_sha256"],
            "v2_fallback_policy_sha256": lineage["v2_fallback_policy_sha256"],
        },
        "source_sha256": {
            "composer_module": sha256_bytes(Path(__file__).read_bytes()),
            "generator_script": sha256_bytes(Path(__file__).with_name(
                "generate_v21_development_policies.py").read_bytes()),
        },
    }


def validate_manifest(document: dict[str, Any]) -> None:
    embedded_hash = document.get("manifest_sha256")
    if embedded_hash is not None:
        unhashed = dict(document)
        unhashed.pop("manifest_sha256", None)
        if embedded_hash != sha256_value(unhashed):
            raise ComposerError("embedded manifest hash does not match manifest contents")
    if document.get("execution_status", "").startswith("EXECUTABLE"):
        raise ComposerError("development composer manifest cannot claim execution readiness")
    if document.get("candidate_outcomes_read") is not False or document.get(
        "candidate_ev_computed"
    ) is not False:
        raise ComposerError("composer must remain outcome-blind and no-EV")
    if document.get("policy_scope") != "development split only; root hero combo policies":
        raise ComposerError("candidate policies must remain development-only")
    design = _read_json(DESIGN_PATH)
    fixture_bytes = FIXTURE_PATH.read_bytes()
    native_bytes = NATIVE_PATH.read_bytes()
    lineage = document.get("parent_lineage", {})
    if (lineage.get("design_sha256") != design.get("design_sha256") or
            lineage.get("physical_fixture_sha256") != sha256_bytes(fixture_bytes) or
            lineage.get("native_preflight_sha256") != sha256_bytes(native_bytes)):
        raise ComposerError("manifest parent hashes do not match bound design/fixture/preflight")
    for key in ("v2_protocol_sha256", "v2_fixture_sha256", "v2_donor_policy_sha256",
                "v2_donor_source_artifact_sha256", "v2_fallback_policy_sha256"):
        if lineage.get(key) != design.get("parent_lineage", {}).get(key):
            raise ComposerError(f"manifest parent v2 identity differs for {key}")
    evidence = document.get("pending_input_evidence", {})
    if (evidence.get("donor_profile") != _profile_evidence(DONOR_PROFILE_PATH) or
            evidence.get("fallback_profile") != _profile_evidence(FALLBACK_PROFILE_PATH)):
        raise ComposerError("pending donor/fallback profile evidence differs from source bytes")
    source = document.get("source_sha256", {})
    generator_path = Path(__file__).with_name("generate_v21_development_policies.py")
    if (source.get("composer_module") != sha256_bytes(Path(__file__).read_bytes()) or
            source.get("generator_script") != sha256_bytes(generator_path.read_bytes())):
        raise ComposerError("manifest composer source hashes do not match current bytes")
    expected_ids = [candidate_id for arm, candidate_ids in
                    design["candidate_identity_contract"]["candidate_ids_by_arm"].items()
                    if arm != "frozen_minimax" for candidate_id in candidate_ids]
    expected_arm_by_id = {
        candidate_id: arm
        for arm, candidate_ids in design["candidate_identity_contract"][
            "candidate_ids_by_arm"].items()
        for candidate_id in candidate_ids
    }
    expected_config_by_id: dict[str, dict[str, Any]] = {}
    for arm, candidate_ids in design["candidate_identity_contract"][
        "candidate_ids_by_arm"].items():
        for candidate_id in candidate_ids:
            config_id = candidate_id.split(";config=", 1)[1]
            if arm == "constant_legal_action":
                expected_config_by_id[candidate_id] = {"semantic_action": config_id}
            elif arm in {"strength_only", "blocker_blind", "nuts_blocker_only",
                         "conditional_blocker_aware", "compact_scorecard"}:
                grid_name = "scorecard_grid" if arm == "compact_scorecard" else "transfer_selector_grid"
                expected_config_by_id[candidate_id] = next(
                    row for row in design[grid_name]["configurations"]
                    if row["config_id"] == config_id
                )
            elif arm == "selective":
                expected_config_by_id[candidate_id] = {
                    "selection": "frozen development mean EV/tie-break contract"
                }
            elif arm == "solver_reference":
                expected_config_by_id[candidate_id] = {
                    "profile_identity": "target solver average profile per context/combo"
                }
            elif arm == "category_argmax":
                expected_config_by_id[candidate_id] = {
                    "profile_identity": "target solver action frequencies by exact category/combo"
                }
            else:
                expected_config_by_id[candidate_id] = {"config_id": config_id}
    records = document.get("candidate_records", [])
    ids = [row.get("candidate_id") for row in records]
    if (ids != expected_ids or len(ids) != len(set(ids)) or
            len(ids) != document.get("non_minimax_candidate_count")):
        raise ComposerError("candidate IDs must be unique and fully represented")
    if any(row.get("arm") == "frozen_minimax" for row in records):
        raise ComposerError("minimax must remain pending and outside this composer")
    for row in records:
        candidate_id = row.get("candidate_id")
        expected_arm = expected_arm_by_id.get(candidate_id)
        expected_configuration = expected_config_by_id.get(candidate_id)
        if (row.get("arm") != expected_arm or
                row.get("configuration") != expected_configuration):
            raise ComposerError("candidate payload does not match its frozen identity")
        if (row.get("arm") == "constant_legal_action" and
                row.get("semantic_action") != expected_configuration.get("semantic_action")):
            raise ComposerError("constant action does not match its frozen candidate identity")
        if row.get("arm") == "constant_legal_action":
            expected_status = "MATERIALIZED_DEVELOPMENT_ONLY"
        elif row.get("arm") == "selective":
            expected_status = "PENDING_DEVELOPMENT_SELECTION"
        else:
            expected_status = "INPUT_PROFILE_PENDING"
        if row.get("status") != expected_status:
            raise ComposerError("candidate status does not match its frozen arm gate")
    context_ids = set(document.get("development_context_ids", []))
    if len(context_ids) != 50 or document.get("development_context_count") != 50:
        raise ComposerError("manifest must bind exactly the 50 development contexts")
    fixture = _read_json(FIXTURE_PATH)
    native = _read_json(NATIVE_PATH)
    fixture_development = {context["context_id"]: context for context in fixture["contexts"]
                           if context.get("split") == "development"}
    native_development = {context["context_id"]: context for context in native["contexts"]
                          if context.get("split") == "development"}
    for row in records:
        if row.get("status") == "MATERIALIZED_DEVELOPMENT_ONLY":
            context_rows = row.get("contexts", [])
            if {context.get("context_id") for context in context_rows} != context_ids:
                raise ComposerError("materialized constant policy must cover development contexts")
            for context in context_rows:
                if not context.get("per_combo_root_policy"):
                    raise ComposerError("materialized root policy needs per-combo distributions")
                source_context = fixture_development[context["context_id"]]
                native_context = native_development[context["context_id"]]
                expected_combos = [combo["hand"] for combo in source_context[
                    f"range{source_context['hero_seat']}_rows"
                ]]
                range_payload = {
                    "hero_seat": source_context["hero_seat"],
                    "hero_range": source_context[
                        f"range{source_context['hero_seat']}_rows"
                    ],
                    "opponent_range": source_context[
                        f"range{1 - source_context['hero_seat']}_rows"
                    ],
                }
                semantic = CONSTANT_ACTIONS[row["semantic_action"]]
                expected_action = next((action for action in native_context.get(
                    "action_map", []
                ) if action.get("semantic_action_id") == semantic and
                    action.get("exact") is True), None)
                if expected_action is None:
                    raise ComposerError("constant candidate lost exact native action support")
                if (context.get("native_tree_sha256") != native_context.get("tree_sha256") or
                        context.get("native_action_map_sha256") !=
                        native_context.get("action_map_sha256") or
                        context.get("fixture_context_sha256") != sha256_value(source_context) or
                        context.get("range_sha256") != sha256_value(range_payload)):
                    raise ComposerError("constant policy input hashes differ from source context")
                if [item.get("hero_combo") for item in context["per_combo_root_policy"]] != expected_combos:
                    raise ComposerError("constant policy combo keys differ from hero range")
                for combo_row in context["per_combo_root_policy"]:
                    distribution = combo_row.get("distribution", [])
                    if (len(distribution) != 1 or
                            distribution[0].get("native_action_id") !=
                            expected_action.get("native_action_id") or
                            distribution[0].get("probability_numerator") != 1 or
                            distribution[0].get("probability_denominator") != 1):
                        raise ComposerError("constant action policy must be pure and normalized")
        else:
            if row.get("policy_distributions") != []:
                raise ComposerError("input-pending candidates cannot invent distributions")
            if set(row.get("development_context_ids", [])) != context_ids:
                raise ComposerError("pending candidate lineage must be development-only")
            if not isinstance(row.get("configuration"), dict) or not row["configuration"]:
                raise ComposerError("pending candidate must retain its frozen configuration")
            if row.get("arm") == "a_only":
                fixture = _read_json(FIXTURE_PATH)
                development = [context for context in fixture["contexts"]
                               if context.get("split") == "development"]
                for context in development:
                    expected_scope = context.get("designed_arm_scope", {}).get("a_only", True)
                    if row["designed_arm_scope_by_context"].get(
                        context["context_id"]
                    ) is not expected_scope:
                        raise ComposerError("A-only designed scope differs from frozen v2 selector")
    controls = document.get("negative_control_selector_gates", [])
    expected_control_ids = {
        candidate_id
        for arm in SELECTIVE_ARMS
        for candidate_id in design["candidate_identity_contract"][
            "candidate_ids_by_arm"][arm]
    }
    if (len(controls) != len(expected_control_ids) or
            {gate.get("candidate_id") for gate in controls} != expected_control_ids):
        raise ComposerError("negative control gates must cover every selective candidate exactly")
    expected_controls = {context["context_id"] for context in fixture["contexts"]
                         if context.get("split") == "development" and
                         context.get("design_slot") == "negative_abstention_control_slot"}
    for gate in controls:
        if gate.get("arm") != expected_arm_by_id.get(gate.get("candidate_id")):
            raise ComposerError("negative control arm does not match its candidate identity")
        if (set(gate.get("selector_eligible_by_context", {})) != expected_controls or
                set(gate.get("selector_eligible_by_context", {}).values()) != {False}):
            raise ComposerError("every selective candidate must be selector-false on controls")
        if gate.get("required_policy_delta") != "zero":
            raise ComposerError("negative controls require zero policy delta")
        if gate.get("realized_policy_delta_status") != "PENDING_INPUT_POLICY_DISTRIBUTIONS":
            raise ComposerError("controls cannot claim a realized delta without policy inputs")
    minimax_id = design["candidate_identity_contract"]["candidate_ids_by_arm"][
        "frozen_minimax"][0]
    if (document.get("minimax_candidate", {}).get("candidate_id") != minimax_id or
            document.get("minimax_candidate", {}).get("status") !=
            "PENDING_DEVELOPMENT_MATRIX" or
            document.get("minimax_candidate", {}).get("policy_distributions") != []):
        raise ComposerError("minimax must remain pending the development EV matrix")


def serialize_manifest(document: dict[str, Any]) -> bytes:
    validate_manifest(document)
    payload = dict(document)
    payload.pop("manifest_sha256", None)
    payload["manifest_sha256"] = sha256_value(payload)
    return canonical_bytes(payload)
