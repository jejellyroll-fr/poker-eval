# Verified strategy knowledge bundle

This package is an offline research/export boundary for a **single PLO4 decision
context**. It follows the repository ports/adapters split: `domain.py` contains
pure value objects, metric calculations, integrity rules and claim verification;
`adapter.py` owns JSON and filesystem I/O; `render.py` owns presentation; and
`cli.py` is the command-line adapter. It does not change solver behavior or
require a consumer repository, network service, hosted model, or credentials.

## Input manifest

The file adapter accepts `pe-strategy-knowledge-input/v1`. It contains
`context`, `source_profile`, `validated_rule`, `observations`, `artifacts`,
`feature_schema_revision`, `holdout_description`, and `guarantee_scope`.
`context` supplies the exact source decision-context hash, frozen-policy hash,
game dimensions, board mask and ordered legal actions. The source projection
supplies the frozen solution digest, weight semantics, EV provenance/units and
coverage totals. The validated-rule projection supplies completeness, action
count, features, rules, exceptions, fallback and source-row digest. Observation
rows preserve all action probabilities and either the complete conditional-EV
vector or a fully missing vector.

Each artifact has `artifact_id`, `kind`, `schema`, `content`, and `sha256`.
`sha256` is computed over `content` using `pe-json-canonical/v1` (UTF-8 JSON,
sorted keys, compact separators, non-ASCII preserved, NaN/Infinity forbidden).
The required IDs are `source_profile`, `validated_rule`, and `strategy_rows`.
The row artifact's `content.observations` must exactly equal the normalized
rows. Legacy manifests point the rule report's source-row digest at this
projection. Native ingestion also retains `rule_rows_csv`, verifies the exact
CSV byte digest emitted by `pe-strategy-rules`, and reparses it to confirm that
its concrete hands, reach weights, action probabilities and conditional EVs
match the normalized observations. This binds the portable input to the
projections it claims to summarize; it does not certify that a solver's source
truth is correct.

The manifest is intentionally an adapter contract, not a second solver report
format. Existing solver and rule report producers remain authoritative. The
`build-native` adapter projects their versioned outputs directly and rejects
ambiguous or unsupported evidence rather than requiring users to hand-build a
second manifest.

## Commands

Run from the repository root:

```sh
python3 -m research.strategy_knowledge.cli build --input INPUT.json --output BUNDLE.json
python3 -m research.strategy_knowledge.cli build-native \
  --source-report SOLUTION_REPORT.json \
  --analysis-rows ANALYSIS_ROWS.jsonl \
  --rule-report RULE_REPORT.json \
  --rule-rows RULE_ROWS.csv \
  --feature-schema-revision plo4-v1 \
  --holdout-description "frozen PLO4 turn profile" \
  --output BUNDLE.json
python3 -m research.strategy_knowledge.cli verify --bundle BUNDLE.json
python3 -m research.strategy_knowledge.cli render --bundle BUNDLE.json --profile one_page_summary
python3 -m research.strategy_knowledge.cli render --bundle BUNDLE.json --profile detailed_study_guide
```

The output uses `pe-strategy-knowledge/v1`; its full-bundle SHA-256 covers
canonical JSON with `bundle_sha256` set to null. Verification recomputes all
row-derived counts, reach coverage, EV coverage, weighted values and local
regret; it checks units and denominators, action vectors, PLO4 card masks,
context linkage, claim-ledger links, guarantee scope and digest. Unsupported
global exploitability and transfer claims fail closed. Missing EVs are never
imputed and zero-reach rows stay visible but do not enter weighted aggregates.

The deterministic template renderer is always available offline. An optional
pedagogical renderer can add conceptual wording via the `PedagogicalRenderer`
port; generated prose cannot introduce digits or guarantee/optimality claims.
Any renderer error or unsupported assertion falls back to exactly the same
deterministic template. Quantitative values always come from verified claims.

The `build-native` path accepts concrete-mask PLO4 rows only, rejects synthetic
unit fallback weights, and checks report/row context, action order, EV
provenance and the exact rule CSV digest. It preserves the native JSONL records,
including standard errors and context identity status. The tests use frozen
profiles over small synthetic rows and check mixed strategies, zero reach,
missing EVs, evidence-linked metrics and the explicit absence of a global
best-response certificate. They are pipeline contract tests, not strategic
quality results or a large-profile memory benchmark.

`pe-strategy-rules` can also export the resolved candidate policy for every
input row with `--policy-rows-jsonl FILE`. The JSONL starts with a manifest and
then writes one record per source hand, including the source and resolved
action distributions, source row digest, context and policy hashes, reach
weight, rule coverage, and any conditional action EVs. Uncovered rows use the
declared source-policy fallback. The record shapes are defined in
`policy_rows.schema.json`; this artifact is intended for downstream paired
root-impact evaluation and does not by itself establish population reach or
an exploitability result.
