from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from artifact_generation_contract import (
    ArtifactContractError,
    build_contract,
    dependency_reference,
    document_sha256,
    ev_matrix_sha256,
    normalize_ev_matrix,
    validate_dependency,
    validate_dependency_closure,
    validate_ev_matrix_artifact,
)
from economic_sensitivity_pareto import analyze_sensitivity
from mixed_minimax_regret import load_historical_matrix, solve_mixed_minimax_regret

MATRIX = {
    "candidate-a": {"passive": 2.0, "stress": -1.0},
    "candidate-b": {"passive": 4.0, "stress": 1.0},
}
HISTORICAL_REPORT_SHA256 = "c29a958cb2c64a3a357da35715c07473bbcf367572244da0c90c38b882e1c3c8"
REGISTRY_REPORT_SHA256 = "91a73d7c8828addb7a6721208bb84c98927e56bc36c559f887d241703a3ed2db"
# Master refreshes model-kind and reproduction metadata without changing the EV matrix.
CURRENT_REPORT_SHA256 = "6005ffaaf7a238a2b2399214a22613ed7e0cb8828d5d5273e8b73b467c1170a4"
# Wave 1 #715 adds registry provenance to the same numeric matrix.
REGISTRY_ENRICHED_REPORT_SHA256 = "062580221da6c53f3bccb644f0a4ba41552bad02245b0be38d26067c53ea80f8"
HISTORICAL_MATRIX_SHA256 = "9cdc3f1fa61a4edbbd6620b9b85dd5359924ea8b9206c0e5b2deb6dce2c45047"


def _contract(artifact_id, schema, payload, projections, dependencies=(), revision="v1"):
    return build_contract(
        artifact_id=artifact_id,
        artifact_schema=schema,
        artifact_path=f"results/{artifact_id}.json",
        payload=payload,
        producer="fixture-generator",
        producer_revision=revision,
        semantic_projections=projections,
        dependencies=dependencies,
    )


def _malformed_contract_fields(source):
    paths = (
        ("artifact", "id"), ("artifact", "schema"), ("artifact", "path"),
        ("artifact", "document_sha256"), ("producer", "name"),
        ("producer", "revision"), ("semantic_projections", "ev", "schema"),
        ("semantic_projections", "ev", "sha256"),
    )
    for path in paths:
        for value in (None, "", "  \t", 12, []):
            malformed = copy.deepcopy(source)
            parent = malformed
            for part in path[:-1]:
                parent = parent[part]
            parent[path[-1]] = value
            yield path, value, malformed


