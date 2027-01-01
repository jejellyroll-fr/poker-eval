# Research artifact generation contract

This proposal adds a provenance sidecar for generated research artifacts. It
does not rewrite or re-hash existing v1 JSON, CSV, or Markdown outputs.

The contract stores two identities for each artifact:

- `artifact.document_sha256` is the SHA-256 of the exact persisted bytes. It
  preserves a strict audit trail for historical output.
- `semantic_projections[name]` stores a versioned digest of the data a
  consumer uses. For the finite opponent EV table, the projection contains
  sorted candidate IDs, sorted opponent-model IDs, and finite EV values in
  chips under `pe-candidate-opponent-ev-matrix/v1`.

Each dependency records both identities and declares its compatibility rule.
Use `document_exact` when a consumer relies on all source metadata. Use
`semantic_projection` when it consumes only the named projection. Both rules
retain the original document digest in the record. A registry annotation can
therefore change the document identity while preserving a numeric matrix
projection; a changed EV, model ID, matrix schema, or projection revision
invalidates the numeric dependency.

An exact-only legacy dependency does not need to invent a semantic projection:
omit `semantic_projection` when the compatibility rule is `document_exact`.
Semantic dependencies must provide a nonempty projection name and schema plus
a valid projection digest. For `pe-candidate-opponent-ev-matrix/v1`, sidecar
generation uses the same canonical matrix normalization and digest as
`ev_matrix_sha256`, including numeric normalization and stable map ordering. Integer and floating
representations of the same EV share an identity, as do positive and negative
zero. Nonfinite values and values outside the finite float range are rejected.
Integers that cannot be represented exactly as a float are also rejected so
that distinct EVs cannot silently acquire the same fingerprint.
Identity strings and producer revisions must contain a non-whitespace character.
The contract hashes persisted bytes, including line endings. The JSON files
used by the historical lineage regression have explicit LF checkout attributes
so Git's Windows newline conversion does not change their document identities.
This does not canonicalize arbitrary documents or alter their semantic policy.
The schema parity test uses the hash-pinned `jsonschema` test dependency in
`.github/ci/python-tests-requirements.txt`.

Every generated artifact has its own sidecar contract and lists direct inputs.
Consumers validate those records recursively, so a final report detects stale
transitive inputs through its intermediate report dependencies. Producers
also record their revision. A `document_exact` dependency binds both the
document hash and producer revision. A `semantic_projection` dependency allows
the producer revision to differ only when the consumer's versioned semantic
projection remains identical; semantic changes require a projection schema
revision bump.

Comparing two sidecars alone does not establish that either describes the
underlying document. Consumers must pass independently read document bytes
through `current_payloads` to `validate_dependency_closure`. This checks
every dependency's document digest and recomputes EV matrix projections from
their JSON documents. A missing payload or an inconsistent projection is
rejected. For a single matrix document, use `validate_ev_matrix_artifact`.
Other projection schemas require trusted functions in
`projection_verifiers`, keyed by schema. Each function derives the projection
value from document bytes. Unknown schemas are rejected.
`validate_dependency` only compares declarations and does not verify bytes.

For migration, keep legacy `source_artifact.sha256` values as written. When a
legacy artifact carries the consumed numeric matrix, compute a separate
semantic projection and write an additive v1 contract sidecar. When it lacks
the consumed values, do not infer semantic equivalence from matching document
fields; regenerate it or keep the dependency document-exact.

The JSON Schema is
[`artifact-generation-contract-v1.schema.json`](../../../research/strategy_generalization/schemas/artifact-generation-contract-v1.schema.json).