class ArtifactGenerationContractTests(unittest.TestCase):
    def test_matrix_payload_is_independently_verified(self):
        document = {"schema": "matrix/v1", "candidate_ev_by_model_chips": MATRIX}
        payload = json.dumps(document, sort_keys=True).encode()
        source = _contract(
            "matrix", "matrix/v1", payload,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", MATRIX)},
        )
        validate_ev_matrix_artifact(source, payload)

        # A copied projection must not validate a document with different EVs,
        # even when the attacker has updated the document digest in the sidecar.
        changed = copy.deepcopy(document)
        changed["candidate_ev_by_model_chips"]["candidate-b"]["stress"] = 99
        changed_payload = json.dumps(changed, sort_keys=True).encode()
        forged = _contract(
            "matrix", "matrix/v1", changed_payload,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", MATRIX)},
        )
        validate_dependency(dependency_reference(source, role="matrix", projection="ev_matrix"), forged)
        with self.assertRaisesRegex(ArtifactContractError, "EV matrix projection differs"):
            validate_ev_matrix_artifact(forged, changed_payload)
        with self.assertRaisesRegex(ArtifactContractError, "document SHA-256 differs"):
            validate_ev_matrix_artifact(source, changed_payload)
        consumer = _contract(
            "consumer", "consumer/v1", b"consumer", {},
            [dependency_reference(source, role="matrix", projection="ev_matrix")],
        )
        validate_dependency_closure(
            consumer, {"matrix": source}, current_payloads={"matrix": payload}
        )
        with self.assertRaisesRegex(ArtifactContractError, "EV matrix projection differs"):
            validate_dependency_closure(
                consumer, {"matrix": forged}, current_payloads={"matrix": changed_payload}
            )
        with self.assertRaisesRegex(ArtifactContractError, "missing current dependency payload"):
            validate_dependency_closure(consumer, {"matrix": source}, current_payloads={})
        with self.assertRaisesRegex(ArtifactContractError, "missing current dependency payload"):
            validate_dependency_closure(consumer, {"matrix": source})

    def test_matrix_payload_rejects_duplicate_keys_and_schema_changes(self):
        duplicate = (
            b'{"schema":"matrix/v1","candidate_ev_by_model_chips":'
            b'{"a":{"m":1,"m":2}}}'
        )
        source = _contract(
            "matrix", "matrix/v1", duplicate,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", {"a": {"m": 2}})},
        )
        with self.assertRaisesRegex(ArtifactContractError, "duplicate key"):
            validate_ev_matrix_artifact(source, duplicate)
        wrong_schema = b'{"schema":"matrix/v2","candidate_ev_by_model_chips":{"a":{"m":2}}}'
        source = _contract(
            "matrix", "matrix/v1", wrong_schema,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", {"a": {"m": 2}})},
        )
        with self.assertRaisesRegex(ArtifactContractError, "document schema differs"):
            validate_ev_matrix_artifact(source, wrong_schema)

    def test_ordered_profile_projection_rejects_changed_contract_inputs(self):
        profile = {
            "profiles": ["p1", "p2"], "models": ["m1", "m2"],
            "ordered_ranges": ["r1", "r2"], "units": "chips",
            "actions": ["check", "bet"],
        }
        source = _contract(
            "profile", "profile/v1", b"original",
            {"profile": ("profile-projection/v1", profile)},
        )
        reference = dependency_reference(source, role="profile", projection="profile")
        for field, value in (
            ("profiles", ["p1"]), ("profiles", ["p1", "p1"]),
            ("models", ["m2", "m1"]), ("ordered_ranges", ["r2", "r1"]),
            ("units", "big_blinds"), ("actions", ["bet", "check"]),
        ):
            changed = {**profile, field: value}
            current = _contract(
                "profile", "profile/v1", b"changed",
                {"profile": ("profile-projection/v1", changed)},
            )
            with self.subTest(field=field, value=value), self.assertRaisesRegex(
                ArtifactContractError, "semantic projection differs"
            ):
                validate_dependency(reference, current)

    def test_closure_recomputes_custom_projection_from_document_bytes(self):
        source = _contract(
            "profile", "profile/v1", b'{"actions":["bet","check"]}',
            {"profile": ("profile-projection/v1", {"actions": ["check", "bet"]})},
        )
        consumer = _contract(
            "consumer", "consumer/v1", b"consumer", {},
            [dependency_reference(source, role="profile", projection="profile")],
        )
        with self.assertRaisesRegex(ArtifactContractError, "artifact semantic projection differs"):
            validate_dependency_closure(
                consumer, {"profile": source},
                current_payloads={"profile": b'{"actions":["bet","check"]}'},
                projection_verifiers={"profile-projection/v1": json.loads},
            )

    def test_historical_document_and_numeric_matrix_have_distinct_fixed_fingerprints(self):
        path = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
        payload = path.read_bytes()
        source = json.loads(payload)
        current_doc_sha256 = document_sha256(payload)
        matrix_sha256 = ev_matrix_sha256(source["candidate_ev_by_model_chips"])
        self.assertEqual(matrix_sha256, HISTORICAL_MATRIX_SHA256)
        self.assertIn(current_doc_sha256, {
            HISTORICAL_REPORT_SHA256, REGISTRY_REPORT_SHA256, CURRENT_REPORT_SHA256,
            REGISTRY_ENRICHED_REPORT_SHA256,
        })
        if current_doc_sha256 != HISTORICAL_REPORT_SHA256:
            historical_path = ROOT / (
                "research/strategy_generalization/results/"
                "opponent-robustness-v1-historical-"
                f"{HISTORICAL_REPORT_SHA256}.json"
            )
            historical_payload = historical_path.read_bytes()
            historical = json.loads(historical_payload)
            self.assertEqual(document_sha256(historical_payload), HISTORICAL_REPORT_SHA256)
            self.assertEqual(
                ev_matrix_sha256(historical["candidate_ev_by_model_chips"]), matrix_sha256
            )

    def test_registry_enrichment_preserves_exact_historical_and_numeric_lineage(self):
        path = ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json"
        current_payload = path.read_bytes()
        current = json.loads(current_payload)
        current_doc_sha256 = document_sha256(current_payload)
        self.assertIn(current_doc_sha256, {
            HISTORICAL_REPORT_SHA256, REGISTRY_REPORT_SHA256, CURRENT_REPORT_SHA256,
            REGISTRY_ENRICHED_REPORT_SHA256,
        })
        self.assertEqual(
            ev_matrix_sha256(current["candidate_ev_by_model_chips"]), HISTORICAL_MATRIX_SHA256
        )
        if current_doc_sha256 != HISTORICAL_REPORT_SHA256:
            historical_path = ROOT / (
                "research/strategy_generalization/results/"
                "opponent-robustness-v1-historical-"
                f"{HISTORICAL_REPORT_SHA256}.json"
            )
            historical_payload = historical_path.read_bytes()
            historical = json.loads(historical_payload)
            self.assertEqual(document_sha256(historical_payload), HISTORICAL_REPORT_SHA256)
            self.assertEqual(
                ev_matrix_sha256(historical["candidate_ev_by_model_chips"]), HISTORICAL_MATRIX_SHA256
            )
            self.assertEqual(
                current["candidate_ev_by_model_chips"], historical["candidate_ev_by_model_chips"]
            )

    def test_registry_generation_changes_document_hash_not_numeric_matrix_hash(self):
        historical_doc = {"schema": "pe-finite-opponent-robustness/v1",
                          "candidate_ev_by_model_chips": MATRIX}
        registry_doc = {
            **historical_doc,
            "opponent_model_registry": {"schema": "pe-555-opponent-model-registry/v1",
                                        "revision": "v1"},
            "model_provenance": {"candidate-a": {"registry_ref": {"revision": "v1"}}},
        }
        historical_bytes = json.dumps(historical_doc, sort_keys=True).encode()
        registry_bytes = json.dumps(registry_doc, sort_keys=True).encode()
        historical = _contract(
            "opponent-robustness", historical_doc["schema"], historical_bytes,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", MATRIX)},
        )
        registry = _contract(
            "opponent-robustness", registry_doc["schema"], registry_bytes,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", MATRIX)},
            revision="registry-v1",
        )
        self.assertNotEqual(
            historical["artifact"]["document_sha256"], registry["artifact"]["document_sha256"]
        )
        self.assertEqual(
            historical["semantic_projections"]["ev_matrix"],
            registry["semantic_projections"]["ev_matrix"],
        )
        reordered = {
            "candidate-b": {"stress": 1, "passive": 4},
            "candidate-a": {"stress": -1, "passive": 2},
        }
        self.assertEqual(ev_matrix_sha256(MATRIX), ev_matrix_sha256(reordered))
        matrix_contract = _contract(
            "matrix", "matrix/v1", b"matrix",
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", reordered)},
        )
        self.assertEqual(
            matrix_contract["semantic_projections"]["ev_matrix"]["sha256"],
            ev_matrix_sha256(MATRIX),
        )

        semantic_binding = dependency_reference(
            historical, role="historical EV matrix", projection="ev_matrix"
        )
        validate_dependency(semantic_binding, registry)
        exact_binding = dependency_reference(
            historical, role="historical source document", projection="ev_matrix",
            compatibility="document_exact",
        )
        with self.assertRaisesRegex(ArtifactContractError, "document SHA-256 differs"):
            validate_dependency(exact_binding, registry)
        same_bytes_new_producer = _contract(
            "opponent-robustness", historical_doc["schema"], historical_bytes,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", MATRIX)},
            revision="new-generator",
        )
        with self.assertRaisesRegex(ArtifactContractError, "producer revision differs"):
            validate_dependency(exact_binding, same_bytes_new_producer)

    def test_exact_only_dependency_does_not_require_semantic_projection(self):
        legacy = _contract(
            "legacy-input", "legacy/v1", b"legacy bytes", {}, revision="legacy-r1"
        )
        exact = dependency_reference(
            legacy, role="legacy source", compatibility="document_exact"
        )
        self.assertNotIn("semantic_projection", exact)
        self.assertEqual(exact["document_sha256"], document_sha256(b"legacy bytes"))
        validate_dependency(exact, legacy)
        validate_dependency_closure(
            _contract("consumer", "consumer/v1", b"consumer", {}, [exact]),
            {"legacy-input": legacy},
            current_payloads={"legacy-input": b"legacy bytes"},
        )

    def test_missing_dependency_identities_are_rejected_directly_and_transitively(self):
        source = _contract(
            "source", "source/v1", b"source", {"ev": ("ev/v1", MATRIX)}
        )
        exact_ref = dependency_reference(
            source, role="exact source", compatibility="document_exact"
        )
        bad_exact = {**exact_ref, "document_sha256": None}
        with self.assertRaisesRegex(ArtifactContractError, "document SHA-256"):
            validate_dependency(bad_exact, source)
        bad_exact_revision = {**exact_ref, "producer_revision": None}
        with self.assertRaisesRegex(ArtifactContractError, "producer revision"):
            validate_dependency(bad_exact_revision, source)

        semantic_ref = dependency_reference(source, role="EV matrix", projection="ev")
        bad_semantic = {
            **semantic_ref,
            "semantic_projection": {**semantic_ref["semantic_projection"], "sha256": None},
        }
        with self.assertRaisesRegex(ArtifactContractError, "projection SHA-256"):
            validate_dependency(bad_semantic, source)

        consumer = _contract(
            "consumer", "consumer/v1", b"consumer", {}, dependencies=[semantic_ref]
        )
        consumer["dependencies"] = [bad_semantic]
        with self.assertRaisesRegex(ArtifactContractError, "projection SHA-256"):
            validate_dependency_closure(consumer, {"source": source})

        bad_current = {
            **source,
            "semantic_projections": {
                "ev": {"schema": "ev/v1", "sha256": None},
            },
        }
        with self.assertRaisesRegex(ArtifactContractError, "current projection SHA-256"):
            validate_dependency(semantic_ref, bad_current)

    def test_legacy_sensitivity_gate_rejects_matrix_equivalent_registry_generation(self):
        matrix_path = ROOT / (
            "research/strategy_generalization/results/"
            f"opponent-robustness-v1-historical-{HISTORICAL_REPORT_SHA256}.json"
        )
        minimax_path = ROOT / "research/strategy_generalization/results/mixed-minimax-regret-v1/mixed-minimax-regret-v1.json"
        scenarios_path = ROOT / "research/strategy_generalization/fixtures/economic-sensitivity-scenarios-v1.json"
        old_bytes = matrix_path.read_bytes()
        old_doc = json.loads(old_bytes)
        registry_doc = {
            **old_doc,
            "opponent_model_registry": {"schema": "pe-555-opponent-model-registry/v1",
                                        "revision": "v1"},
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            new_path = Path(temp_dir) / "registry-opponent-robustness.json"
            new_path.write_text(json.dumps(registry_doc, indent=2) + "\n", encoding="utf-8")
            self.assertEqual(
                ev_matrix_sha256(old_doc["candidate_ev_by_model_chips"]),
                ev_matrix_sha256(registry_doc["candidate_ev_by_model_chips"]),
            )
            with self.assertRaisesRegex(ValueError, "not bound to this exact historical matrix"):
                analyze_sensitivity(new_path, minimax_path, scenarios_path)

            old_mixed_sha = document_sha256(minimax_path.read_bytes())
            with self.assertRaisesRegex(ValueError, "historical opponent-robustness artifact SHA-256 mismatch"):
                load_historical_matrix(new_path)
            old_result, old_source_sha = load_historical_matrix(matrix_path)
            new_source_sha = document_sha256(new_path.read_bytes())
            new_result = solve_mixed_minimax_regret(registry_doc["candidate_ev_by_model_chips"])
            self.assertNotEqual(new_source_sha, old_source_sha)
            self.assertEqual(new_result["candidate_weights"], old_result["candidate_weights"])
            self.assertEqual(
                new_result["worst_case_expected_regret_chips"],
                old_result["worst_case_expected_regret_chips"],
            )
            sensitivity_path = ROOT / "research/strategy_generalization/results/"
            sensitivity_path /= "economic-sensitivity-pareto-v1/economic-sensitivity-pareto-v1.json"
            sensitivity = json.loads(sensitivity_path.read_bytes())
            stored_mixed_sha = sensitivity["source_artifacts"]["mixed_minimax_report"]["sha256"]
            self.assertEqual(stored_mixed_sha, old_mixed_sha)

            old_contract = _contract(
                "opponent-robustness", old_doc["schema"], old_bytes,
                {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1",
                               old_doc["candidate_ev_by_model_chips"])},
            )
            new_contract = _contract(
                "opponent-robustness", registry_doc["schema"], new_path.read_bytes(),
                {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1",
                               registry_doc["candidate_ev_by_model_chips"])},
                revision="registry-v1",
            )
            validate_dependency(
                dependency_reference(old_contract, role="historical EV matrix", projection="ev_matrix"),
                new_contract,
            )

    def test_transitive_contract_accepts_metadata_only_update_and_rejects_stale_matrix(self):
        source_schema = "pe-finite-opponent-robustness/v1"
        old_payload = json.dumps({"schema": source_schema, "candidate_ev_by_model_chips": MATRIX}).encode()
        new_payload = json.dumps({
            "schema": source_schema, "candidate_ev_by_model_chips": MATRIX, "registry": "v1"
        }).encode()
        source_old = _contract(
            "opponent-robustness", source_schema, old_payload,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", MATRIX)},
        )
        source_new = _contract(
            "opponent-robustness", source_schema, new_payload,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", MATRIX)},
            revision="registry-v1",
        )
        mixed_semantics = {"candidate_weights": {"candidate-a": 0.75, "candidate-b": 0.25},
                           "worst_case_regret": 0.5}
        mixed_payload = json.dumps(mixed_semantics, sort_keys=True).encode()
        mixed = _contract(
            "mixed-minimax", "pe-mixed-minimax-regret/v1", mixed_payload,
            {"solution": ("pe-mixed-minimax-solution/v1", mixed_semantics)},
            dependencies=[dependency_reference(source_old, role="source EV matrix", projection="ev_matrix")],
        )
        sensitivity = _contract(
            "economic-sensitivity", "pe-economic-sensitivity-pareto/v1", b"sensitivity-report-v1",
            {"report": ("pe-economic-sensitivity-report/v1", {"frontier": ["candidate-a"]})},
            dependencies=[dependency_reference(mixed, role="mixed minimax solution", projection="solution")],
        )
        validate_dependency_closure(sensitivity, {
            "opponent-robustness": source_new,
            "mixed-minimax": mixed,
        }, current_payloads={"opponent-robustness": new_payload, "mixed-minimax": mixed_payload},
           projection_verifiers={"pe-mixed-minimax-solution/v1": json.loads})
        with self.assertRaisesRegex(ArtifactContractError, "missing independent projection verifier"):
            validate_dependency_closure(sensitivity, {
                "opponent-robustness": source_new, "mixed-minimax": mixed,
            }, current_payloads={"opponent-robustness": new_payload, "mixed-minimax": mixed_payload})

        changed_matrix = {"candidate-a": {"passive": 2.0, "stress": -1.0},
                          "candidate-b": {"passive": 4.0, "stress": 1.25}}
        changed_payload = json.dumps({
            "schema": source_schema, "candidate_ev_by_model_chips": changed_matrix
        }).encode()
        changed_source = _contract(
            "opponent-robustness", source_schema, changed_payload,
            {"ev_matrix": ("pe-candidate-opponent-ev-matrix/v1", changed_matrix)},
            revision="registry-v1",
        )
        with self.assertRaisesRegex(ArtifactContractError, "semantic projection differs"):
            validate_dependency_closure(sensitivity, {
                "opponent-robustness": changed_source,
                "mixed-minimax": mixed,
            }, current_payloads={
                "opponent-robustness": changed_payload, "mixed-minimax": mixed_payload
            }, projection_verifiers={"pe-mixed-minimax-solution/v1": json.loads})

    def test_schema_and_python_dependency_identity_parity(self):
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("jsonschema is required for JSON Schema parity validation")

        schema_path = ROOT / (
            "research/strategy_generalization/schemas/"
            "artifact-generation-contract-v1.schema.json"
        )
        schema = json.loads(schema_path.read_bytes())
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        source = _contract("source", "source/v1", b"source", {"ev": ("ev/v1", MATRIX)})
        self.assertTrue(validator.is_valid(source))
        for path, value, malformed in _malformed_contract_fields(source):
            with self.subTest(path=path, value=value):
                self.assertFalse(validator.is_valid(malformed))
                with self.assertRaises(ArtifactContractError):
                    validate_dependency_closure(malformed, {})
        for policy in ("document_exact", "semantic_projection"):
            ref = dependency_reference(source, role="source", projection="ev", compatibility=policy)
            valid = _contract("consumer", "consumer/v1", b"consumer", {}, [ref])
            self.assertTrue(validator.is_valid(valid))
            validate_dependency(ref, source)
            for value in (None, "", "  \t", 12, [], {}):
                bad = {**ref, "producer_revision": value}
                with self.subTest(policy=policy, revision=value):
                    document = {**valid, "dependencies": [bad]}
                    self.assertFalse(validator.is_valid(document))
                    with self.assertRaises(ArtifactContractError):
                        validate_dependency(bad, source)
            missing = dict(ref)
            del missing["producer_revision"]
            self.assertFalse(validator.is_valid({**valid, "dependencies": [missing]}))
            with self.assertRaises(ArtifactContractError):
                validate_dependency(missing, source)
            for field, value in (("name", ""), ("schema", " "), ("sha256", None)):
                bad = {**ref, "semantic_projection": {**ref["semantic_projection"], field: value}}
                self.assertFalse(validator.is_valid({**valid, "dependencies": [bad]}))
                with self.assertRaises(ArtifactContractError):
                    validate_dependency(bad, source)

    def test_matrix_numeric_edges_and_identity(self):
        self.assertEqual(ev_matrix_sha256({"a": {"m": -0.0}}), ev_matrix_sha256({"a": {"m": 0}}))
        self.assertNotEqual(ev_matrix_sha256({"a": {"m": -2}}), ev_matrix_sha256({"a": {"m": 2}}))
        for value in (float("nan"), float("inf"), float("-inf"), True, None, 10**1000):
            with self.subTest(value_type=type(value).__name__), self.assertRaises(ArtifactContractError):
                ev_matrix_sha256({"a": {"m": value}})
        for matrix in ({}, {"a": {}}, {" ": {"m": 1}}, {"a": {" ": 1}},
                       {"a": {"m": 1}, "b": {"n": 2}}):
            with self.assertRaises(ArtifactContractError):
                ev_matrix_sha256(matrix)
        self.assertEqual(ev_matrix_sha256({"a": {"m": 2**53}}),
                         ev_matrix_sha256({"a": {"m": float(2**53)}}))
        with self.assertRaisesRegex(ArtifactContractError, "represented exactly"):
            ev_matrix_sha256({"a": {"m": 2**53 + 1}})

    def test_builder_rejects_malformed_projections_and_dependencies(self):
        for projections in ({"good": ("ev/v1", {}), 1: ("ev/v1", {})},
                            {" ": ("ev/v1", {})}, {"bad": None}, {"bad": ("ev/v1",)}):
            with self.subTest(projections=projections), self.assertRaises(ArtifactContractError):
                _contract("consumer", "consumer/v1", b"consumer", projections)
        for dependency in (None, {}, {"producer_revision": ""}):
            with self.subTest(dependency=dependency), self.assertRaises(ArtifactContractError):
                _contract("consumer", "consumer/v1", b"consumer", {}, [dependency])

    def test_semantic_projection_schema_cannot_change_with_same_digest(self):
        source = _contract("source", "source/v1", b"source", {"ev": ("ev/v1", MATRIX)})
        reference = dependency_reference(source, role="source", projection="ev")
        current = {
            **source,
            "semantic_projections": {
                "ev": {**source["semantic_projections"]["ev"], "schema": "ev/v2"}
            },
        }
        with self.assertRaisesRegex(ArtifactContractError, "semantic projection differs"):
            validate_dependency(reference, current)

    def test_exact_document_does_not_ignore_declared_projection(self):
        source = _contract("source", "source/v1", b"source", {"ev": ("ev/v1", MATRIX)})
        reference = dependency_reference(
            source, role="source", projection="ev", compatibility="document_exact"
        )
        current = {
            **source,
            "semantic_projections": {
                "ev": {**source["semantic_projections"]["ev"], "schema": "ev/v2"}
            },
        }
        with self.assertRaisesRegex(ArtifactContractError, "semantic projection differs"):
            validate_dependency(reference, current)

    def test_closure_rejects_malformed_root_even_without_dependencies(self):
        source = _contract("source", "source/v1", b"source", {})
        for field, value in (("id", ""), ("path", "  "), ("document_sha256", None)):
            malformed = {**source, "artifact": {**source["artifact"], field: value}}
            with self.subTest(field=field), self.assertRaises(ArtifactContractError):
                validate_dependency_closure(malformed, {})
        with self.assertRaises(ArtifactContractError):
            validate_dependency_closure({**source, "producer": {}}, {})
        with self.assertRaises(ArtifactContractError):
            validate_dependency_closure(source, None)
        with self.assertRaises(ArtifactContractError):
            dependency_reference(source, role="source", compatibility=[])

    def test_closure_rejects_malformed_contract_fields(self):
        source = _contract("source", "source/v1", b"source", {"ev": ("ev/v1", MATRIX)})
        validate_dependency_closure(source, {})
        for path, value, malformed in _malformed_contract_fields(source):
            with self.subTest(path=path, value=value), self.assertRaises(ArtifactContractError):
                validate_dependency_closure(malformed, {})

    def test_dependency_cycle_is_rejected(self):
        first = _contract("first", "source/v1", b"first", {})
        second = _contract("second", "source/v1", b"second", {})
        first["dependencies"] = [dependency_reference(
            second, role="second", compatibility="document_exact"
        )]
        second["dependencies"] = [dependency_reference(
            first, role="first", compatibility="document_exact"
        )]
        with self.assertRaisesRegex(ArtifactContractError, "dependency cycle"):
            validate_dependency_closure(
                first, {"first": first, "second": second},
                current_payloads={"first": b"first", "second": b"second"},
            )

    def test_matrix_normalization_rejects_nonfinite_values(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value), self.assertRaisesRegex(
                ArtifactContractError, "must be finite"
            ):
                normalize_ev_matrix({"candidate": {"model": value}})

    def test_contract_rejects_missing_dependencies_nonfinite_ev_and_incomplete_matrix(self):
        source = _contract("matrix", "matrix/v1", b"matrix", {"ev": ("matrix-data/v1", MATRIX)})
        ref = dependency_reference(source, role="numeric input", projection="ev")
        final = _contract("final", "final/v1", b"final", {"result": ("result/v1", {})}, [ref])
        with self.assertRaisesRegex(ArtifactContractError, "missing current dependency"):
            validate_dependency_closure(final, {})
        with self.assertRaisesRegex(ArtifactContractError, "finite"):
            ev_matrix_sha256({"a": {"m": float("nan")}})
        with self.assertRaisesRegex(ArtifactContractError, "exactly the same"):
            ev_matrix_sha256({"a": {"m0": 1.0}, "b": {"m1": 2.0}})
        self.assertNotEqual(document_sha256(b"artifact"), document_sha256(b"artifact\n"))


if __name__ == "__main__":
    unittest.main()
